#!/usr/bin/env bash
# Windows PC runner: builds an Android app from the current commit and keeps the APK on
# the PC's disk, one folder per version of the app's sources. Prints the APK path last.
#   pc_build_apk.sh KEY BUILD_COMMAND APK_GLOB [fresh]
# Builds in QA_BUILD_DIR, a very short folder: React Native's C++ build breaks Windows'
# 260 character path limit inside the runner's own work folder.
set -euo pipefail
key=$1; build=$2; glob=$3
[[ "$key" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "Bad APK key"; exit 1; }
cache="$(cygpath -m "${QA_PC_HOME:?QA_PC_HOME is not set in the runner .env}")/apk-cache/$key"
if [ -f "$cache/app.apk" ] && [ "${4:-}" != fresh ]; then
  echo "App sources unchanged; using the APK already built on this PC"
else
  dir="$(cygpath -u "${QA_BUILD_DIR:?QA_BUILD_DIR is not set in the runner .env}")/a"
  rm -rf "$dir"; mkdir -p "$dir"
  git archive HEAD | tar -x -C "$dir"
  echo "Building in $dir: $build"
  (cd "$dir" && bash -euo pipefail -c "$build")
  apk=$(cd "$dir" && ls -1 $glob 2>/dev/null | head -n 1 || true)
  [ -n "$apk" ] || { echo "::warning::No APK found at $glob"; exit 1; }
  mkdir -p "$cache"
  cp "$dir/$apk" "$cache/app.apk.part" && mv "$cache/app.apk.part" "$cache/app.apk"
  rm -rf "$dir"
fi
echo "$cache/app.apk"
