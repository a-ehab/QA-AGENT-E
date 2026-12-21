# Trigger the QA agent from Jira

> **Off by default.** Runs normally start only when you ask in chat or press
> *Run workflow*. To let Jira start runs, set `auto_run_on_jira: true` in the
> repo's `.github/qa-agent.yml`. While it is `false`, the workflow ignores
> every Jira webhook (the run shows "Jira trigger ignored" and does nothing).

Jira Automation sends a web request to GitHub, which starts the QA agent workflow
in the right repository. This works on Jira Cloud and on Jira Data Center with
Automation for Jira.

## 1. Create a GitHub token for Jira

Create a **fine-grained personal access token** (GitHub → Settings → Developer
settings → Fine-grained tokens):

- Repository access: only the repositories the agent should work in
- Permissions: **Contents: Read and write** (needed to send `repository_dispatch`)
- Expiry: as your security policy allows. Put a reminder to rotate it.

A GitHub App installation token also works if your company prefers apps.

## 2. Create the Automation rule

Project settings → Automation → Create rule.

**Trigger** (recommended): *Issue assigned*.

**Condition:** *Assignee* is the QA agent's Jira user (create a user such as
"QA Agent", or use your own account). Add *issue type is Story / Task / Bug*
if you like. Assigning a ticket to that user then starts a run.

Other triggers also work: *Issue transitioned* to `Ready for Automation`, a
label such as `automate`, or *Manual trigger* from the issue's Automation menu.

**Action: Send web request**

| Setting | Value |
|---|---|
| URL | `https://api.github.com/repos/OWNER/REPO/dispatches` |
| Method | `POST` |
| Headers | `Accept: application/vnd.github+json` |
| | `Authorization: Bearer <your token>` (tick **Hidden**) |
| | `X-GitHub-Api-Version: 2022-11-28` |
| Web request body | Custom data |

Custom data:

```json
{
  "event_type": "qa-agent",
  "client_payload": { "issue_key": "{{issue.key}}" }
}
```

GitHub answers `204 No Content` when the run has started.

## 3. One Jira project, many repositories

Pick the repository per issue so a single rule serves every team:

- **Custom field:** add a select field such as *Test repository* with values
  like `acme/web-tests`, and use
  `https://api.github.com/repos/{{issue.customfield_12345.value}}/dispatches` as the URL.
- **Lookup table** (Jira Cloud): add a *Create lookup table* action that maps
  component names to repositories, then use
  `https://api.github.com/repos/{{repoFor.get(issue.components.first.name)}}/dispatches`.

## 4. Many Jira sites

Nothing in the agent is tied to one Jira site. Each GitHub repository stores
its own `JIRA_BASE_URL`, `JIRA_EMAIL` and `JIRA_API_TOKEN` secrets, so repo A can
talk to `company-a.atlassian.net` and repo B to a self-hosted Jira.

## Manual run without Jira Automation

In GitHub: Actions → **QA Agent** → Run workflow → enter the issue key.
