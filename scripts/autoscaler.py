#!/usr/bin/env python3
import argparse
import http.client
import json
from pathlib import Path
import re
import time
from typing import NamedTuple
import urllib.request

from meowcloud.capacity import checked_counts
from meowcloud.config import POOLS, load_cluster
from meowcloud.runner import STATE_DIRECTORY
from meowcloud.scaling import LoadError, prometheus, running_machines, scale_in_target, scale_out_target
from meowcloud.state import StateError, read_json

SCALE_OUT = "03-autoscale-backend.yml"
SCALE_IN = "04-autoscale-in.yml"
ROUND_SECONDS = 15
PAUSE_AFTER_CALL_SECONDS = 60


class GitHubError(RuntimeError):
    pass


class Pool(NamedTuple):
    count: int
    running: int
    more: int
    fewer: int


class Decision(NamedTuple):
    reason: str
    workflow: str | None = None
    wanted: dict | None = None


def github(repository, token_file):
    def call(path, body=None):
        try:
            token = token_file.read_text(encoding="utf-8").strip()
        except OSError as error:
            raise GitHubError(f"Cannot read {token_file}: {type(error).__name__}") from None
        if not token:
            raise GitHubError(f"{token_file} is empty")
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repository}/actions/{path}",
            data=json.dumps(body).encode() if body else None,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                content = response.read()
            return json.loads(content) if content else None
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise GitHubError(f"GitHub answered {getattr(error, 'code', type(error).__name__)} for {path}") from None

    return call


def workflow_name(run):
    return Path(run["path"]).name


def changes_the_cluster(run):
    return bool(re.match(r"\d\d-", workflow_name(run))) and run["event"] != "pull_request"


def unfinished_workflow(call):
    runs = call("runs?per_page=100")["workflow_runs"]
    return next((workflow_name(run) for run in runs if run["status"] != "completed" and changes_the_cluster(run)), None)


def is_locked(call, workflow):
    runs = call(f"workflows/{workflow}/runs?status=completed&per_page=2")["workflow_runs"]
    return len(runs) == 2 and all(run["conclusion"] != "success" for run in runs)


def measure(cluster, path, query):
    explanations = {SCALE_OUT: [], SCALE_IN: []}
    pools = {
        pool: Pool(count, running_machines(pool, count, query),
                   scale_out_target(cluster, pool, count, query, explanations[SCALE_OUT].append),
                   scale_in_target(cluster, pool, count, query, explanations[SCALE_IN].append))
        for pool, count in checked_counts(read_json(path), path, cluster).items()
    }
    return pools, explanations


def share(missing, limit):
    added = dict.fromkeys(missing, 0)
    for _ in range(min(limit, sum(missing.values()))):
        added[min((pool for pool in missing if added[pool] < missing[pool]), key=added.get)] += 1
    return added


def decide(cluster, pools, locked):
    machines = ", ".join(f"{name} {pool.running} of {pool.count}" for name, pool in pools.items())
    missing = {name: pool.more - pool.count for name, pool in pools.items()}
    surplus = [name for name, pool in pools.items() if pool.fewer < pool.count]
    if any(missing.values()):
        workflow, change = SCALE_OUT, share(missing, cluster["scaling"]["max_new_machines"])
    elif any(pool.running < pool.count for pool in pools.values()):
        return Decision(f"Waiting: a machine is stopped, so none is removed. Running machines: {machines}")
    elif surplus:
        workflow, change = SCALE_IN, {surplus[0]: -1}
    else:
        scaling = cluster["scaling"]
        return Decision(f"Waiting: a pool gets more machines after {scaling['scale_out_seconds']} s above "
                        f"{scaling['scale_out_cpu_percent']}% CPU. Running machines: {machines}")
    if locked[workflow]:
        return Decision(f"Waiting: {workflow} is locked because its last two runs were not green. "
                        "Run it by hand until one run is green")
    wanted = {name: pool.count + change.get(name, 0) for name, pool in pools.items()}
    totals = ", ".join(f"{name} {total}" for name, total in wanted.items())
    return Decision(f"Calling {workflow} for these totals: {totals}. Running machines: {machines}", workflow, wanted)


def next_step(cluster, path, query, call):
    unfinished = unfinished_workflow(call)
    if unfinished:
        return Decision(f"Waiting: {unfinished} is not finished"), []
    locked = {workflow: is_locked(call, workflow) for workflow in (SCALE_OUT, SCALE_IN)}
    pools, explanations = measure(cluster, path, query)
    decision = decide(cluster, pools, locked)
    return decision, explanations.get(decision.workflow, [])


def start_workflow(call, decision, ref):
    inputs = {pool: str(total) for pool, total in decision.wanted.items()}
    if decision.workflow == SCALE_IN:
        inputs["check_load"] = "true"
    try:
        call(f"workflows/{decision.workflow}/dispatches", {"ref": ref, "inputs": inputs})
    except GitHubError as error:
        print(f"The call failed. {error}", flush=True)


def arguments(values=None):
    parser = argparse.ArgumentParser(description="Call workflow 03 or 04 when the load needs another number of machines")
    parser.add_argument("--repository", required=True, help="GitHub repository as owner/name")
    parser.add_argument("--ref", default="main", help="Branch that the workflows run from")
    parser.add_argument("--capacity", type=Path, default=STATE_DIRECTORY / "autoscale.tfvars.json")
    parser.add_argument("--token-file", type=Path, default=Path("/etc/meowcloud-autoscaler/github-token"))
    return parser.parse_args(values)


def main():
    args = arguments()
    cluster = load_cluster()
    query, call = prometheus(cluster), github(args.repository, args.token_file)
    previous = None
    while True:
        try:
            decision, explanations = next_step(cluster, args.capacity, query, call)
        except (StateError, LoadError, GitHubError) as error:
            decision, explanations = Decision(f"No decision: {error}"), []
        if decision.workflow or decision.reason != previous:
            print("\n".join([*explanations, decision.reason]), flush=True)
        previous = decision.reason
        if decision.workflow:
            start_workflow(call, decision, args.ref)
        time.sleep(PAUSE_AFTER_CALL_SECONDS if decision.workflow else ROUND_SECONDS)


if __name__ == "__main__":
    main()
