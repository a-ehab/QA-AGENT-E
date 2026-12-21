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


def fmt_secs(x) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return ""
    if v < 60:
        return f"{v:.1f}s"
    m, sec = divmod(int(round(v)), 60)
    return f"{m}m {sec}s" if m < 60 else f"{m // 60}h {m % 60}m"


def local_time(tz: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        from datetime import datetime
        now = datetime.now(ZoneInfo(tz))
        city = tz.split("/")[-1].replace("_", " ")
        return f"{now:%d/%m/%Y, %H:%M:%S} ({city})"
    except Exception:  # unknown zone or no tzdata
        from datetime import datetime, timezone
        return f"{datetime.now(timezone.utc):%d/%m/%Y, %H:%M:%S} (UTC)"


def device_of(t: dict) -> str:
    if t.get("device"):
        return str(t["device"])
    kind = str(t.get("type") or "").lower()
    if os.environ.get("ANDROID_EMULATOR_ACTIVE") == "1" and any(
            str(e).lower().endswith((".mp4", ".mov")) for e in t.get("evidence") or []):
        return "android-emulator"
    if "api" in kind or "integration" in kind:
        return "api"
    if "unit" in kind:
        return "node"
    if "ui" in kind or "e2e" in kind:
        return "chromium-desktop"
    return kind or "-"


def details_of(t: dict) -> str:
    """The 📝 line: the agent's key details (accounts, data, ids), else its notes."""
    parts = []
    det = t.get("details")
    if isinstance(det, dict):
        parts = [f"{k}: {v}" for k, v in det.items() if str(v).strip()]
    elif isinstance(det, list):
        parts = [str(x) for x in det if str(x).strip()]
    elif det:
        parts = [str(det)]
    status = str(t.get("status") or "").lower()
    if t.get("notes"):
        parts.append(f"Note: {t['notes']}")
    if status in ("failed", "broken") and t.get("actual") and not t.get("notes"):
        parts.append(f"Actual: {t['actual']}")
    if t.get("defect_key"):
        parts.append(f"Bug: {t['defect_key']}")
    return "  •  ".join(esc(cut(p, 400)) for p in parts)


def build_report(a, tests: list[dict], meta: dict, counts: dict, status: str) -> list[dict]:
    ticket = f"<{a.jira_link}|{esc(a.issue)}>" if a.jira_link.startswith("https://") else esc(a.issue)
    title = f"*{ticket} – {esc(meta['title'])}*" if meta["title"] else f"*{ticket}*"
    n = len(tests)
    bad = counts["failed"] + counts["broken"]
    total_s = sum(float(t.get("duration_s") or 0) for t in tests if isinstance(t.get("duration_s"), (int, float)))
    took = fmt_secs(total_s) if total_s else (fmt_secs(a.duration_s) if a.duration_s else "")
    if status == "blocked":
        line = "⏸️ *Not automated* • questions for the story owner"
    elif n == 0:
        line = "🔴 *No tests were produced*"
    elif bad == 0 and counts["skipped"] == 0:
        line = f"🟢 *All {n} passed*"
    elif bad == 0:
        line = f"🟡 *{counts['passed']} passed, {counts['skipped']} not run*"
    else:
        line = f"🔴 *{bad} failed, {counts['passed']} passed*"
    line += f"  •  {n} tests" if n else ""
    line += f"  •  {took}" if took else ""
    line += f"  •  {esc(a.engine)}" if getattr(a, "engine", "") else ""
    trigger = f"_Trigger: {esc(a.reason or a.triggered_by or 'manual')} • {local_time(a.timezone)}_"
    blocks: list[dict] = [{"type": "section", "text": {"type": "mrkdwn", "text": f"{title}\n\n{line}\n{trigger}"}}]

    if tests:
        blocks.append({"type": "divider"})
        room = 44  # Slack allows 50 blocks per message
        for t in tests[:room]:
            st = str(t.get("status") or "").lower()
            icon = {"passed": "✅", "failed": "❌", "broken": "❌", "skipped": "⏭️"}.get(st, "▫️")
            head = f"{icon} *{esc(t.get('id') or '')} {esc(t.get('title') or '')}*"
            dev = f"Device: `{esc(device_of(t))}`  •  {esc(st or '-')}"
            if t.get("duration_s") is not None and fmt_secs(t.get("duration_s")):
                dev += f"  •  {fmt_secs(t['duration_s'])}"
            text = head + "\n" + dev
            det = details_of(t)
            if det:
                text += "\n📝 " + det
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cut(text, 2900)}})
        if n > room:
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"…and {n - room} more tests in the full report"}]})
    elif a.summary and os.path.isfile(a.summary):
        with open(a.summary, encoding="utf-8") as fh:
            summary = md_to_mrkdwn(fh.read())
        if summary:
            blocks.append({"type": "divider"})
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cut(summary, 2900)}})

    links = []
    if a.evidence_url.startswith("https://"):
        links.append(f"🎥 <{a.evidence_url}|Videos & screenshots>")
    if a.allure_url.startswith("https://"):
        links.append(f"📊 <{a.allure_url}|Full HTML report>")
    elif a.allure_file and os.path.isfile(a.allure_file):
        links.append("📊 Full HTML report (file below)")
    if a.pr.startswith("https://"):
        links.append(f"🔀 <{a.pr}|Pull request>")
    if a.run_url.startswith("https://"):
        links.append(f"⚙️ <{a.run_url}|GitHub run>")
    if links:
        blocks.append({"type": "divider"})
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "   |   ".join(links)}]})
    return blocks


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
    ap.add_argument("--engine", default="", help="test engine name, e.g. SHAFT Engine")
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
    if a.engine:
        lines.append(f"*Engine:* {esc(a.engine)}")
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
    ap.add_argument("--evidence-url", default="", help="where the videos and screenshots are (Jira ticket or run artifacts)")
    ap.add_argument("--timezone", default="Africa/Cairo")
    ap.add_argument("--engine", default="", help="test engine name, e.g. SHAFT Engine")
    a = ap.parse_args()

    tests = load_tests(a.tests) if a.tests else []
    meta = story_meta(a.story)
    a.reason = reason(a.triggered_by, meta["assignee"]) if a.triggered_by else ""
    counts = {s: 0 for s in ("passed", "failed", "broken", "skipped")}
    for t in tests:
        s = str(t.get("status") or "").lower()
        if s in counts:
            counts[s] += 1
    status = a.status if a.status in HEADLINE else ("failed" if counts["failed"] + counts["broken"] else "passed")

    blocks = build_report(a, tests, meta, counts, status)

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
