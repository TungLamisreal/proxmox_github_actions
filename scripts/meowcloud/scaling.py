import http.client
import json
import math
import urllib.parse
import urllib.request

from meowcloud.config import address

SAMPLE_SECONDS = 15


class LoadError(RuntimeError):
    pass


def prometheus(cluster):
    server = f"http://{address(cluster, 'observer', 0)}:9090/api/v1/query?"

    def query(expression):
        try:
            with urllib.request.urlopen(server + urllib.parse.urlencode({"query": expression}), timeout=10) as response:
                value = float(json.load(response)["data"]["result"][0]["value"][1])
        except (OSError, ValueError, KeyError, IndexError, TypeError, http.client.HTTPException) as error:
            raise LoadError(f"Prometheus has no answer for {expression}: {type(error).__name__}") from None
        if not math.isfinite(value):
            raise LoadError(f"Prometheus answered {value} for {expression}")
        return value

    return query


def machines_needed(used_cores, limits, scaling):
    wanted = used_cores / (limits["cores"] * scaling["target_cpu_percent"] / 100)
    return min(limits["max"], max(limits["baseline"], math.ceil(round(wanted, 6))))


def running_machines(pool, count, query):
    running = int(query(f'count(up{{job="lxc_{pool}s"}} == 1)'))
    if not 1 <= running <= count:
        raise LoadError(f"{pool}: {running} machines report their CPU, but {count} are recorded")
    return running


def used_cores(pool, seconds):
    return f'(sum(rate(meowcloud_lxc_cpu_usage_seconds_total{{job="lxc_{pool}s"}}[1m])))[{seconds}s:{SAMPLE_SECONDS}s]'


def scale_out_target(cluster, pool, count, query, explain=print):
    limits, scaling = cluster["groups"][pool], cluster["scaling"]
    running = running_machines(pool, count, query)
    stopped = count - running
    lowest = query(f"min_over_time({used_cores(pool, scaling['scale_out_seconds'])})")
    cpu_percent = 100 * lowest / (running * limits["cores"])
    target = count
    if cpu_percent > scaling["scale_out_cpu_percent"]:
        target = max(count, min(limits["max"], machines_needed(lowest, limits, scaling) + stopped))
    explain(f"{pool}: {running} of {count} machines run, their CPU was at least {cpu_percent:.0f}% "
            f"for {scaling['scale_out_seconds']} s, {target} machines needed in total")
    return target


def scale_in_target(cluster, pool, count, query, explain=print):
    limits, scaling = cluster["groups"][pool], cluster["scaling"]
    seconds = scaling["scale_in_seconds"]
    running = running_machines(pool, count, query)
    if running < count:
        explain(f"{pool}: {running} of {count} machines run, none is removed while another one is stopped")
        return count
    if query(f"count_over_time({used_cores(pool, seconds)})") < seconds // SAMPLE_SECONDS:
        explain(f"{pool}: the CPU was not measured during all of the last {seconds} s, no machine is removed")
        return count
    highest = query(f"max_over_time({used_cores(pool, seconds)})")
    target = min(count, machines_needed(highest, limits, scaling))
    explain(f"{pool}: {count} machines used at most {highest:.1f} cores for {seconds} s, {target} machines are enough")
    return target
