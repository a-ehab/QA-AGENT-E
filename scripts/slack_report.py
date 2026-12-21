#!/usr/bin/env python3
"""Post the QA agent's run report to a Slack channel.

One message per run: the Jira ticket, how many test cases were generated and
how they did, the PR, the Allure report and run links, the failing tests and
the agent's summary. Screenshots, recordings and the single-file Allure report
are uploaded as replies in the message's thread.

Needs a Slack app bot token (SLACK_BOT_TOKEN, scopes chat:write and files:write)
and the bot invited to the channel. Standard library only.

Usage:
  slack_report.py start --channel C0123ABCD --issue MA-109 --jira-link URL --story story.md \
      --run-url URL --triggered-by "Jira automation" [--emulator "monitor app"] \
      [--test-types '{"admin-web": "Browser (Playwright)"}'] --state-out thread.json
  slack_report.py --channel C0123ABCD --issue MA-109 --jira-link URL --status failed \
      --tests .qa-agent-out/tests.json --summary .qa-agent-out/summary.md \
      --story .qa-agent-out/story.md [--pr URL] [--allure-url URL] \
      [--allure-file .qa-agent-out/allure-report/index.html] [--run-url URL] \
      [--duration-s 380] [--triggered-by "Jira automation"] [--max-files 10] [--max-mb 20]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://slack.com/api/"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv"}
STATUS_ICON = {"passed": "✅", "failed": "❌", "broken": "⚠️", "skipped": "⏭️"}
HEADLINE = {
    "passed": "✅ All tests passed",
    "failed": "❌ Some tests failed",
    "blocked": "⏸️ Not automated: questions for the story owner",
}


def token() -> str:
    t = os.environ.get("SLACK_BOT_TOKEN", "").strip()
    if not t:
        sys.exit("SLACK_BOT_TOKEN is not set")
    return t


def call(method: str, payload: dict | None = None, form: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token()}"}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        data = json.dumps(payload or {}).encode()
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(API + method, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.loads(r.read().decode())
    if not out.get("ok"):
        raise RuntimeError(f"{method}: {out.get('error')} {out.get('response_metadata', '')}")
    return out


def esc(text: str) -> str:
    """Escape text written by the agent or in Jira, so it can't ping @channel or fake links."""
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def md_to_mrkdwn(md: str) -> str:
    out = []
    for line in esc(md).splitlines():
        h = re.match(r"^#{1,6}\s+(.*)", line)
        if h:
            line = f"*{h.group(1).strip()}*"
        line = re.sub(r"\*\*(.+?)\*\*", r"*\1*", line)
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        out.append(line)
    return "\n".join(out).strip()


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 20].rstrip() + "\n…(cut, see the PR)"


def story_meta(path: str) -> dict:
    meta = {"title": "", "type": "", "parent": "", "labels": "", "assignee": ""}
    if not path or not os.path.isfile(path):
        return meta
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("# ") and not meta["title"]:
                meta["title"] = line[2:].split(":", 1)[-1].strip()
            m = re.match(r"- \*\*(Type|Parent / epic|Labels|Assignee):\*\* (.*)", line)
            if m:
                meta[{"Type": "type", "Parent / epic": "parent", "Labels": "labels",
                      "Assignee": "assignee"}[m.group(1)]] = m.group(2).strip()
    return meta


def load_tests(path: str) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def evidence_files(tests: list[dict], root: str, max_bytes: int, limit: int) -> list[tuple[str, str]]:
    """(path, title) of screenshots and recordings, images first, inside the repo only."""
    root = os.path.realpath(root)
    found: list[tuple[int, str, str]] = []
    seen = set()
    for t in tests:
        tid = str(t.get("id") or "test")
        for p in t.get("evidence") or []:
            full = os.path.realpath(os.path.join(root, str(p)))
            ext = os.path.splitext(full)[1].lower()
            if full in seen or not full.startswith(root + os.sep) or not os.path.isfile(full):
                continue
            if ext not in IMAGE_EXT | VIDEO_EXT:
                continue
            if os.path.getsize(full) > max_bytes:
                print(f"::notice::Not sending {p} to Slack: larger than the limit", file=sys.stderr)
                continue
            seen.add(full)
            status = str(t.get("status") or "").lower()
            # Failed tests first, then images before videos.
            rank = (0 if status in ("failed", "broken") else 2) + (0 if ext in IMAGE_EXT else 1)
            found.append((rank, full, f"{tid} {STATUS_ICON.get(status, '')} {os.path.basename(full)}".strip()))
    found.sort(key=lambda x: x[0])
    return [(f, title) for _, f, title in found[:limit]]


def upload(paths: list[tuple[str, str]], channel_id: str, thread_ts: str, comment: str) -> int:
    ids = []
    for path, title in paths:
        size = os.path.getsize(path)
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", title.split(" ")[0] + "-" + os.path.basename(path))
        try:
            u = call("files.getUploadURLExternal", form={"filename": name, "length": str(size)})
            with open(path, "rb") as fh:
                req = urllib.request.Request(u["upload_url"], data=fh.read(), method="POST",
                                             headers={"Content-Type": "application/octet-stream"})
            with urllib.request.urlopen(req, timeout=300) as r:
                r.read()
            ids.append({"id": u["file_id"], "title": title})
        except (RuntimeError, urllib.error.URLError, OSError) as e:
            print(f"::warning::Slack upload of {os.path.basename(path)} failed: {e}", file=sys.stderr)
    if ids:
        call("files.completeUploadExternal", payload={
            "files": ids, "channel_id": channel_id, "thread_ts": thread_ts, "initial_comment": comment,
        })
    return len(ids)


def test_types(labels: str, emulator: str, mapping_json: str) -> list[str]:
    """What will run, from the ticket's labels (slack_test_types maps label -> text)."""
    labels_l = [x.strip().lower() for x in labels.split(",") if x.strip()]
    try:
        mapping = {str(k).lower(): str(v) for k, v in (json.loads(mapping_json or "{}") or {}).items()}
    except ValueError:
        mapping = {}
    out: list[str] = []
    for lab in labels_l:
        if lab in mapping and mapping[lab] not in out:
            out.append(mapping[lab])
    if not mapping:
        if any(re.search(r"web|ui|frontend|front-end|portal|admin", lab) for lab in labels_l):
            out.append("Browser UI tests")
        if any(re.search(r"api|backend|back-end|service", lab) for lab in labels_l):
            out.append("API tests")
    if emulator:
        out.append(f"Mobile UI tests on an Android emulator ({emulator})")
    return out or ["Chosen by the agent from the story and the code"]


def reason(triggered_by: str, assignee: str) -> str:
    t = (triggered_by or "").strip()
    if t.lower() in ("jira automation", "repository_dispatch"):
        return f"assigned to {assignee} in Jira" if assignee else "assigned in Jira"
    if t.lower().startswith("chat request"):
        who = t[len("chat request"):].strip(" :-()")
        return f"asked from chat by {who}" if who else "asked from chat"
    if t.lower() in ("manual", "workflow_dispatch"):
        return "started by hand from GitHub Actions"
    return t or "started"


def cmd_start(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="slack_report.py start")
    ap.add_argument("--channel", required=True)
    ap.add_argument("--issue", required=True)
    ap.add_argument("--jira-link", default="")
    ap.add_argument("--story", default="")
    ap.add_argument("--run-url", default="")
    ap.add_argument("--triggered-by", default="")
    ap.add_argument("--emulator", default="")
    ap.add_argument("--test-types", default="{}")
    ap.add_argument("--state-out", default="")
    a = ap.parse_args(argv)
    meta = story_meta(a.story)
    ticket = f"<{a.jira_link}|{esc(a.issue)}>" if a.jira_link.startswith("https://") else esc(a.issue)
    why = reason(a.triggered_by, meta["assignee"])
    kinds = test_types(meta["labels"], a.emulator, a.test_types)
    lines = [
        f"🧪 *Starting to test {ticket}* {esc(meta['title'])}",
        f"*Why:* {esc(why)}",
        "*Will run:* " + esc(", ".join(kinds)),
    ]
    extra = [x for x in (meta["type"] and f"Type: {esc(meta['type'])}",
                         meta["parent"] and f"Parent: {esc(meta['parent'])}",
                         meta["labels"] and f"Labels: {esc(meta['labels'])}") if x]
    blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}}]
    ctx = extra + ([f"<{a.run_url}|Live run log>"] if a.run_url.startswith("https://") else [])
    if ctx:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "  ·  ".join(ctx)}]})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "⏳ In progress. The report will follow in this thread."}]})
    msg = call("chat.postMessage", payload={"channel": a.channel, "text": f"Starting to test {a.issue} ({why})",
                                            "blocks": blocks, "unfurl_links": False, "unfurl_media": False})
    print(f"Posted the start message to Slack channel {msg['channel']}")
    if a.state_out:
        with open(a.state_out, "w", encoding="utf-8") as fh:
            json.dump({"channel": msg["channel"], "ts": msg["ts"], "blocks": blocks[:-1]}, fh)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channel", required=True, help="channel ID (C...) or name")
    ap.add_argument("--issue", required=True)
    ap.add_argument("--jira-link", default="")
    ap.add_argument("--status", default="failed")
    ap.add_argument("--tests", default="")
    ap.add_argument("--summary", default="")
    ap.add_argument("--story", default="")
    ap.add_argument("--pr", default="")
    ap.add_argument("--allure-url", default="")
    ap.add_argument("--allure-file", default="")
    ap.add_argument("--run-url", default="")
    ap.add_argument("--duration-s", type=int, default=0)
    ap.add_argument("--triggered-by", default="")
    ap.add_argument("--repo-root", default=".")
    ap.add_argument("--max-files", type=int, default=10)
    ap.add_argument("--max-mb", type=float, default=20)
    ap.add_argument("--no-evidence", action="store_true")
    ap.add_argument("--channel-id", default="", help="with --thread-ts: reply in the start message's thread")
    ap.add_argument("--thread-ts", default="")
    ap.add_argument("--start-state", default="", help="start message state file, to mark it finished")
    a = ap.parse_args()

    tests = load_tests(a.tests) if a.tests else []
    meta = story_meta(a.story)
    counts = {s: 0 for s in ("passed", "failed", "broken", "skipped")}
    for t in tests:
        s = str(t.get("status") or "").lower()
        if s in counts:
            counts[s] += 1
    status = a.status if a.status in HEADLINE else ("failed" if counts["failed"] + counts["broken"] else "passed")

    ticket = f"<{a.jira_link}|{esc(a.issue)}>" if a.jira_link.startswith("https://") else esc(a.issue)
    lines = [f"*{ticket}* {esc(meta['title'])}"]
    extra = [x for x in (meta["type"] and f"Type: {esc(meta['type'])}",
                         meta["parent"] and f"Parent: {esc(meta['parent'])}",
                         meta["labels"] and f"Labels: {esc(meta['labels'])}") if x]
    if extra:
        lines.append(" · ".join(extra))

    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": f"QA agent · {a.issue} · {HEADLINE[status]}"[:150]}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "\n".join(lines)}},
    ]
    if status != "blocked":
        fields = [
            f"*Test cases generated*\n{len(tests)}",
            f"*Passed*\n{counts['passed']}",
            f"*Failed*\n{counts['failed'] + counts['broken']}",
            f"*Not run / skipped*\n{counts['skipped']}",
        ]
        if a.duration_s:
            fields.append(f"*Run time*\n{a.duration_s // 60} min {a.duration_s % 60} s")
        if a.triggered_by:
            fields.append(f"*Started by*\n{esc(a.triggered_by)}")
        blocks.append({"type": "section", "fields": [{"type": "mrkdwn", "text": f} for f in fields]})

    links = []
    if a.pr.startswith("https://"):
        links.append(f"<{a.pr}|Pull request>")
    if a.allure_url.startswith("https://"):
        links.append(f"<{a.allure_url}|Allure report>")
    elif a.allure_file and os.path.isfile(a.allure_file):
        links.append("Allure report: attached in the thread")
    if a.run_url.startswith("https://"):
        links.append(f"<{a.run_url}|Run log>")
    if links:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "  ·  ".join(links)}]})

    bad = [t for t in tests if str(t.get("status") or "").lower() in ("failed", "broken")]
    if bad:
        rows = []
        for t in bad[:10]:
            note = t.get("notes") or t.get("actual") or ""
            defect = f" (bug {esc(t['defect_key'])})" if t.get("defect_key") else ""
            rows.append(f"• *{esc(t.get('id'))}* {esc(t.get('title'))}{defect}" + (f"\n    _{esc(cut(str(note), 300))}_" if note else ""))
        if len(bad) > 10:
            rows.append(f"…and {len(bad) - 10} more")
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cut("*Failing tests (possible bugs)*\n" + "\n".join(rows), 2900)}})

    if a.summary and os.path.isfile(a.summary):
        with open(a.summary, encoding="utf-8") as fh:
            summary = md_to_mrkdwn(fh.read())
        if summary:
            blocks.append({"type": "divider"})
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cut("*Summary and notes*\n" + summary, 2900)}})

    fallback = f"QA agent {a.issue}: {HEADLINE[status]} ({counts['passed']}/{len(tests)} passed)"
    payload = {"channel": a.channel, "text": fallback, "blocks": blocks, "unfurl_links": False, "unfurl_media": False}
    if a.thread_ts and a.channel_id:
        # Reply under the "Starting to test" message, and show it in the channel too.
        payload.update({"channel": a.channel_id, "thread_ts": a.thread_ts, "reply_broadcast": True})
    msg = call("chat.postMessage", payload=payload)
    channel_id = msg["channel"]
    ts = a.thread_ts if (a.thread_ts and a.channel_id) else msg["ts"]
    print(f"Posted the report to Slack channel {channel_id}")
    if a.thread_ts and a.channel_id:
        done = [{"type": "context", "elements": [{"type": "mrkdwn", "text": f"Finished: {HEADLINE[status]} · {counts['passed']} of {len(tests)} passed. Report in the thread."}]}]
        start_blocks = []
        if a.start_state and os.path.isfile(a.start_state):
            with open(a.start_state, encoding="utf-8") as fh:
                start_blocks = json.load(fh).get("blocks") or []
        try:
            call("chat.update", payload={"channel": a.channel_id, "ts": a.thread_ts,
                                         "text": f"Tested {a.issue}: {HEADLINE[status]}", "blocks": start_blocks + done})
        except RuntimeError as e:
            print(f"::notice::Could not update the start message: {e}", file=sys.stderr)

    files: list[tuple[str, str]] = []
    if a.allure_file and os.path.isfile(a.allure_file):
        files.append((a.allure_file, f"{a.issue} Allure report (open in a browser)"))
    if not a.no_evidence:
        files += evidence_files(tests, a.repo_root, int(a.max_mb * 1024 * 1024), max(0, a.max_files))
    if files:
        n = upload(files, channel_id, ts, f"Allure report, screenshots and recordings for {a.issue}")
        print(f"Uploaded {n} file(s) to the thread")


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "start":
            cmd_start(sys.argv[2:])
        else:
            main()
    except (RuntimeError, urllib.error.URLError) as e:
        print(f"::warning::Slack report failed: {e}", file=sys.stderr)
        sys.exit(1)
