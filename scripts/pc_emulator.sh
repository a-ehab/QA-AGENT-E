#!/usr/bin/env bash
# Windows PC runner (docs/pc-runner.md): boots the "qa" Android emulator that stays
# installed on the PC, installs the app and opens the reverse ports.
#   pc_emulator.sh APK "3100 5000"
# Needs ANDROID_HOME, ANDROID_AVD_HOME and ANDROID_SERIAL=emulator-<port> (set by the
# runner's .env). A fresh cold boot every run keeps runs independent of each other.
set -euo pipefail
apk=$1; ports=${2:-}
api=${API:-34}
adb="$ANDROID_HOME/platform-tools/adb.exe"
emu="$ANDROID_HOME/emulator/emulator.exe"
port=${ANDROID_SERIAL#emulator-}
avd="qa-api$api"
log="${RUNNER_TEMP:-/tmp}/emulator.log"
say() { echo "$(date +%T) $*"; }
prop() { timeout 10 "$adb" shell getprop "$1" 2>/dev/null | tr -d '\r' || true; }

if [ ! -f "$ANDROID_AVD_HOME/$avd.ini" ]; then
  say "creating the emulator $avd"
  mkdir -p "$ANDROID_AVD_HOME"
  echo no | "$COMSPEC" //c "$(cygpath -w "$ANDROID_HOME/cmdline-tools/latest/bin/avdmanager.bat")" create avd -n "$avd" \
    -k "system-images;android-$api;google_apis;x86_64" -d pixel_6 --force
  [ -f "$ANDROID_AVD_HOME/$avd.ini" ] || { echo "::warning::The emulator was not created"; exit 1; }
fi

"$adb" start-server >/dev/null 2>&1 || true

# boot GPU_MODE: "host" uses the graphics card (about twice as fast).
boot() {
  # Close an emulator left on our port by an earlier run.
  if "$adb" devices | grep -q "^$ANDROID_SERIAL"; then
    timeout 20 "$adb" emu kill >/dev/null 2>&1 || true
    for _ in $(seq 1 20); do "$adb" devices | grep -q "^$ANDROID_SERIAL" || break; sleep 1; done
  fi
  local window=(-no-window)
  if [ "${QA_EMULATOR_WINDOW:-0}" = 1 ]; then window=(); fi
  say "starting the emulator (graphics: $1)"
  nohup "$emu" -avd "$avd" -port "$port" "${window[@]}" -no-audio -no-boot-anim -no-snapshot \
    -gpu "$1" -memory 3072 -cores 4 -camera-back none -camera-front none > "$log" 2>&1 &
  local pid=$!
  for _ in $(seq 1 150); do
    [ "$(prop sys.boot_completed)" = 1 ] && { say "booted"; return 0; }
    kill -0 "$pid" 2>/dev/null || { echo "The emulator stopped during start-up"; tail -30 "$log"; return 1; }
    sleep 2
  done
  echo "The emulator did not boot in 5 minutes"; tail -30 "$log"
  return 1
}
boot "${QA_EMULATOR_GPU:-host}" || { say "second try, with software graphics"; boot swiftshader_indirect; } || { echo "::warning::The emulator did not start on the PC"; exit 1; }

for s in window_animation_scale transition_animation_scale animator_duration_scale; do
  "$adb" shell settings put global $s 0
done
"$adb" shell settings put global hide_error_dialogs 1
"$adb" shell svc power stayon true
# The package manager can lag behind boot_completed.
for _ in $(seq 1 30); do timeout 10 "$adb" shell pm path android >/dev/null 2>&1 && break; sleep 2; done
ok=false
for _ in 1 2 3; do
  if timeout 180 "$adb" install -r "$(cygpath -w "$apk")"; then ok=true; break; fi
  sleep 5
done
[ "$ok" = true ] || { echo "::warning::Could not install the app"; exit 1; }
for p in $ports; do "$adb" reverse "tcp:$p" "tcp:$p" >/dev/null; echo "Emulator localhost:$p -> PC localhost:$p"; done
"$adb" shell am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS >/dev/null 2>&1 || true
"$adb" shell input keyevent 82 || true
say "emulator ready"
