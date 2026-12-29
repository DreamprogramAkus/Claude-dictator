# Claude Dictator

Claude Code leads the task, makes routine decisions, assigns work to your existing Codex and Google Antigravity CLIs, then checks the result. Use ordinary language. The plugin works with your project instructions and existing skills, including Workbench if present.

## Automatic distribution

| Ask Claude | What happens |
| --- | --- |
| “Fix the save corruption bug and add a regression test.” | Claude scopes the change. Codex implements it. After Codex responds successfully, the server sends Antigravity to review the resulting files. Claude checks both reports and tests the change. |
| “Find out why gameplay stutters when loading a level.” | Codex investigates code paths while Antigravity looks for user-visible edge cases and gaps in testing. Claude reconciles their findings. |
| “Work solo on this” or “Use only Codex” | Claude follows your provider choice. Small tasks and ordinary questions stay with Claude. |

On each normal prompt the plugin gives Claude a routing instruction. Claude decides whether the task is substantial and safe to share, then prepares a focused assignment. The hook never sends the raw prompt to a worker. Once Claude calls the team tool, the server schedules the handoff automatically. If review fails after an edit, Claude gets a partial result with the original writer's report and can verify locally. An edit is never automatically repeated.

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

You can also use ordinary `claude` after installation. The startup instructions and skills load with the plugin. The `dictator` launcher additionally selects Claude's auto permission mode and pre-approves only the four team tools for that session. Trust prompts, managed policies and provider restrictions can still apply. If auto mode is unavailable, try `~/.local/bin/dictator --permission-mode acceptEdits`.

For a one-session trial without installation, run the absolute path to `dictator` from your target project. The launcher keeps the current directory. Starting in this plugin's folder targets the plugin itself.

## Commands in Claude Code

| Command | What Claude does |
| --- | --- |
| `/dictator:run <goal>` | Choose the approach, assign useful subtasks, integrate and test. |
| `/dictator:codex <task>` | Ask Codex to investigate or implement a scoped change. |
| `/dictator:antigravity <task>` | Request a critique, second approach or scoped edit from Antigravity. |
| `/dictator:review <target>` | Launch both reviewers in parallel. Verify and reconcile their findings. |
| `/dictator:doctor` | Check CLI locations, versions and login state. |

Examples for a game project

- `/dictator:review Check the current Godot diff for save compatibility and frame-time regressions.`
- `/dictator:antigravity Review the pause menu's gamepad focus order. Identify what needs a real playtest.`
- `/dictator:codex Fix the inventory duplication bug in the item transfer code. Add a regression test.`

For an unattended run, use `~/.local/bin/dictator -p "Review the current diff with both workers"`. Claude denies actions that still need a prompt in print mode. In interactive use Claude can ask about meaningful unresolved decisions or new consequential actions.

## What runs

The plugin exposes four local MCP tools called `delegate`, `result`, `cancel` and `doctor`. Claude starts jobs in the project directory, can work independently while they run, and retrieves reports by ID. Each server allows two simultaneous reviews or one exclusive edit job. This lock covers workers in that session only. The default timeout is 15 minutes per worker, adjustable from 10 seconds to one hour. The latest 24 jobs stay in server memory. Closing the session stops active local worker processes. Partial edits remain on disk for inspection.

The default `worker` is `auto`. A review returns two job IDs. An edit requires a relative `scope` array and returns one ID covering both phases. Its final result has a `report` from Codex and a nested `review` from Antigravity when available. Specify `codex` or `antigravity` to skip the second worker, or `both` for two reviews with the same brief.

Codex uses ephemeral noninteractive sessions, its read-only or workspace-write sandbox, and no approval requests. Codex may require a Git repository or a trusted project. Antigravity uses plan mode for reviews, auto mode for edits and requests the terminal sandbox. CLI features depend on platform, account and local policy. Edit scopes are worker instructions, not filesystem isolation. Review the actual changes. Claude is instructed to preserve existing edits, avoid secrets and verify the work.

Use in projects you trust and can share with those providers. Worker tools can read project context and send content to their respective services. Calls use your existing accounts and may consume quota. Individual CLIs can keep their own logs. The plugin stores no credentials and writes no job history. You can ask Claude to work solo.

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
