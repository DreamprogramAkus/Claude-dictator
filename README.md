# Claude Dictator

Claude Code leads the task, makes routine decisions, assigns work to your existing Codex and Google Antigravity CLIs, then checks the result. Use ordinary language. The plugin works with your project instructions and existing skills, including Workbench if present.

## Upgrading to 2.5.1

Run `./dictator --upgrade` from this checkout and start a new Claude session. The upgrade preserves a manually copied plugin in a backup under your personal plugin data folder and links this checkout. Keep the checkout in place. If the plugin is already linked, updating the checkout and reopening Claude is enough. Sessions that are already open keep their old team server until you restart them, so let running jobs finish first.

## Automatic distribution

| Ask Claude | What happens |
| --- | --- |
| “Fix the save corruption bug and add a regression test.” | Claude scopes the change and Codex implements it in the background. Claude keeps working, then checks the diff and tests it while an independent review runs. |
| “Make the button a little smaller.” | Claude does it directly. |
| “Find out why gameplay stutters when loading a level.” | Claude investigates first. For separate hypotheses Claude and Codex investigate concurrently. |
| “Work solo on this” or “Use only Codex” | Claude follows your provider choice. Quick questions and status updates stay with Claude. |

On each normal prompt the plugin gives Claude a routing instruction. Claude checks whether the task is safe to share, then prepares a focused assignment. The hook never sends the raw prompt to a worker. An edit is never automatically repeated.

### Claude model usage

Keep your selected main model for design, difficult debugging and integration. For large read-only tasks Claude can assign `dictator:lookup` to Haiku (six turns) or `dictator:triage` to Sonnet (ten turns). Both get only Read, Grep and Glob. Use targeted reads for small questions. Check active models with `/tasks`. Claude decides when to delegate. These helpers consume Claude quota and savings depend on the workload.

### Waiting, reviews and quota

`delegate` returns at once with job IDs and a `wait` command. Claude runs that command in the background, continues with other work or ends its turn, and Claude Code notifies it when the jobs end. It then calls `result` once for the reports. The command only reads local job receipts. It exits when the jobs end or their session closes. Claude Code may ask you to approve it the first time, depending on your permission mode. One-shot (`-p`) and SDK sessions stop their workers when the turn ends, so they get no `wait` command and use a blocking `result` call instead. New sessions omit the polling timeout from the tool schema. Clients using an older schema can still request a bounded wait of 0 to 30 seconds. Omitting IDs lists jobs immediately.

Codex reports as soon as its edit is done. Claude requests one independent review after all Codex changes of a request, with Codex and Antigravity in parallel.

On an individual quota error the server stores an Antigravity reset timestamp locally (15 minutes if unspecified, capped at one day). During that window automatic reviews use Codex alone. Explicit provider choices remain unchanged. A successful Antigravity job clears the pause early. Other errors and denials never trigger a retry.

### How the checks work

Version 2.4 optimizes elapsed time. Claude keeps the critical path and immediately starts separate Codex jobs for independent work. For example, Claude can implement a UI while Codex works on the API and another Codex process handles an independent importer. Agree on contracts first. Combine related edits and serialize dependencies. Parallel workers consume quota concurrently.

After a shell result over 8,000 characters, a one-time reminder per tracked turn suggests smaller excerpts. The original output stays intact. The usage tool returns ten recent jobs and full totals. The terminal dashboard retains twenty.

Before delegation Claude can make five edits totaling up to 60 lines per prompt. While Codex writes, Claude can make larger edits with file tools outside all reserved paths. Shell writes wait for collection. After successful implementation Claude can finish integration locally. After three investigation calls a reminder suggests parallel research only if no edits or delegation have started. If the writer fails, times out or is unavailable, Claude can inspect partial changes and recover locally within existing permissions. A cancelled job does not unlock large local writes. Running jobs stay tracked when you send new messages.

The check covers Edit, Write, MultiEdit, NotebookEdit and common Bash writes such as redirection, patches, in-place edits and file operations. Shell matching is heuristic. Custom scripts may evade detection and unusual quoting may trigger it. It is not a sandbox. A stop hook checks for uncollected jobs and for Codex edits or large local changes without a review. It lets the turn end while a background wait runs. It can request one more turn. It never retries indefinitely or grants tool permissions.

Claude still chooses safe assignments. The hooks do not guarantee a model call or a successful review. Plan mode, solo and private requests, nested agents and unrelated slash commands skip the automatic checks. Use `DICTATOR_SOLO=1` to disable routing hooks for a session. Launch Claude from a project folder. From your home folder only diagnostics and history are available.

## Worker dashboard

Use `/dictator:usage` in Claude Code, or `./dictator --usage` from this checkout for a seven-day terminal dashboard without a model call. The usage tool can filter to a project and cover 1–90 days. It shows running, completed, failed, unavailable, cancelled and timed-out CLI runs. Totals separate implementation (edit) from review for each worker. An interrupted session can leave stale running entries.

Token counts come from Codex JSON events and Antigravity usage fields where available. Missing counts are unknown. They do not measure subscription quota, credits or cost. History starts on upgrade. Under the Claude config directory, `plugins/data/dictator-skills-dir/usage.sqlite` stores project paths, worker IDs, modes, times, status, diagnostic categories and reported counts. Job records older than 90 days are pruned on writes. Short-lived session counters track review progress. The database excludes prompts, source, responses and credentials.

## Start on your Mac

Keep this folder somewhere permanent. Double-click **Install.command** in Finder or run `./Install.command` in this directory. It links the plugin into your Claude skills folder and the launcher into `~/.local/bin`. It checks your existing logins and opens the providers' own sign-in flows only where needed. It leaves existing Claude settings and shell startup files alone. Start a fresh session after installation.

From the project you want Claude to work on, run

```sh
~/.local/bin/dictator
```

Then try

```text
Fix the failing save/load tests and verify the fix.
```

You can also use ordinary `claude` after installation. The startup instructions and skills load with the plugin. The `dictator` launcher additionally selects Claude's auto permission mode and pre-approves only the five team tools for that session. Trust prompts, managed policies and provider restrictions can still apply. If auto mode is unavailable, try `~/.local/bin/dictator --permission-mode acceptEdits`.

For a one-session trial without installation, run the absolute path to `dictator` from your target project. The launcher keeps the current directory. Starting in this plugin's folder targets the plugin itself.

## Commands in Claude Code

| Command | What Claude does |
| --- | --- |
| `/dictator:run <goal>` | Choose the approach, assign useful subtasks, integrate and test. |
| `/dictator:codex <task>` | Ask Codex to investigate or implement a scoped change. |
| `/dictator:antigravity <task>` | Request a critique, second approach or scoped edit from Antigravity. |
| `/dictator:review <target>` | Launch both reviewers in parallel. Verify and reconcile their findings. |
| `/dictator:usage` | Show the worker activity dashboard. |
| `/dictator:doctor` | Check CLI locations, versions and login state. |

Examples for a game project

- `/dictator:review Check the current Godot diff for save compatibility and frame-time regressions.`
- `/dictator:antigravity Review the pause menu's gamepad focus order. Identify what needs a real playtest.`
- `/dictator:codex Fix the inventory duplication bug in the item transfer code. Add a regression test.`

For an unattended run, use `~/.local/bin/dictator -p "Review the current diff with both workers"`. Claude denies actions that still need a prompt in print mode. In interactive use Claude can ask about meaningful unresolved decisions or new consequential actions.

## What runs

The plugin exposes five local MCP tools called `delegate`, `result`, `cancel`, `usage` and `doctor`. Claude starts jobs in the project directory, can work independently while they run, and retrieves reports by ID. Each server allows two simultaneous reviews, two Codex edits on disjoint scopes, or one exclusive Antigravity edit. Submit separate delegate calls before waiting. Reviews require a stable tree. Overlapping paths, directory prefixes, case aliases and resolved symlinks are checked. Shared side effects of commands cannot be detected automatically. This lock covers workers in that session only. The default timeout is 15 minutes per worker, adjustable from 10 seconds to one hour. The latest 24 jobs stay in server memory. Closing the session stops active local worker processes. Partial edits remain on disk for inspection.

The default `worker` is `auto`. An automatic review normally returns two job IDs. An edit requires a relative `scope` array and returns one Codex job. Specify `codex` or `antigravity` to pick the worker, or `both` for two reviews with the same brief.

Codex uses ephemeral noninteractive sessions, its read-only or workspace-write sandbox, and no approval requests. Codex may require a Git repository or a trusted project. Antigravity uses plan mode for reviews, auto mode for edits and requests the terminal sandbox. CLI features depend on platform, account and local policy. Edit scopes are worker instructions, not filesystem isolation. Review the actual changes. Claude is instructed to preserve existing edits, avoid secrets and verify the work.

Use in projects you trust and can share with those providers. Worker tools can read project context and send content to their respective services. Calls use your existing accounts and may consume quota. Individual CLIs can keep their own logs. The plugin stores only the local metadata described above. You can ask Claude to work solo.

## Setup and troubleshooting

Requires Python 3.9+ on macOS, Claude Code with plugin support, and the CLI for each worker you want to use. No pip or npm packages are required by the plugin. The launcher searches PATH, Homebrew, local app bundles, NVM and `~/.gemini/bin/agy`. Override discovery with an absolute executable path in `DICTATOR_CLAUDE`, `DICTATOR_CODEX` or `DICTATOR_AGY`.

| Terminal command from this folder | Effect |
| --- | --- |
| `./dictator --doctor` | Check local versions and login status without a model call. |
| `./dictator --login` | Run sign-in for missing logins. |
| `./dictator --smoke` | Send one live test per worker in a blank temporary Git repo. Uses quota. |
| `./dictator --install` | Link the plugin and launcher without starting login. |
| `./dictator --uninstall` | Remove only the links pointing to this copy. Run before moving it. |

If a worker fails, check the login from your normal Terminal and confirm you started in the right project. Use `/mcp` to check the team connection. When installing from a local marketplace instead, add this folder in Claude Code and install `dictator@claude-dictator`. Use one installation method at a time.

## Offline verification

```sh
claude plugin validate plugin --strict
claude plugin validate . --strict
python3 -B -m unittest discover -s tests -v
python3 -B tests/claude_check.py
```

The unit tests use local CLI doubles. The last command starts the real Claude Code client with an isolated configuration and verifies the session hook, skills, auto mode, project path and connected tools without submitting a prompt.
