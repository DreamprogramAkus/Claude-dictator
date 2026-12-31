---
name: codex
description: Give Codex a specific implementation, debugging, test-writing or read-only analysis assignment and verify its result.
allowed-tools: mcp__plugin_dictator_team__delegate mcp__plugin_dictator_team__result mcp__plugin_dictator_team__cancel mcp__plugin_dictator_team__doctor
---

Use the team MCP tools. If deferred, search for mcp__plugin_dictator_team__delegate and result.

$ARGUMENTS

Call delegate with worker "codex". Describe the outcome, relevant project-relative paths, constraints and one useful verification step. Omit secrets and unrelated context. For investigation use mode "review". For requested changes, inspect the baseline and provide mode "edit" and a narrow scope array such as ["src/parser.py","tests/test_parser.py"]. Keep the workspace stable until the job ends. Never delegate an action that Claude is forbidden to take.

Call result once with ids [the returned id]. Omit wait for automatic completion. Do not poll. Check the actual diff, including unrelated edits and untracked files, and run a focused test. If Codex fails, inspect partial edits and finish locally when allowed. Say what Codex actually contributed. Never present a failed call as a review.
