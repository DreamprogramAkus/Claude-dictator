---
name: review
description: Get independent parallel reviews from Codex and Antigravity, reconcile conflicting findings and report actionable issues.
allowed-tools: mcp__plugin_dictator_team__delegate mcp__plugin_dictator_team__result mcp__plugin_dictator_team__cancel mcp__plugin_dictator_team__doctor
---

Use the team MCP tools. If deferred, search for mcp__plugin_dictator_team__delegate and result.

$ARGUMENTS

Define a stable review target from the request, or use the current working diff including relevant untracked files. Call delegate once with worker "both", mode "review", and a single neutral assignment. Request prioritized defects, exact locations, concrete failure conditions and minimal reproductions. Avoid leading either reviewer with the other's conclusions. Do not send credentials or personal data.

Start the returned wait command with Bash and run_in_background, continue with useful work or end your turn, and call result once with the ids when notified. Without a wait command, call result once and omit wait. Do not poll. Check each plausible issue against the source, tests or local behavior. Drop unsupported claims and duplicates. Lead with confirmed findings by severity. Distinguish agreement, missing coverage and unresolved uncertainty. Report which workers actually answered. A review alone authorizes no fixes.
