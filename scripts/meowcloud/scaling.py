import json
import math
import urllib.parse
import urllib.request

from meowcloud.config import address


class LoadError(RuntimeError):
    pass


def prometheus(cluster):
    server = f"http://{address(cluster, 'observer', 0)}:9090/api/v1/query?"

    def query(expression):
        try:
            with urllib.request.urlopen(server + urllib.parse.urlencode({"query": expression}), timeout=10) as response:
                value = float(json.load(response)["data"]["result"][0]["value"][1])
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise LoadError(f"Prometheus has no answer for {expression}: {type(error).__name__}") from None
        if not math.isfinite(value):
            raise LoadError(f"Prometheus answered {value} for {expression}")
        return value

    return query


def machines_needed(used_cores, limits, scaling):
    wanted = used_cores / (limits["cores"] * scaling["target_cpu_percent"] / 100)
    return min(limits["max"], max(limits["baseline"], math.ceil(round(wanted, 6))))


def scale_out_target(cluster, pool, count, query):
    limits, scaling = cluster["groups"][pool], cluster["scaling"]
    job = f'job="lxc_{pool}s"'
    running = int(query(f"count(up{{{job}}} == 1)"))
    if not 1 <= running <= count:
        raise LoadError(f"{pool}: {running} machines report their CPU, but {count} are recorded")
    stopped = count - running
    used = f"sum(rate(meowcloud_lxc_cpu_usage_seconds_total{{{job}}}[1m]))"
    lowest = query(f"min_over_time(({used})[{scaling['scale_out_seconds']}s:15s])")
    cpu_percent = 100 * lowest / (running * limits["cores"])
    target = count
    if cpu_percent > scaling["scale_out_cpu_percent"]:
        target = max(count, min(limits["max"], machines_needed(lowest, limits, scaling) + stopped))
    print(f"{pool}: {running} of {count} machines run, their CPU was at least {cpu_percent:.0f}% "
          f"for {scaling['scale_out_seconds']} s, {target} machines needed in total")
    return target
