# Dictator for Claude Code

Ask Claude normally. Project edits of any size default to a Codex edit followed by independent Antigravity review. Investigations use two complementary reviewers in parallel. Claude verifies the result. Say “work solo” to stay with Claude. Use `/dictator:codex` or `/dictator:antigravity` to pick a worker, `/dictator:review` for parallel reviews, and `/dictator:doctor` to check setup.

This local plugin requires Python 3.9+ and the signed-in Codex and Antigravity CLIs for their respective tasks. Load it through Claude Code's plugin manager or start Claude with `--plugin-dir` pointing here. The parent project's `dictator` launcher also enables auto mode.

Worker assignments use the current project and your provider quotas. Only use them with content you can share. Workers receive instructions about which files to edit. Check the resulting diff, including after cancellations. Use the parent project's README for examples, installation and verification.

Version 2.2 collects reports in one pending result call without polling. It keeps Codex as the writer across follow-up fixes and prompts Claude to delegate unresolved investigation after three reads. Common Bash writes are detected heuristically. Writer failure, timeout or unavailability allows authorized local recovery. An empty or quota-limited Antigravity review after an automatic edit gets one read-only Codex fallback. Use `/dictator:usage` to inspect worker outcomes and available CLI token counts. This is local activity, not the provider's quota meter. Job metadata, including project paths, is pruned after 90 days on writes. Prompts and responses are excluded.
