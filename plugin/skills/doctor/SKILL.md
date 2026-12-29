---
name: doctor
description: Diagnose Dictator worker discovery, CLI versions, login status or stuck jobs without starting a paid model run.
allowed-tools: mcp__plugin_dictator_team__doctor mcp__plugin_dictator_team__result
---

Call the team MCP doctor tool. If deferred, search for mcp__plugin_dictator_team__doctor. Call result without ids for active and recent jobs when relevant.

$ARGUMENTS

Report only actionable gaps. For an unconfirmed login, suggest rerunning the indicated login command in the user's own terminal using the returned absolute executable path. Never read credentials. Version detection does not prove a working model call. If the team server is absent, check /mcp and whether the dictator plugin loaded in this session.
