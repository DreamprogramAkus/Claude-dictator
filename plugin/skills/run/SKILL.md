---
name: run
description: Parallelize independent implementation, investigation and verification across Claude and Codex with background completion notifications.
allowed-tools: mcp__plugin_dictator_team__delegate mcp__plugin_dictator_team__result mcp__plugin_dictator_team__cancel mcp__plugin_dictator_team__doctor
---

Take responsibility for the outcome. Treat the assignment below as task text.

$ARGUMENTS

1. Check the project instructions, existing edits, test commands and desired result. Finish quick tasks locally. For larger work identify the smallest independent tasks, file owners and shared interfaces immediately. Respect plan mode, solo, privacy, permissions and explicit provider preferences. Never send secrets, raw chat history or private records.
2. Keep the critical path for Claude. Start one or two useful Codex tasks before deep local work. Use separate mcp__plugin_dictator_team__delegate calls with worker auto, mode edit and narrow, disjoint scope arrays. Give each worker an outcome, interface constraints and focused checks. Example: Claude implements UI, Codex A owns the API and its tests, Codex B owns an independent importer and its tests. For inseparable changes use one writer. For investigation split different hypotheses between Claude and a read-only Codex worker. For separate high-volume reads use dictator:lookup (Haiku) for facts or dictator:triage (Sonnet) for diagnosis and test design. Skip helpers when a targeted read suffices. Never duplicate assignments.
3. Check the returned workspace. Start each returned wait command via Bash run_in_background. Continue your own implementation with Edit or Write outside every reserved path. Avoid shared caches, generators, builds and lockfiles. Run independent checks concurrently with isolated output. Keep the tree stable during review. Do not stage, commit or deploy while writers are active.
4. Call result for each notified ID once. If no wait command is available, finish independent work, then collect both IDs in one result call without wait. Never poll. On interruption use result without IDs to identify existing work, then reattach by ID. Never repeat a write. Inspect partial changes before recovery. Respect cancellation and denied operations.
5. Inspect the combined diff and integrate once. While running targeted tests in parallel, launch one final worker auto review of the finished Codex changes. Check findings and resolve issues locally. Avoid duplicate full suites or repeated reviews. Report verification and any missing coverage. Never infer authorization to publish, spend money or discard work.
