#!/usr/bin/env python3
"""Map Allure test names to deep links in a published (multi-file) Allure 2 report.

  allure_map.py REPORT_DIR BASE_URL > allure-map.json

REPORT_DIR is the output of `allure generate` (not --single-file).
BASE_URL is where that folder is served, e.g. https://acme.github.io/web-tests/qa-agent/QA-1/run-7/
The map has one key per test name and full name, plus "__report__" for the report itself.
"""
import glob
import json
import os
import sys


def main() -> None:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    report, base = sys.argv[1], sys.argv[2].rstrip("/") + "/"
    links = {"__report__": base}
    for path in glob.glob(os.path.join(report, "data", "test-cases", "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                case = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        uid = case.get("uid")
        if not uid:
            continue
        url = f"{base}#testresult/{uid}"
        for k in (case.get("name"), case.get("fullName")):
            if k:
                links.setdefault(str(k), url)
    json.dump(links, sys.stdout, indent=2)


if __name__ == "__main__":
    main()
