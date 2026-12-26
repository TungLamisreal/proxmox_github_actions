#!/usr/bin/env python3
import argparse
import json


def main():
    parser = argparse.ArgumentParser(description="Fail the workflow unless every required job succeeded")
    parser.add_argument("--required", nargs="+", required=True)
    parser.add_argument("--results", type=json.loads, required=True)
    args = parser.parse_args()

    results = {job: needs["result"] for job, needs in args.results.items()}
    failed = []
    for job in sorted({*results, *args.required}):
        result = results.get(job, "missing")
        level = ""
        if job in args.required and result != "success":
            failed.append(job)
            level = "::error::"
        elif result in ("failure", "cancelled"):
            level = "::warning::"
        print(f"{level}{job}: {result}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
