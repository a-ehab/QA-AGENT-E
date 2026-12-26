# Run tests on your own Windows PC

Each run can use GitHub's machines (cloud) or your own PC. A PC run uses no GitHub
Actions minutes, and phone tests run on an Android emulator on that PC.

| | PC | Cloud |
|---|---|---|
| Cost | No GitHub minutes | Uses the account's Actions minutes |
| Needs | PC on, signed in, runner window open | Nothing |
| If the PC is off | The run waits in the queue and starts when the PC is back (GitHub drops it after 24 hours) | Not affected |
| ChaosEngine | Off, unless the ticket has the label `chaos-engine` | As set in the config |
| shaft-mcp | Not installed on the PC | As set in the config |
| Runs at the same time | One; the next one waits | Several |

## Choose where a run goes

- **Actions → QA Agent → Run workflow**: `run_on` = `pc` or `cloud`.
- **Chat**: say "on my PC" or "in the cloud". From a terminal: `QA_AGENT_RUN_ON=cloud scripts/qa-agent-chat.sh start OWNER/REPO KEY`.
- **Jira automation**: add `"run_on": "cloud"` (or `"pc"`) to `client_payload`. The caller workflow sets the default.

## Show or hide the emulator

The emulator window shows on the PC's desktop during a run, in front of the other windows when
the tests start. To run in the background without a window, turn on `headless` for that run:

- **Actions → Run workflow**: tick `headless`.
- **Chat**: say "headless". From a terminal: `QA_AGENT_HEADLESS=true scripts/qa-agent-chat.sh start OWNER/REPO KEY`.
- **Jira automation**: add `"headless": true` to `client_payload`.

Don't click in the window or close it while a test runs: that changes the test. Every run
starts a new emulator, so the choice of the last run doesn't matter. Cloud runs have no window.

## Try ChaosEngine on the PC

Put the label `chaos-engine` on a ticket (`chaos_engine_pc_label` in the config; empty turns
this off). For that run only, ChaosEngine and its own Python, Node, Java and code memory
tools are downloaded into one folder, `ce-trial` in `QA_BUILD_DIR`, and deleted at the end
of the run. If the install fails, the run goes on without it. **QA Agent self-test** with such
a ticket tries the install without using Claude.

## Is the PC ready?

```bash
gh api repos/OWNER/REPO/actions/runners --jq '.runners[] | {name, status, busy}'
```

`online` and not `busy` means a run starts right away.

## After a restart

The runner does not start by itself when the PC restarts, unless you set that up. After a
restart, or when the check above says `offline`:

1. Sign in to Windows.
2. Start the runner from the desktop: `run.cmd` in the runner's folder, or your own script
   that sets the PATH first (see Setup).
3. Leave its window open. Closing it stops the runner, and a test that is running stops too.
4. Run the check again. It should say `online`.

Start only one copy of the runner. Runs that were waiting in the queue start on their own,
so look at the Actions tab before you start another one.

## Safety

- Register the runner on a **private** repository only. On a public one, a pull request
  from a stranger could run code on your PC.
- The agent runs commands on the PC as the signed-in Windows user, following Jira
  tickets. Only let people you trust edit those tickets.

## Setup

Everything lives in one folder (`tools` below):

1. Android SDK: `platform-tools`, `emulator`, `system-images;android-34;google_apis;x86_64`,
   and the platforms, build-tools, NDK and CMake the app needs. Java 17, Maestro, Node, Git
   for Windows, GitHub CLI, Python 3. Windows Hypervisor Platform must be on.
2. A `bin` folder that comes first on the PATH, with `yq.exe` and three small Bash wrappers:
   `jq` (`jq.exe -b`, for Unix line ends), `python3` (`python.exe`), and `maestro`
   (adds `--device "$ANDROID_SERIAL"`, so a plugged-in phone is never used by mistake).
   In the SDK's `cmake/*/bin` folders, replace `ninja.exe` with version 1.12 or newer: the
   bundled one stops at Windows' 260 character path limit.
3. The GitHub Actions runner, registered on the repository with its own label (`qa-pc`).
   Start it from the signed-in desktop, not as a service, so the emulator can use the
   graphics card. Git's `bin` folder must come before `System32` on its PATH, because
   Windows has another `bash` there.
4. The runner's `.env`: `JAVA_HOME`, `ANDROID_HOME`, `ANDROID_AVD_HOME`,
   `ANDROID_SERIAL=emulator-5580`, `GRADLE_USER_HOME`, `QA_PC_HOME` (keeps built APKs),
   `QA_BUN` and `QA_CLAUDE` (paths of `bun.exe` and `claude.exe` for the Claude action, which can not install them on Windows), `QA_BUILD_DIR` (a very short folder for app builds, for example `D:\b`),
   `PYTHONUTF8=1`, `MSYS2_ARG_CONV_EXCL=/sdcard;/data/local`, and Git's `core.autocrlf=false`
   and `core.longpaths=true` through `GIT_CONFIG_COUNT`.
5. In the caller workflow, pass `runs_on` (see `examples/caller-workflow.yml`).

Optional: `QA_EMULATOR_GPU=swiftshader_indirect` in `.env` turns off the graphics card.
