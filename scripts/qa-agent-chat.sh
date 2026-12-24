#!/usr/bin/env bash
# Start a QA agent run and bring its report back, from any terminal or chat agent
# that has the GitHub CLI signed in. Uses only `gh api`.
#
#   qa-agent-chat.sh start  OWNER/REPO ISSUE-KEY [REF]   -> prints the run id and URL
#   (set QA_AGENT_ENGINE=shaft to run with SHAFT Engine, QA_AGENT_RUN_ON=pc|cloud to choose the machine,
#   QA_AGENT_HEADLESS=true to hide the emulator window on the PC)
#   qa-agent-chat.sh pc     OWNER/REPO                   -> ready | busy | offline
#   qa-agent-chat.sh status OWNER/REPO RUN_ID            -> queued | in_progress | completed:<conclusion>
#   qa-agent-chat.sh report OWNER/REPO RUN_ID [DIR]      -> prints run.json and summary.md
#   qa-agent-chat.sh run    OWNER/REPO ISSUE-KEY [REF]   -> start, wait (up to 90 min), report
set -euo pipefail

WORKFLOW="${QA_AGENT_WORKFLOW:-qa-agent.yml}"

die() { echo "qa-agent-chat: $*" >&2; exit 1; }
check_repo() { [[ "$1" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "repo must look like owner/name"; }
check_key()  { [[ "$1" =~ ^[A-Z][A-Z0-9_]+-[0-9]+$ ]] || die "'$1' is not a Jira issue key like QA-123"; }

start() {
  local repo=$1 key=$2 ref=${3:-}
  check_repo "$repo"; check_key "$key"
  if [ -z "$ref" ]; then ref=$(gh api "repos/$repo" --jq .default_branch); fi
  local since; since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  local extra=()
  if [ -n "${QA_AGENT_ENGINE:-}" ]; then extra=(-f "inputs[engine]=$QA_AGENT_ENGINE"); fi
  if [ -n "${QA_AGENT_RUN_ON:-}" ]; then extra+=(-f "inputs[run_on]=$QA_AGENT_RUN_ON"); fi
  if [ "${QA_AGENT_HEADLESS:-}" = true ]; then extra+=(-f "inputs[headless]=true"); fi
  gh api -X POST "repos/$repo/actions/workflows/$WORKFLOW/dispatches" \
    -f ref="$ref" -f "inputs[issue_key]=$key" -f "inputs[triggered_by]=Chat request" "${extra[@]}" >/dev/null
  local run=""
  for _ in $(seq 1 20); do
    sleep 3
    run=$(gh api "repos/$repo/actions/workflows/$WORKFLOW/runs?event=workflow_dispatch&per_page=20" \
      --jq ".workflow_runs[] | select(.display_title == \"QA Agent $key\" and .created_at >= \"$since\") | \"\(.id) \(.html_url)\"" | head -n 1)
    [ -n "$run" ] && break
  done
  [ -n "$run" ] || die "run started but not found yet; check https://github.com/$repo/actions"
  echo "$run"
}

pc() {
  check_repo "$1"
  gh api "repos/$1/actions/runners" --jq '[.runners[] | select(any(.labels[]; .name == "qa-pc"))]
    | if any(.status == "online" and (.busy | not)) then "ready" elif any(.status == "online") then "busy" else "offline" end'
}

status() {
  local repo=$1 id=$2
  check_repo "$repo"
  gh api "repos/$repo/actions/runs/$id" --jq 'if .status == "completed" then "completed:" + (.conclusion // "unknown") else .status end'
}

report() {
  local repo=$1 id=$2 dir=${3:-$(mktemp -d)}
  check_repo "$repo"
  local aid
  aid=$(gh api "repos/$repo/actions/runs/$id/artifacts" \
    --jq '.artifacts[] | select(.name | startswith("qa-agent-result-")) | .id' | head -n 1)
  [ -n "$aid" ] || die "no result artifact on run $id (it may still be running, or it failed early)"
  gh api "repos/$repo/actions/artifacts/$aid/zip" > "$dir/result.zip"
  (cd "$dir" && unzip -oq result.zip)
  echo "== run.json"; cat "$dir/run.json"; echo
  if [ -f "$dir/summary.md" ]; then echo "== summary.md"; cat "$dir/summary.md"; fi
}

run() {
  local repo=$1 key=$2 ref=${3:-}
  local out id url st
  out=$(start "$repo" "$key" "$ref"); id=${out%% *}; url=${out#* }
  echo "Started: $url"
  for _ in $(seq 1 90); do
    st=$(status "$repo" "$id")
    case "$st" in completed:*) break ;; esac
    sleep 60
  done
  echo "Finished: $st"
  report "$repo" "$id"
}

cmd=${1:-}; shift || true
case "$cmd" in
  start|status|report|run|pc) "$cmd" "$@" ;;
  *) sed -n '2,11p' "$0"; exit 2 ;;
esac
