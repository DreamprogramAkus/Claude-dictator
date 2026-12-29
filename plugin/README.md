# Dictator for Claude Code

Ask Claude normally. Substantial coding requests default to a Codex edit followed by independent Antigravity review. Investigations use two complementary reviewers in parallel. Claude verifies the result. Say “work solo” to stay with Claude. Use `/dictator:codex` or `/dictator:antigravity` to pick a worker, `/dictator:review` for parallel reviews, and `/dictator:doctor` to check setup.

This local plugin requires Python 3.9+ and the signed-in Codex and Antigravity CLIs for their respective tasks. Load it through Claude Code's plugin manager or start Claude with `--plugin-dir` pointing here. The parent project's `dictator` launcher also enables auto mode.

Worker assignments use the current project and your provider quotas. Only use them with content you can share. Workers receive instructions about which files to edit. Check the resulting diff, including after cancellations. Use the parent project's README for examples, installation and verification.
