#!/usr/bin/env bash
# Windows PC runner: ChaosEngine for one run, with all its tools in one folder.
#   pc_chaos_engine.sh prepare        makes the folder and points later steps at it
#   pc_chaos_engine.sh install [VER]  installs ChaosEngine with the user folders inside it
#   pc_chaos_engine.sh unhook         puts the checkout's git hooks setting back
#   pc_chaos_engine.sh delete         deletes the folder
set -euo pipefail
dir="$(cygpath -u "${QA_BUILD_DIR:?QA_BUILD_DIR is not set in the runner .env}")/ce-trial"
mark="$dir/made-by-qa-agent"

remove() {
  [ -e "$dir" ] || return 0
  if [ ! -f "$mark" ]; then echo "::warning::$dir was not made by the QA agent; leaving it alone"; return 1; fi
  # The marker goes last, so a folder that could not be emptied is still ours next time.
  for _ in 1 2 3; do
    find "$dir" -mindepth 1 -maxdepth 1 ! -name "$(basename "$mark")" -exec rm -rf -- {} + 2>/dev/null || true
    [ "$(ls -A "$dir")" = "$(basename "$mark")" ] && { rm -rf -- "$dir"; echo "Deleted $dir"; return 0; }
    sleep 5
  done
  echo "::warning::Could not delete all of $dir (a program may still use it). The next trial tries again, or delete it by hand."
  return 1
}

case "${1:-}" in
  prepare)
    remove
    mkdir -p "$dir/home" "$dir/local" "$dir/roaming"
    echo "Folder for ChaosEngine's tools, deleted after the run" > "$mark"
    git config --local --get core.hooksPath > "$RUNNER_TEMP/ce-hooks-before" || true
    w=$(cygpath -m "$dir")
    {
      echo "CHAOS_ENGINE_USER_DIR=$w/data"
      echo "CHAOS_ENGINE_STATE_DIR=$w/state"
      echo "CHAOS_ENGINE_CACHE_DIR=$w/cache"
      echo "CHAOS_ENGINE_PLAN_AUTO_PANE=0"
      echo "UV_CACHE_DIR=$w/uv-cache"
      echo "UV_TOOL_DIR=$w/uv-tools"
      echo "UV_TOOL_BIN_DIR=$w/bin"
      echo "UV_PYTHON_INSTALL_DIR=$w/python"
    } >> "$GITHUB_ENV" ;;
  install)
    [ -f "$mark" ] || { echo "Run prepare first"; exit 1; }
    w=$(cygpath -m "$dir")
    # install.sh refuses Git Bash, so Windows needs its own PowerShell installer.
    curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" -o "$dir/install.ps1"
    # Put uv where install.ps1 looks for it. Its own download step needs a .NET value
    # that is empty in Windows PowerShell 5.1 on some PCs ("null-valued expression").
    uv_version=0.14.0
    uv_sha=4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f
    mkdir -p "$dir/local/chaos-engine/bin"
    curl -fsSL --retry 3 "https://github.com/astral-sh/uv/releases/download/$uv_version/uv-x86_64-pc-windows-msvc.zip" -o "$dir/uv.zip"
    echo "$uv_sha  $dir/uv.zip" | sha256sum -c -
    python3 -I -m zipfile -e "$w/uv.zip" "$w/local/chaos-engine/bin"   # Git Bash may have no unzip
    flags=(-Scope project -Hosts claude -NoStoreSchedule -NoModifyPath -Yes)
    if [ -n "${2:-}" ]; then flags+=(-Version "$2"); fi
    # No winget installs of Git, Node or PowerShell, and no PATH change on someone's PC.
    env HOME="$w/home" USERPROFILE="$(cygpath -w "$dir/home")" \
      LOCALAPPDATA="$(cygpath -w "$dir/local")" APPDATA="$(cygpath -w "$dir/roaming")" \
      NPM_CONFIG_PREFIX="$w/npm" npm_config_cache="$w/npm-cache" \
      CHAOS_ENGINE_PREREQUISITES=skip CHAOS_ENGINE_MODIFY_PATH=0 \
      powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass \
        -File "$(cygpath -w "$dir/install.ps1")" "${flags[@]}" || {
        code=$?
        # The checkout is cleaned after a failure, so show the installer's own log now.
        for f in .chaos-engine-state/logs/*.log; do [ -f "$f" ] && { echo "--- $f"; tail -n 60 "$f"; }; done
        exit "$code"
      } ;;
  unhook)
    before=$(cat "$RUNNER_TEMP/ce-hooks-before" 2>/dev/null || true)
    if [ -n "$before" ]; then git config --local core.hooksPath "$before"
    else git config --local --unset-all core.hooksPath || true; fi ;;
  delete) remove || true ;;
  *) echo "Usage: $0 prepare|install [VER]|unhook|delete"; exit 2 ;;
esac
