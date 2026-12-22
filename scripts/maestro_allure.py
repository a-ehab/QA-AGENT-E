#!/usr/bin/env python3
"""Turn the agent's Maestro (Android emulator) tests into full Allure results.

  maestro_allure.py TESTS_JSON RESULTS_DIR [--repo-root .] [--issue KEY] [--max-mb 50]

Maestro only writes JUnit XML, which Allure shows as a bare pass/fail line.
For every entry in tests.json that ran on an Android device (device starts with
"android", or its file is a .yaml/.yml flow), this writes a native Allure
result with the test steps, expected/actual, the failure message and the
screen recording and screenshots attached. The matching Maestro JUnit file
(maestro-<test-id>.xml) is then removed so the test is not listed twice.

With --fill-missing, every other tests.json entry that has no Allure result yet
(no result or JUnit test case with its allure_name or title) is added the same
way, so the report always lists every test the run reports to Jira and Slack,
even when a test framework had no Allure reporter set up.
"""
import argparse
import glob
import json
import mimetypes
import os
import shutil
import sys
import time
import uuid
import xml.etree.ElementTree as ET

MEDIA = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}
STATUSES = {"passed", "failed", "broken", "skipped"}


def is_mobile(t: dict) -> bool:
    dev = str(t.get("device") or "").lower()
    f = str(t.get("file") or "").lower()
    return dev.startswith("android") or f.endswith((".yaml", ".yml"))


def existing_names(results: str) -> set[str]:
    names: set[str] = set()
    for path in glob.glob(os.path.join(results, "*-result.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                r = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        for k in ("name", "fullName"):
            if r.get(k):
                names.add(str(r[k]))
    for path in glob.glob(os.path.join(results, "*.xml")):
        if os.path.basename(path).startswith("maestro-"):
            continue
        try:
            for case in ET.parse(path).getroot().iter("testcase"):
                if case.get("name"):
                    names.add(case.get("name"))
        except (OSError, ET.ParseError):
            continue
    return names


def suite_of(t: dict) -> tuple[str, str]:
    dev = str(t.get("device") or "").lower()
    if is_mobile(t):
        return "Mobile UI (Maestro)", "maestro"
    if dev == "api":
        return "API", ""
    if dev == "node":
        return "Unit", ""
    return "UI", ""


def junit_failure(path: str) -> str:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return ""
    for tag in ("failure", "error"):
        for el in root.iter(tag):
            msg = (el.get("message") or el.text or "").strip()
            if msg:
                return msg[:2000]
    return ""


def media_files(t: dict, repo_root: str, max_bytes: int) -> list[str]:
    """Evidence files plus anything Maestro left in .qa-agent-out/maestro/<id>/."""
    root = os.path.realpath(repo_root)
    paths = [str(p) for p in t.get("evidence") or []]
    tid = str(t.get("id") or "")
    if tid:
        base = os.path.join(root, ".qa-agent-out", "maestro", tid)
        # Files at the top (the screen recording) plus only the newest attempt
        # folder: earlier failed attempts would show the wrong screenshots.
        for p in sorted(glob.glob(os.path.join(base, "*"))):
            if os.path.isfile(p):
                paths.append(os.path.relpath(p, root))
        subdirs = [d for d in glob.glob(os.path.join(base, "*")) if os.path.isdir(d)]
        if subdirs:
            newest = max(subdirs, key=os.path.getmtime)
            for p in sorted(glob.glob(os.path.join(newest, "**", "*"), recursive=True)):
                paths.append(os.path.relpath(p, root))
    out, seen = [], set()
    for p in paths:
        full = os.path.realpath(os.path.join(root, p))
        if full in seen or not full.startswith(root + os.sep) or not os.path.isfile(full):
            continue
        if os.path.splitext(full)[1].lower() not in MEDIA or os.path.getsize(full) > max_bytes:
            continue
        seen.add(full)
        out.append(full)
    # Video first, then screenshots in name order.
    return sorted(out, key=lambda f: (not MEDIA[os.path.splitext(f)[1].lower()].startswith("video"), f))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tests")
    ap.add_argument("results")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--issue", default="")
    ap.add_argument("--max-mb", type=float, default=50)
    ap.add_argument("--fill-missing", action="store_true",
                    help="also add any non-mobile test that has no Allure result yet")
    a = ap.parse_args()

    try:
        with open(a.tests, encoding="utf-8") as fh:
            tests = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(tests, list):
        return
    os.makedirs(a.results, exist_ok=True)
    max_bytes = int(a.max_mb * 1024 * 1024)
    now = int(time.time() * 1000)
    written = 0
    present = existing_names(a.results) if a.fill_missing else set()

    for t in tests:
        if not isinstance(t, dict):
            continue
        if not is_mobile(t):
            if not a.fill_missing:
                continue
            if {str(t.get("allure_name") or ""), str(t.get("title") or "")} & present:
                continue
        tid = str(t.get("id") or f"mobile-{written + 1}")
        status = str(t.get("status") or "unknown").lower()
        if status not in STATUSES:
            status = "unknown"
        junit = os.path.join(a.results, f"maestro-{tid}.xml")
        message = junit_failure(junit) if os.path.isfile(junit) else ""
        dur = int(float(t.get("duration_s") or 0) * 1000)
        start = now - dur

        attachments = []
        for full in media_files(t, a.repo_root, max_bytes):
            ext = os.path.splitext(full)[1].lower()
            src = f"{uuid.uuid4()}-attachment{ext}"
            shutil.copyfile(full, os.path.join(a.results, src))
            kind = "Screen recording" if MEDIA[ext].startswith("video") else "Screenshot"
            attachments.append({"name": f"{kind}: {os.path.basename(full)}", "source": src,
                                "type": MEDIA.get(ext) or mimetypes.guess_type(full)[0]})

        # Only the test's overall result is known, so steps carry it when the
        # test passed and stay neutral otherwise; the failure goes on the test.
        step_status = "passed" if status == "passed" else "unknown"
        steps = [{"name": str(s), "status": step_status, "stage": "finished", "start": start, "stop": start}
                 for s in t.get("steps") or []]

        desc = []
        if t.get("ac"):
            desc.append(f"**Acceptance criterion:** {t['ac']}")
        if t.get("expected"):
            desc.append(f"**Expected:** {t['expected']}")
        if t.get("actual"):
            desc.append(f"**Actual:** {t['actual']}")
        if t.get("notes"):
            desc.append(f"**Notes:** {t['notes']}")
        for k, v in (t.get("details") or {}).items() if isinstance(t.get("details"), dict) else []:
            desc.append(f"**{k}:** {v}")

        suite, framework = suite_of(t)
        labels = [{"name": "suite", "value": suite},
                  {"name": "host", "value": str(t.get("device") or "android-emulator")}]
        if framework:
            labels.append({"name": "framework", "value": framework})
        if a.issue:
            labels.append({"name": "story", "value": a.issue})
        if t.get("priority"):
            labels.append({"name": "tag", "value": str(t["priority"])})
        if t.get("type"):
            labels.append({"name": "tag", "value": str(t["type"])})

        name = str(t.get("allure_name") or t.get("title") or tid)
        result = {
            "uuid": str(uuid.uuid4()),
            "historyId": f"{a.issue}:{tid}",
            "testCaseId": tid,
            "name": name,
            "fullName": f"{t.get('file') or framework or 'test'}#{name}",
            "status": status,
            "statusDetails": {"message": message or (str(t.get("actual") or "") if status != "passed" else "")},
            "stage": "finished",
            "description": "\n\n".join(desc),
            "steps": steps,
            "attachments": attachments,
            "parameters": [{"name": "Test ID", "value": tid}],
            "labels": labels,
            "links": [],
            "start": start,
            "stop": now,
        }
        with open(os.path.join(a.results, f"{result['uuid']}-result.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
        if os.path.isfile(junit):
            os.remove(junit)
        written += 1

    print(f"Tests added to Allure from tests.json: {written}", file=sys.stderr)


if __name__ == "__main__":
    main()
