#!/usr/bin/env python3
import collections
import json
from pathlib import Path
import sys
import threading
import time
import urllib.request

ADDRESS, TOKEN, REPORT, STOP = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
results, created, errors = collections.Counter(), [], []


def send(worker):
    number = 0
    while not STOP.exists():
        number += 1
        name = f"load-{REPORT.stem}-{worker}-{number}"
        for method, path, body in (("GET", "/", None), ("POST", "/api/categories", json.dumps({"name": name}).encode())):
            request = urllib.request.Request(ADDRESS + path, data=body, method=method,
                                             headers={"X-Demo-Token": TOKEN, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    response.read()
                results[method] += 1
                if method == "POST":
                    created.append(name)
            except OSError as error:
                errors.append(f"{time.strftime('%H:%M:%S')} {method} {path}: {error}")
        time.sleep(0.05)


workers = [threading.Thread(target=send, args=(index,)) for index in range(6)]
for thread in workers:
    thread.start()
for thread in workers:
    thread.join()
REPORT.write_text(json.dumps({"requests": results, "created": created, "errors": errors}))
