#!/usr/bin/env python3
"""Log QA agent results to the Test Strategy Google Sheet. Standard library + openssl.

Auth: GOOGLE_SERVICE_ACCOUNT_JSON holds a service account key (JSON). Share the
sheet with the service account's client_email as Editor.

Commands:
  sheets_log.py legend --sheet-id ID --out legend.json
      Reads the allowed Test Type and Priority values from the Legend tab
      (falls back to the built-in lists if the sheet can't be read).
  sheets_log.py append --sheet-id ID --tests tests.json --run run.json [--allure-map map.json]
      Appends one row per test to 'Test Log' (columns A to U). Never touches
      other tabs or existing rows.

run.json keys: issue_key, summary, status, pr_url, run_url, report_url,
environment, triggered_by, framework, timezone.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

SCOPE = "https://www.googleapis.com/auth/spreadsheets"
API = "https://sheets.googleapis.com/v4/spreadsheets"
TOKEN_URL = os.environ.get("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
API = os.environ.get("GOOGLE_SHEETS_API", API)

DEFAULT_TYPES = ["Functional", "Negative", "Boundary", "Role / permission", "Regression", "Smoke",
                 "API", "UI / E2E", "Integration", "Accessibility", "Performance", "Security"]
DEFAULT_PRIORITIES = ["P1 - Critical", "P2 - High", "P3 - Medium", "P4 - Low"]
RESULTS = {"passed": "Passed", "failed": "Failed", "broken": "Broken", "blocked": "Blocked", "skipped": "Skipped"}


def die(msg: str) -> None:
    print(f"sheets_log.py: {msg}", file=sys.stderr)
    sys.exit(1)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def access_token() -> str:
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        die("GOOGLE_SERVICE_ACCOUNT_JSON is not set")
    try:
        sa = json.loads(raw)
        email, key = sa["client_email"], sa["private_key"]
    except (json.JSONDecodeError, KeyError):
        die("GOOGLE_SERVICE_ACCOUNT_JSON is not a service account key")
    now = int(time.time())
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(json.dumps({"iss": email, "scope": SCOPE, "aud": TOKEN_URL,
                              "iat": now, "exp": now + 3600}).encode())
    unsigned = f"{header}.{claims}".encode()
    with tempfile.NamedTemporaryFile("w", delete=False) as kf:
        kf.write(key)
        key_path = kf.name
    try:
        os.chmod(key_path, 0o600)
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key_path],
                             input=unsigned, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        die(f"could not sign the token with openssl: {e}")
    finally:
        os.unlink(key_path)
    jwt = f"{header}.{claims}.{_b64(sig)}"
    body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": jwt}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=60) as r:
            return json.loads(r.read())["access_token"]
    except (urllib.error.URLError, KeyError, json.JSONDecodeError) as e:
        die(f"token request failed: {e}")
    return ""


def call(method: str, url: str, token: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        die(f"{method} {url.split('?')[0]} failed: HTTP {e.code} {e.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as e:
        die(f"{method} failed: {e.reason}")
    return {}


def _text(v) -> str:
    """Plain text that Sheets will never treat as a formula."""
    s = "" if v is None else str(v).strip()
    if s[:1] in ("=", "+", "-", "@"):
        s = "'" + s
    return s


def cmd_legend(a) -> None:
    out = {"types": DEFAULT_TYPES, "priorities": DEFAULT_PRIORITIES, "source": "built-in"}
    try:
        token = access_token()
        q = urllib.parse.urlencode([("ranges", "Legend!A17:A28"), ("ranges", "Legend!A11:A14")])
        data = call("GET", f"{API}/{a.sheet_id}/values:batchGet?{q}", token)
        vr = data.get("valueRanges", [])
        types = [r[0] for r in (vr[0].get("values") or []) if r and r[0]] if vr else []
        pris = [r[0] for r in (vr[1].get("values") or []) if r and r[0]] if len(vr) > 1 else []
        if types and pris:
            out = {"types": types, "priorities": pris, "source": "sheet"}
    except SystemExit:
        print("::warning::Could not read the sheet's Legend; using built-in lists", file=sys.stderr)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)


def _pick(value, allowed: list[str], default: str) -> str:
    v = str(value or "").strip()
    for item in allowed:
        if v.lower() == item.lower():
            return item
    for item in allowed:  # "P2" -> "P2 - High"
        if v and item.lower().startswith(v.lower()):
            return item
    return default


def cmd_append(a) -> None:
    with open(a.run, encoding="utf-8") as fh:
        run = json.load(fh)
    tests = []
    if a.tests and os.path.isfile(a.tests):
        with open(a.tests, encoding="utf-8") as fh:
            tests = json.load(fh)
        if not isinstance(tests, list):
            tests = []
    links = {}
    if a.allure_map and os.path.isfile(a.allure_map):
        with open(a.allure_map, encoding="utf-8") as fh:
            links = json.load(fh)
    legend = {"types": DEFAULT_TYPES, "priorities": DEFAULT_PRIORITIES}
    if a.legend and os.path.isfile(a.legend):
        with open(a.legend, encoding="utf-8") as fh:
            legend.update(json.load(fh))

    try:
        from zoneinfo import ZoneInfo
        now = dt.datetime.now(ZoneInfo(run.get("timezone") or "Africa/Cairo"))
    except Exception:  # noqa: BLE001 - missing tz data: fall back to UTC
        now = dt.datetime.now(dt.timezone.utc)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    key = run.get("issue_key", "")
    report = links.get("__report__") or run.get("report_url", "")

    if not tests and run.get("status") == "blocked":
        tests = [{"id": f"{key}-BLOCKED", "title": "Story not testable yet", "status": "blocked",
                  "notes": "See the Jira comment for the agent's questions."}]

    rows = []
    for t in tests:
        if not isinstance(t, dict):
            continue
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(t.get("steps") or [], 1))
        evidence = ""
        for name in (t.get("allure_name"), t.get("title"), t.get("id")):
            if name and str(name) in links:
                evidence = links[str(name)]
                break
        evidence = evidence or report
        dur = t.get("duration_s")
        try:
            dur = round(float(dur), 1) if dur not in (None, "") else ""
        except (TypeError, ValueError):
            dur = ""
        rows.append([
            stamp,
            _text(key),
            _text(run.get("summary")),
            _text(t.get("id")),
            _text(t.get("title")),
            _text(t.get("ac")),
            _pick(t.get("type"), legend["types"], ""),
            _pick(t.get("priority"), legend["priorities"], ""),
            _text(steps),
            _text(t.get("expected")),
            _text(t.get("actual")),
            RESULTS.get(str(t.get("status") or "").lower(), "Broken"),
            dur,
            _text(evidence),
            _text(run.get("pr_url")),
            _text(run.get("run_url")),
            _text(run.get("environment")),
            _text(t.get("framework") or run.get("framework")),
            _text(t.get("defect_key")),
            _text(run.get("triggered_by")),
            _text(t.get("notes")),
        ])
    if not rows:
        print("No tests to log")
        return
    if a.dry_run:
        json.dump(rows, sys.stdout, indent=1, ensure_ascii=False)
        return
    token = access_token()
    rng = urllib.parse.quote("'Test Log'!A1", safe="")
    q = "valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS"
    res = call("POST", f"{API}/{a.sheet_id}/values/{rng}:append?{q}", token, {"values": rows})
    print(f"Logged {len(rows)} row(s) to {res.get('updates', {}).get('updatedRange', 'Test Log')}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("legend")
    lg.add_argument("--sheet-id", required=True)
    lg.add_argument("--out", required=True)
    lg.set_defaults(fn=cmd_legend)
    ap = sub.add_parser("append")
    ap.add_argument("--sheet-id", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--tests", default="")
    ap.add_argument("--allure-map", default="")
    ap.add_argument("--legend", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.set_defaults(fn=cmd_append)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
