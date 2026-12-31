import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin/scripts"))
from routing import monitor, mutates, PREFIX
from team import route
from usage import dashboard, record
from workers import Job, Team


class Gate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.project = self.folder / "demo"
        self.project.mkdir()
        env = patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.folder / "config"),
                                      "CLAUDE_PROJECT_DIR": str(self.project), "CLAUDE_CODE_ENTRYPOINT": "cli"})
        env.start()
        self.addCleanup(env.stop)
        self.prompt("Fix multiplayer state and test all failure paths")

    def run_hook(self, kind, **kw):
        return monitor({"session_id": "session", "hook_event_name": kind, "cwd": str(self.project), **kw})

    def prompt(self, text, **kw):
        return self.run_hook("UserPromptSubmit", prompt=text, **kw)

    def tool(self, name, **kw):
        return self.run_hook("PostToolUse", tool_name=name, **kw)

    def edit(self, lines=1, path="a.py", **kw):
        """Try a local edit. Returns whether the hook allowed it."""
        call = dict(kw, tool_name="Edit", tool_input={
            "file_path": str(self.project / path), "old_string": "x", "new_string": "y\n" * lines})
        denied = self.run_hook("PreToolUse", **call)
        if denied:
            self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
            return False
        self.run_hook("PostToolUse", **call)
        return True

    def shell(self, command, **kw):
        call = dict(tool_name="Bash", tool_input={"command": command, **kw})
        if self.run_hook("PreToolUse", **call):
            return False
        self.run_hook("PostToolUse", **call)
        return True

    def send(self, name, id="012345abcdef", **fields):
        self.tool(PREFIX + name, tool_response=[{"type": "text", "text": json.dumps(
            {"workspace": str(self.project), "jobs": [dict(id=id, **fields)]})}])

    def job(self, mode="edit", id="012345abcdef", scope=("src",)):
        """Start a job that this process, standing in for the server, keeps alive."""
        job = Job("codex", mode, list(scope), 60)
        job.id = id
        record(job, self.project)
        self.send("delegate", id, worker="codex", mode=mode, scope=list(scope), status="running")
        return job

    def finish(self, job, status="completed", collect=True):
        job.status = status
        record(job, self.project)
        if collect:
            self.send("result", job.id, worker="codex", mode=job.mode, status=status, report="done")

    def stop(self, **kw):
        return self.run_hook("Stop", **kw)

    # Small changes stay with Claude

    def test_a_few_small_edits_are_local_and_need_no_review(self):
        for _ in range(5):
            self.assertTrue(self.edit(3))
        self.assertFalse(self.edit(3))
        self.assertIsNone(self.stop())

    def test_large_edits_go_to_codex(self):
        self.assertFalse(self.edit(61))
        self.assertTrue(self.edit(40))
        self.assertFalse(self.edit(40))

    def test_whole_file_and_multi_edits_are_measured(self):
        for name, data in (("Write", {"content": "x\n" * 61}),
                           ("MultiEdit", {"edits": [{"new_string": "x\n" * 31}] * 2}),
                           ("Edit", {"old_string": "x\n" * 61, "new_string": ""})):
            data["file_path"] = str(self.project / "a.py")
            self.assertTrue(self.run_hook("PreToolUse", tool_name=name, tool_input=data), name)

    def test_shell_writes_share_the_budget(self):
        for _ in range(5):
            self.assertTrue(self.shell("echo x >> notes"))
        self.assertFalse(self.shell("echo x >> notes"))
        self.assertTrue(self.shell("pytest"))
        self.assertFalse(self.edit())

    def test_each_prompt_gets_a_new_budget(self):
        for text in ("yes", "a little smaller", "\u518d\u5c0f\u4e00\u70b9"):
            self.prompt(text)
            self.assertFalse(self.edit(61))
            for _ in range(5):
                self.assertTrue(self.edit())

    def test_files_outside_the_project_are_not_project_changes(self):
        self.assertTrue(self.edit(500, self.folder / "elsewhere/notes.md"))
        self.assertIsNone(self.stop())

    def test_missing_project_variable_falls_back_to_working_folder(self):
        with patch.dict(os.environ, CLAUDE_PROJECT_DIR=str(self.folder / "removed")):
            self.assertFalse(self.edit(61))

    # Shell matching

    def test_shell_writes_and_read_only_commands(self):
        def writes(command):
            return mutates("Bash", {"tool_input": {"command": command}})
        for cmd in ("cat > x", "cat > 'my file'", "echo y >>x", "cd src && sed -i '' s/a/b/ x", "apply_patch <<EOF",
                    "python3 -c 'p.write_text(x)'", "ls | tee out", "git restore src", "cp a b",
                    "bash -c 'echo x > y'", "bash <<EOF\nrm x\nEOF", "cat > x <<'EOF'\ntext\nEOF",
                    "python3 - <<'E'\nopen('f', 'w').write('x')\nE"):
            self.assertTrue(writes(cmd), cmd)
        for cmd in ("git diff", "git status", "ls 2>/dev/null", "pytest 2>&1", "rg example src",
                    "git log --format='%an <%ae> | %s'", "awk '{if($3>m)m=$3} END{print m}' f",
                    "python3 - <<'E'\nif a > b: print(a)\nE", "rg 'cp a b' src", "pytest > /tmp/log",
                    'jq "select(.x > 3)" f'):
            self.assertFalse(writes(cmd), cmd)

    # While jobs run

    def test_claude_can_make_small_edits_outside_the_codex_scope(self):
        self.job(scope=["src"])
        self.assertTrue(self.edit(path="docs/readme.md"))
        self.assertFalse(self.edit(path="src/a.py"))
        self.assertTrue(self.edit(61, path="docs/readme.md"))
        self.assertFalse(self.shell("echo x > docs/readme.md"))

    def test_codex_scope_holds_when_the_shell_moved_to_a_subfolder(self):
        self.job(scope=["src"])
        for name in ("docs", "src"):
            (self.project / name).mkdir()
        with patch.dict(os.environ, CLAUDE_PROJECT_DIR=str(self.folder / "removed")):
            for name in ("docs", "src"):
                self.assertFalse(self.edit(path="src/a.py", cwd=str(self.project / name)), name)

    def test_parallel_scopes_release_independently(self):
        a = self.job(id="a"*12, scope=["src"])
        b = self.job(id="b"*12, scope=["tests"])
        self.prompt("continue")
        self.assertFalse(self.edit(path="Src/main.py"))
        self.assertFalse(self.edit(path="tests/test.py"))
        self.assertTrue(self.edit(150, path="ui/main.py"))
        self.finish(b)
        self.assertTrue(self.edit(80, path="tests/test.py"))
        self.assertFalse(self.edit(path="src/main.py"))
        self.finish(a)
        self.assertTrue(self.edit(100, path="src/main.py"))
        self.assertIn("mode review", self.stop()["reason"])

    def test_partial_failure_preserves_sibling(self):
        a = self.job(id="a"*12, scope=["src"])
        b = self.job(id="b"*12, scope=["tests"])
        self.finish(a, "failed")
        self.assertFalse(self.edit(path="tests/test.py"))
        self.finish(b)
        self.assertIn("mode review", self.stop()["reason"])

    def test_separate_waits_add_up(self):
        for id in ("a" * 12, "b" * 12):
            self.job("review", id)
            self.shell("python3 team.py wait " + id, run_in_background=True)
        self.assertIsNone(self.stop())

    def test_nothing_changes_under_a_running_review(self):
        self.job("review")
        self.assertFalse(self.edit())

    def test_turn_can_end_while_a_background_wait_runs(self):
        job = self.job()
        self.assertIn("run_in_background", self.stop()["reason"])
        self.prompt("ok")
        self.shell("python3 -I -B '/x y/team.py' wait " + job.id, run_in_background=True)
        self.assertIsNone(self.stop())
        self.finish(job, collect=False)
        self.assertIn("Call result", self.stop()["reason"])

    def test_review_is_requested_when_a_notification_resumes_the_turn(self):
        job = self.job()
        self.assertTrue(self.stop())
        self.shell("python3 team.py wait " + job.id, run_in_background=True)
        self.assertIsNone(self.stop(stop_hook_active=True))
        self.finish(job)
        self.assertIn("mode review", self.stop()["reason"])

    def test_task_notifications_are_not_user_prompts(self):
        # Captured from Claude Code 2.1.337. The path contains "private", which exempts real prompts.
        note = ("<task-notification>\n<output-file>/private/tmp/claude-501/tasks/b1.output</output-file>\n"
                "<status>completed</status>\n</task-notification>")
        for _ in range(5):
            self.assertTrue(self.edit())
        job = self.job()
        self.shell("python3 team.py wait " + job.id, run_in_background=True)
        self.assertIsNone(self.stop())
        self.assertIsNone(self.prompt(note))
        self.assertFalse(self.edit(path="src/a.py"))
        self.finish(job)
        self.assertTrue(self.edit())  # integration after collection is local
        self.assertIn("mode review", self.stop()["reason"])
        self.prompt("work solo")
        self.prompt(note)
        self.assertTrue(self.edit(500))
        self.assertIsNone(route({"prompt": note.replace("private", "x")}))

    def test_partial_result_from_a_server_before_2_3(self):
        self.send("delegate", worker="codex", mode="edit", scope=["src"], status="running")
        self.send("result", worker="codex", mode="edit", status="partial", report="done")
        self.assertTrue(self.edit(path="src/a.py"))
        self.assertIn("mode review", self.stop()["reason"])

    def test_bash_event_without_input(self):
        self.assertIsNone(self.tool("Bash"))

    def test_foreground_wait_does_not_count(self):
        job = self.job()
        self.shell("python3 team.py wait " + job.id)
        self.assertEqual(self.stop()["decision"], "block")

    def test_one_shot_sessions_must_collect_before_ending(self):
        job = self.job()
        self.shell("python3 team.py wait " + job.id, run_in_background=True)
        with patch.dict(os.environ, CLAUDE_CODE_ENTRYPOINT="sdk-cli"):
            reason = self.stop()["reason"]
        self.assertIn("Call result", reason)
        self.assertNotIn("run_in_background", reason)

    def test_running_job_survives_new_prompts(self):
        job = self.job()
        self.prompt("how is it going?")
        self.assertFalse(self.edit(path="src/a.py"))
        self.prompt("/dictator:usage")
        self.assertIsNone(self.stop())
        self.prompt("continue")
        self.assertFalse(self.edit(path="src/a.py"))
        self.finish(job)
        self.assertTrue(self.edit(path="src/a.py"))
        self.assertIn("review", self.stop()["reason"])

    def test_result_collected_during_a_solo_prompt_clears_the_job(self):
        job = self.job()
        self.prompt("work solo")
        self.assertTrue(self.edit(500, path="docs/a.md"))
        self.finish(job)
        self.prompt("continue")
        self.assertTrue(self.edit(path="src/a.py"))

    def test_job_of_a_closed_server_is_forgotten(self):
        self.job()
        with patch("usage.os.kill", side_effect=ProcessLookupError):
            self.prompt("continue")
        self.assertTrue(self.edit(path="src/a.py"))

    # Reviews

    def test_one_review_covers_all_codex_edits(self):
        for id in ("a" * 12, "b" * 12):
            self.finish(self.job(id=id))
        self.assertIn("mode review", self.stop()["reason"])
        self.finish(self.job("review", "c" * 12))
        self.assertTrue(self.edit())
        self.assertIsNone(self.stop())

    def test_codex_edit_after_a_review_needs_a_new_one(self):
        self.finish(self.job("review", "c" * 12))
        self.finish(self.job())
        self.assertEqual(self.stop()["decision"], "block")

    def test_failed_review_is_disclosed_not_retried(self):
        self.finish(self.job())
        self.finish(self.job("review", "c" * 12), "failed")
        self.assertIn("disclose", self.stop()["reason"])

    def test_reading_alone_never_needs_a_review(self):
        for _ in range(20):
            self.tool("Read")
        self.assertIsNone(self.stop())

    def test_stop_asks_only_once(self):
        self.finish(self.job())
        self.assertTrue(self.stop())
        self.assertIsNone(self.stop())
        self.finish(self.job())
        self.assertIsNone(self.stop(stop_hook_active=True))

    # Failures and exemptions

    def test_writer_failure_allows_recovery_with_a_review(self):
        self.finish(self.job("review", "c" * 12), "failed")
        self.assertFalse(self.edit(61))
        self.finish(self.job(), "failed")
        self.assertTrue(self.edit(61))
        self.assertEqual(self.stop()["decision"], "block")

    def test_unavailable_writer_allows_recovery(self):
        self.finish(self.job())
        self.assertTrue(self.edit(61))
        self.send("delegate", worker="codex", mode="edit", status="unavailable")
        self.assertTrue(self.edit(61))

    def test_cancel_does_not_authorize_a_large_edit(self):
        job = self.job()
        self.tool(PREFIX + "cancel", tool_input={"id": job.id})
        self.assertFalse(self.edit(61))

    def test_status_list_is_not_a_collected_report(self):
        job = self.job()
        self.send("result", job.id, worker="codex", mode="edit", status="completed")
        self.assertFalse(self.edit(path="src/a.py"))

    def test_exemptions(self):
        for text in ("work solo", "private task", "no delegation", "no codex", "only use codex", "\u4e0d\u8981\u59d4\u6d3e",
                     "/dictator:doctor"):
            self.prompt(text)
            self.assertTrue(self.edit(500), text)
            self.assertIsNone(self.stop())
        self.prompt("fix")
        self.assertIsNone(self.run_hook("PreToolUse", tool_name="Edit", permission_mode="plan",
                                        tool_input={"new_string": "x\n" * 500}))

    def test_home_folder_is_not_gated(self):
        monitor(dict(session_id="session", hook_event_name="UserPromptSubmit", prompt="fix", cwd=str(Path.home())))
        self.assertTrue(self.edit(500))

    def test_no_extra_research_after_agent_or_edit(self):
        for name in ("Agent", "Edit"):
            self.prompt("fix this")
            self.tool(name)
            for _ in range(4):
                self.assertIsNone(self.tool("Read"))

    def test_compact_prompt_and_provider_choice(self):
        self.assertIsNone(route({"prompt": "Codex only please"}))
        self.assertIsNone(route({"prompt": "work solo"}))
        hint = route({"prompt": "implement the importer"})["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(hint), 220)

    def test_large_shell_hint_once_without_echo_or_replacement(self):
        output = {"stdout": "sensitive text" * 800}
        def shell():
            return self.tool("Bash", tool_response=output)
        hint = shell()["hookSpecificOutput"]
        self.assertIn("Large output", hint["additionalContext"])
        self.assertNotIn("sensitive", str(hint))
        self.assertNotIn("updatedToolOutput", hint)
        self.assertIsNone(shell())
        self.prompt("private task")
        self.assertIsNone(shell())
        self.prompt("resume work")
        self.assertIsNone(self.tool("Bash", tool_response={"stdout": "a" * 8000}))
        self.assertTrue(shell())

    def test_long_investigation_reminder_once(self):
        self.prompt("why is it slow?")
        for i in range(20):
            self.assertEqual("worker codex" in str(self.tool("Read")), i == 2)

    def test_no_reminder_while_a_job_runs(self):
        self.job()
        for _ in range(20):
            self.assertFalse(self.tool("Read"))

    def test_home_dashboard_without_delegation(self):
        team = Team(Path.home())
        with self.assertRaises(ValueError):
            team.delegate(task="review")
        self.assertEqual(dashboard(team.root)["totals"], [])


class Meter(unittest.IsolatedAsyncioTestCase):
    async def test_receipts_across_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            demo = root/"demo"
            demo.mkdir()
            binary = root/"codex"
            binary.symlink_to(Path(__file__).resolve().parent/"fake_cli.py")
            with patch.dict(os.environ, {"HOME": str(root), "CLAUDE_CONFIG_DIR": tmp,
                                         "DICTATOR_CODEX": str(binary)}):
                team = Team(demo)
                for task in ("sensitive fixture phrase", "break"):
                    job = team.delegate("codex", task)["jobs"][0]
                    await team.result([job["id"]],wait=5)
                await team.close()
                usage = dashboard(demo)
                self.assertEqual(len(usage["recent"]), 2)
                self.assertEqual(usage["recent"][1]["input"],111)
                self.assertEqual(usage["recent"][1]["output"],22)
                self.assertEqual(usage["recent"][0]["status"],"failed")
                self.assertNotIn("sensitive fixture phrase",str(usage))
                self.assertFalse(dashboard(root)["recent"])
                self.assertEqual(dashboard(root,all_projects=True)["recent"],usage["recent"])
