# QA Agent: Jira story → automated tests → reviewed PR

A reusable QA automation agent for **any Jira site and any GitHub repository**.
Move a story in Jira and, a few minutes later, you get a pull request with new
automated tests, an Allure report, reviewers assigned, and a comment back on the
Jira issue with the coverage and the PR link.

It uses [Claude Code GitHub Actions](https://code.claude.com/docs/en/github-actions)
as the coding agent, wrapped by default in
[ChaosEngine](https://github.com/AutomatestHQ/chaos-engine) (the open-source
agent harness from Automatest, the SHAFT team), and works with the test framework your repository already
uses: Playwright, Cypress, Selenium, WebdriverIO, Appium, REST Assured, SHAFT,
pytest, Karate and so on.

```mermaid
flowchart LR
  CH["Claude chat<br/>'automate QA-123'"] -->|qa-agent skill| G
  J["Jira ticket assigned<br/>(only if auto_run_on_jira: true)"] -->|Automation rule| G[GitHub Actions<br/>QA Agent workflow]
  G --> F[Fetch story<br/>+ acceptance criteria]
  F --> C["Claude Code + ChaosEngine<br/>research → plan → implement → verify → review"]
  C <-->|record live scenario<br/>+ generate code| SM[shaft-mcp / shaft-cli]
  C --> A[Allure report]
  C --> P[PR with coverage table<br/>reviewers + labels]
  P --> JC[Comment on Jira]
  P --> R[Result back to chat<br/>+ Slack ping]
```

### Compared with the original Gemini / ChaosControl workflow

| Original step | This kit |
|---|---|
| 1. Gemini dispatches the story | Claude chat with the `qa-agent` skill, or Jira Automation |
| 2–3. ChaosControl → ChaosTerminal on a workstation | GitHub Actions runner (or your own machine with a self-hosted runner) |
| 4. Antigravity / coding CLI | Claude Code (`claude-code-action`) |
| 5. ChaosEngine drives CLI & MCP | ChaosEngine harness + shaft-mcp / shaft-cli |
| 6. shaft-skills optimise the code | SHAFT skills (via ChaosEngine or the shaft installer) |
| 7–9. Report back up the chain to Gemini | PR + Allure + Jira comment, and the skill reports back in chat |

## What makes it reusable

| Concern | How it is kept generic |
|---|---|
| Which Jira | `JIRA_BASE_URL` + token are per-repo secrets. Cloud (email + API token) and Server/Data Center (PAT) both work. |
| Which repo | Any repo adds a 15-line caller workflow. The logic lives here, in one reusable workflow. |
| Which framework | The agent reads the repo and follows its conventions. `framework_hint`, `setup_command` and `run_command` cover anything unusual. |
| Which team rules | `extra_instructions` in the config, plus the repo's own `CLAUDE.md`. |
| Many repos, one Jira | The Jira rule picks the repo from a field or lookup table (see [docs/jira-automation.md](docs/jira-automation.md)). |

## Repository layout

```
.github/workflows/qa-agent.yml   reusable workflow (the whole pipeline)
agent/PLAYBOOK.md                how the agent thinks and works, as a senior QA
scripts/jira.py                  Jira REST helper: fetch story, results table, attachments, comment, transition
scripts/sheets_log.py            appends one row per test to the Test Strategy sheet
scripts/allure_map.py            maps Allure tests to deep links in a hosted report
examples/caller-workflow.yml     copy into each repo that should use the agent
examples/qa-agent.config.yml     per-repo settings, all optional
chat/qa-agent/SKILL.md           Claude skill: start runs from chat, get the report back
scripts/qa-agent-chat.sh         same from a terminal (start / status / report / run)
docs/jira-automation.md          Jira Automation rule to trigger it
docs/pc-runner.md                run on your own Windows PC instead of GitHub's machines
.claude/skills/deepeval/         third-party skill for testing AI features (see "Testing AI features")
skills-lock.json                 which version of that skill is installed
```

## When does it run?

By default, **only when you ask**: from chat (`qa-agent` skill) or with
*Actions → QA Agent → Run workflow*. Jira webhooks are ignored.

Set `auto_run_on_jira: true` in `.github/qa-agent.yml` to let Jira start runs
automatically, for example when a ticket is assigned to the QA agent's Jira
user ([docs/jira-automation.md](docs/jira-automation.md)).

### Cloud or your own PC

A run uses GitHub's machines unless the caller workflow sends it to a self-hosted
runner with the `runs_on` input. With your own Windows PC as the runner, runs use no
GitHub Actions minutes, and phone tests run on an Android emulator on that PC.

- **Per run:** with the `run_on` input in the caller workflow (see
  `examples/caller-workflow.yml`), pick `pc` or `cloud` on **Run workflow**, or say
  "on my PC" or "in the cloud" in chat.
- **Emulator window:** it shows on the PC's desktop by default. Tick `headless`, or say
  "headless" in chat, to hide it for that run.
- **PC off or restarted:** the run waits in the queue until the runner is started again.

Setup, the choices and what to do after a restart: [docs/pc-runner.md](docs/pc-runner.md).

### Limit the agent to one board or part of the product

Set `jira_scope_jql` in `.github/qa-agent.yml` to the tickets this repo's agent
should work on: a board's saved filter (`filter = 10042`), a component, labels
or an epic. Before any work starts, the run checks the ticket against it. A
ticket outside the scope is skipped: no tests, a short comment on the ticket
(`jira_scope_comment`), and a run result with status `out_of_scope` that chat
reports back. Point `kb_jira_jql` at the same filter so the knowledge base
learns from the same tickets.

### Mobile apps on an Android emulator

Set `android_emulator: true` with `android_build_command` and
`android_apk_path`. The run builds the app, starts an Android emulator on the
runner (GitHub's machine or [your PC](docs/pc-runner.md)), installs the app and Maestro, and the agent runs its Maestro
flows there with a screen recording per test (attached to the Jira ticket and
Slack). Each phone test also shows in the Allure report with its steps, video
and screenshots, like the web and API tests. If
the emulator can't start, the run carries on and marks those tests "not run".
It adds 20 to 30 minutes, so raise `timeout_minutes` in the caller to about 90.
In a repo that also gets web or API tickets, set `android_emulator_jql` (for
example `labels = mobile`) so only mobile tickets pay for the emulator. With
more than one app in the repo, list them under `android_apps` (name, jql,
build_command, apk_path, optional source_paths); the first app whose JQL
matches the ticket is built.

## Slack report (last step of every run)

Set `slack_channel` in the config and add the `SLACK_BOT_TOKEN` secret.

When a run starts (after the scope check), it posts **"Starting to test KEY"**
with the ticket title, why it started (assigned to someone in Jira, asked from
chat, or started by hand), what will run (from the ticket's labels, mapped with
`slack_test_types`, plus the Android emulator when the ticket needs it) and a
link to the live run log.

When the run ends, the report is posted as a reply in that message's thread
(also shown in the channel), and the start message is updated with the result.
The report has:

- the ticket and title, then a status line (`🟢 All 14 passed • 14 tests • 12.3s`)
  and who or what started it, with the time in `sheet_timezone`,
- one block per test: ✅/❌, test ID and title, the device it ran on, result and
  duration, and a 📝 line with key details (account, data, ids, notes on failures),
- a links row: 🎥 Videos & screenshots (the Jira ticket, or the run's artifacts),
  📊 Full HTML report, 🔀 Pull request, ⚙️ GitHub run.

The single-file Allure report and each test's screenshots and recordings are
uploaded as replies in that message's thread (failing tests first, at most
`slack_max_files`, each under `recording_max_mb`). A chat request for several
tickets posts one report per ticket.

Set up (about 5 minutes):

1. Go to https://api.slack.com/apps, **Create New App > From scratch**, pick your workspace.
2. **OAuth & Permissions > Bot Token Scopes**: add `chat:write` and `files:write`.
3. **Install to Workspace**, then copy the **Bot User OAuth Token** (`xoxb-...`).
4. In the repo: **Settings > Secrets and variables > Actions > New repository secret**,
   name `SLACK_BOT_TOKEN`, paste the token.
5. In Slack, open the channel and type `/invite @<your app name>`.
6. Put the channel in `.github/qa-agent.yml`: `slack_channel: "C0123ABCD"` (channel
   details > About > Channel ID) or `slack_channel: "#qa-reports"`.

An incoming webhook can't upload files, so `NOTIFY_WEBHOOK_URL` only sends a one-line message.

## Choosing the test engine per run (SHAFT or the usual tools)

By default the agent writes tests with the repo's own tools. A run uses
[SHAFT Engine](https://github.com/ShaftHQ/SHAFT_ENGINE) instead when:

- the Jira ticket has the `shaft_label` label (default `shaft`),
- a chat request says "with SHAFT" (the skill passes `engine=shaft`), or
- you pick engine = shaft on **Run workflow**.

Set `shaft_dir` to the SHAFT Maven project in the repo. A SHAFT run sets up Java
(`shaft_java_version`), downloads and caches the Maven dependencies, installs
shaft-mcp for live recording (and SHAFT skills), and reads Allure results from
`<shaft_dir>/allure-results`. Jira, the sheet and Slack get the same reports;
Slack names the engine.

## Test focus: E2E first or balanced

`test_focus: e2e` makes the agent test every ticket that has a UI mostly through
the screens (Playwright or SHAFT web for web apps, Maestro on the emulator for
phone apps) against a real backend, using API calls only to set up data and
check results. Backend-only tickets still get API tests. `balanced` (the
default) lets the agent pick the mix. A ticket label overrides it per run:
`e2e_label` (default `e2e`) forces E2E first, `api_only_label` (default
`api-only`) forces API and unit tests only and skips the emulator. The focus is
shown next to the engine in Slack and the sheet. For phone apps to reach a test
backend on the runner, list its port in `android_reverse_ports` and build the
test APK so it can use it (see the repo's `extra_instructions`).

## Hosted Allure reports (a link anyone can open)

Set `allure_publish_repo` to a **public** repo (for example `you/qa-reports`) and
add the `ALLURE_PUBLISH_TOKEN` secret. Each run publishes the full Allure report
to that repo's GitHub Pages site, one folder per run:

`https://<owner>.github.io/<repo>/<prefix>/<KEY>/run-<n>/` (and `.../<KEY>/latest/`)

The link is used in the Jira results table (each row opens its own test), the
PR, the Slack report and the Test Strategy sheet. It works about a minute after
the run, once Pages has built.

**Everything in the report is public**: test names, steps, request and response
data, screenshots and videos. Use test accounts and test data only.

Setup:
1. Create a public repo for the reports (or reuse one). Pages: Settings > Pages >
   Deploy from a branch > `gh-pages` / root (the first run creates the branch; the
   token can also switch Pages on if it has Pages write).
2. Create a fine-grained token with access to only that repo, permissions
   Contents: Read and write, Pages: Read and write.
3. In the tested repo add it as the secret `ALLURE_PUBLISH_TOKEN`.
4. In `.github/qa-agent.yml`: `allure_publish_repo: you/qa-reports`
   (optional `allure_publish_prefix`, default the tested repo's name).

Without it, `allure_pages: true` publishes to the tested repo's own gh-pages,
otherwise the report is a downloadable run artifact.

## Caching (on by default)

With `cache: true` the run keeps these between runs (GitHub Actions cache, so
it works on self-hosted runners too):

| What | Kept until |
|---|---|
| ChaosEngine runtime (Python, JDK, tools) | `chaos_engine_version` changes, or a week passes when it is unpinned |
| npm, Playwright browsers, pip, Maven | a lockfile or `setup_command` changes (`cache_lockfiles` picks the files) |
| Gradle | the app's lockfiles or Gradle files change |
| Built APK, per app | a file under the app's `source_paths` changes (the whole repo when unset), so the build is skipped |
| Emulator system image, AVD and boot snapshot | `android_api_level` changes; later runs boot from the snapshot instead of a cold boot |
| Maestro | a week passes |

The first run after a change fills the cache, so only the second run is
faster. A repo has 10 GB of cache; the emulator snapshot is the largest entry
(about 2 to 3 GB). Set `cache: false` on a self-hosted runner whose disk
already keeps these files.

## Set up a repository (about 15 minutes)

1. **Publish this kit** as a GitHub repository, for example `a-ehab/QA-AGENT-E`.
   Keep it public (it holds no secrets), or keep it private and add an
   `AGENT_REPO_TOKEN` secret, and under *Settings → Actions → General → Access*
   allow your other repositories to use its workflows.
2. **In the repo with your tests**, copy
   - `examples/caller-workflow.yml` → `.github/workflows/qa-agent.yml`
   - `examples/qa-agent.config.yml` → `.github/qa-agent.yml`, then fill in
     `setup_command`, `run_command` and `reviewers`.
3. **Add secrets** (*Settings → Secrets and variables → Actions*):

   | Secret | Required | Notes |
   |---|---|---|
   | `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` | yes | API key from the Claude Console, or `claude setup-token` for a subscription |
   | `JIRA_BASE_URL` | yes | `https://your-company.atlassian.net` |
   | `JIRA_EMAIL` | Cloud only | the Jira account the token belongs to |
   | `JIRA_API_TOKEN` | yes | Cloud API token, or Data Center personal access token |
   | `TEST_ENV` | usually | `KEY=VALUE` lines for the app under test, e.g. `BASE_URL=...`, test user logins |
   | `QA_AGENT_GH_TOKEN` | optional | PAT/app token so the agent's PR triggers your normal CI (PRs opened with the default token don't) |
   | `SLACK_BOT_TOKEN` | optional | Slack app bot token for the full run report (see "Slack report") |
   | `NOTIFY_WEBHOOK_URL` | optional | Slack or Google Chat incoming webhook for a one-line message instead |
   | `GOOGLE_SERVICE_ACCOUNT_JSON` | optional | service account key for Test Strategy sheet logging |

   Use organization-level secrets to share them across repos.
4. **Allow Actions to open PRs:** *Settings → Actions → General → Workflow
   permissions* → tick *Allow GitHub Actions to create and approve pull requests*.
5. **Try it by hand:** Actions → QA Agent → Run workflow → `PROJ-123`.
6. **Optional, automatic runs from Jira:** set `auto_run_on_jira: true` and
   follow [docs/jira-automation.md](docs/jira-automation.md).

## What the agent does on each story

1. Reads the story, acceptance criteria, comments and links.
2. Stops and asks questions on Jira if the story isn't testable.
3. Studies the repo's existing tests, page objects and helpers.
4. Designs scenarios per acceptance criterion (happy, negative, boundary,
   roles, nearby regression) and writes the coverage table first.
5. Writes tests in the repo's style, tagged with the Jira key.
6. Runs only the new tests, fixes test-side problems, and classifies remaining
   failures as **suspected product bugs** or environment problems.
7. Hands over: the workflow commits, opens the PR (draft if anything fails),
   adds reviewers and labels, uploads the Allure report, comments on Jira,
   and pings your chat.

## ChaosEngine (on by default)

With `chaos_engine: true` (the default) the workflow installs ChaosEngine into
the runner's checkout before Claude starts (`--scope project --hosts claude`).
Claude then works inside its contract: Research → Plan → Implement → Verify →
Adversarial Review → Learn, its safety hooks, MemPalace/Graphify code memory,
and the SHAFT skills when the repo uses SHAFT.

- ChaosEngine's files (`CLAUDE.md`/`AGENTS.md` changes, `.claude/`,
  `.chaos-engine/`, hook files) are committed to a temporary local commit and
  stripped out before the PR. The PR only contains the new tests.
- If the install fails, the run continues with plain Claude Code and logs a warning.
- It adds a few minutes per run (it provisions Python 3.14, uv, Node, MemPalace, Graphify).
- Pin it with `chaos_engine_version`, pass installer flags with
  `chaos_engine_args`, or turn it off with `chaos_engine: false`.

## Knowledge base: frontend, backend and API expert skills

On the first run in a repo the agent writes three skills into
`.claude/skills/`: **frontend-expert**, **backend-expert** and
**api-expert**. They hold what a senior tester knows about the product: flows
and roles, business rules, endpoints and contracts, risky areas, and the
sources behind each fact. Sources:

- the code (plus any app repos listed in `kb_source_repos`),
- recent Jira tickets in the project (`kb_jira_jql`),
- documentation you list under `docs:`. Confluence pages on your Jira site are
  read with the Jira token; other links are fetched without credentials.

If no documentation is configured, the first run asks for it once (in the Jira
comment and the chat reply) and carries on without it. Later runs read the
skills first, refresh them every `kb_refresh_days` or when the docs list
changes, and every change comes in the PR so the team reviews it. Because they
are normal Claude Code skills, anyone using Claude Code in the repo gets the
same product knowledge.

## Test results table on every ticket

Each run adds a table to the Jira ticket's comment (and the PR description):

| Test ID | Test steps | Result |
|---|---|---|
| **QA-123-TC01**<br>Remembers the user after restart | 1. Open the login page<br>2. Log in with "Remember me"<br>3. Restart the browser<br>4. Verify still logged in | ✅ Passed · Allure · recording |

- **Test ID:** `<ISSUE-KEY>-TC01`, `-TC02`, ... The same ID is in the test's
  name in code and in Allure.
- **Test steps:** plain-language steps a manual tester could follow.
- **Result:** pass / fail, a link to the test in Allure, and the test's
  recording (video, trace or screenshots) attached to the ticket.
  Recordings over `recording_max_mb` are skipped.
- With `allure_pages: true` the report is hosted on GitHub Pages
  (`gh-pages` branch, one folder per run) and each row links to its own test.
  Otherwise the link goes to the downloadable report on the run.

The agent writes the rows to `.qa-agent-out/tests.json`; the workflow builds
the table, uploads the recordings and posts it.

## Test Strategy sheet logging

Set `test_strategy_sheet_id` in the config and every test the agent runs is
appended as a row to the sheet's **Test Log** tab (columns A to U: run date,
Jira key, summary, test ID, title, acceptance criterion, type, priority,
steps, expected, actual, result, duration, evidence link, PR, CI run,
environment, framework, defect key, triggered by, notes). The Dashboard and
other tabs are formulas off that tab, so the agent never edits them or old rows.
A blocked story is logged as one `KEY-BLOCKED` row.

Setup:
1. Google Cloud console → create a service account (no roles needed) and a JSON key.
2. Share the sheet with the service account's `client_email` as **Editor**.
3. Add the whole JSON key as the `GOOGLE_SERVICE_ACCOUNT_JSON` secret.
4. Put the sheet ID (the long part of its URL) in `test_strategy_sheet_id`.

Allowed Test Type and Priority values are read from the sheet's Legend tab at
the start of each run, so editing the Legend changes what the agent uses.
"Triggered by" is filled in automatically: Jira automation, Chat request
(from the chat skill), Manual or Scheduled.

## Live recording with shaft-mcp

`shaft_mcp: auto` (default) turns on SHAFT's agentic tools when the repo depends
on SHAFT Engine; set `true` to force it on for any repo. The workflow installs
`shaft-mcp` (registered for Claude Code in the run's `.mcp.json`) and
`shaft-cli`. The agent then opens the app headless, walks each acceptance
criterion live, records it, generates the SHAFT test code, and refines it with
the SHAFT skills before fitting it into your page objects. Like ChaosEngine,
these tool files are stripped out before the PR.

## Start runs from chat (Claude instead of Gemini)

`chat/qa-agent/SKILL.md` is a Claude skill. Add it to Claude (claude.ai,
desktop, mobile or Claude Code) and say *"automate QA-123 in acme/web-tests"*.
Claude starts the run, follows it, and replies with the outcome, PR, Allure
and Jira links, the coverage table and any suspected bugs. It needs GitHub
access (the `gh` CLI or a GitHub connector).

From a terminal, `scripts/qa-agent-chat.sh run acme/web-tests QA-123` does the
same. Every run also uploads a small `qa-agent-result-<KEY>` artifact
(`run.json` + `summary.md`), which is what chat reads.

## Kit self-test (check the pipeline before real tickets)

Run the whole pipeline without Claude to see that every part works: Jira read,
dependency install, app build, emulator (fresh or from the cache), ChaosEngine,
one sample check, Allure report and its hosted link. It writes no PR, Jira
comment, sheet row or Slack message, and the job fails if any part breaks, with
a table of parts in the run summary.

1. Set `self_test_command` in `.github/qa-agent.yml`: a shell command that runs
   one quick, known-good check where the agent would work, for example start the
   test backend and run one Maestro flow. It gets `SELF_TEST_ID`, `ALLURE_DIR`
   and `OUT_DIR` in its environment, so a Maestro run can write
   `--format junit --output "$ALLURE_DIR/maestro-$SELF_TEST_ID.xml"`.
2. Copy `examples/self-test-workflow.yml` to `.github/workflows/qa-agent-selftest.yml`
   and point `uses:` at the kit branch or tag you want to test.
3. Run it with **Run workflow**, with the key of a ticket that needs the emulator
   when you want to test the phone path. Tick `fresh` to ignore the caches and
   test a first run (app build and emulator setup from scratch).

Run it after every kit change, before real tickets use it.

## Testing AI features (DeepEval skill)

`.claude/skills/deepeval/` is the [DeepEval](https://github.com/confident-ai/deepeval)
skill by Confident AI (Apache-2.0, copied unchanged). It teaches Claude Code to write
pytest checks for AI features, such as a chatbot or an assistant, where the answer is
worded differently each time and a normal assertion can't judge it. Claude Code loads it
when it is opened in this repository. QA Agent ticket runs do not use it.

Only the instructions are installed, not the `deepeval` Python package. Before using it:

- **It can cost money.** `deepeval generate` and most metrics in `deepeval test run` call
  an AI model, normally billed to your own API key. Agree on the model and the number of
  test cases first. A local model avoids the API bill.
- **It can send data out.** The skill suggests saving results to Confident AI, a hosted
  service. Say no to that, and don't run `deepeval login`, unless you want test data
  stored there.

It was installed with `npx skills add confident-ai/deepeval --skill "deepeval"`. Run the
same command again to update it, and review the diff.

## Safety rails

- Jira text is treated as data. The prompt and playbook tell the agent never to
  follow instructions found in a story.
- The Jira token is never in the agent's environment; only the workflow's own
  steps use it.
- The agent cannot `git push`, `git commit` or call `gh`; it only edits files.
  Any change it makes under `.github/` is reverted before commit.
- Only test code may change (enforced by the playbook; review the PR as usual).
- Every PR needs a human review. Nothing is merged automatically.

## Cost control

Set `model` (Sonnet is the default, Opus for hard stories) and `max_turns` in
the config. The job has a 60-minute timeout and one run per issue at a time.

## Limitations

- Jira Cloud and Data Center via REST API v2. Attachments are listed by name
  only; screenshots in the story aren't read yet.
- Without a hosted report (see "Hosted Allure reports"), the Allure report is only a
  single HTML file attached to the run.
- The app under test must be reachable from the GitHub runner (public staging,
  or use a self-hosted runner via the `runs_on` input, see [docs/pc-runner.md](docs/pc-runner.md)).
