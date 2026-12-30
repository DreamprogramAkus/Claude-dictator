import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin/scripts"))
from routing import monitor, PREFIX
from usage import dashboard
from workers import Team


class Gate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        env = patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.run_hook("UserPromptSubmit", prompt="Fix multiplayer state and test all failure paths")

    def run_hook(self, kind, **kw):
        return monitor(dict(session_id="session", hook_event_name=kind, **kw))

    def tool(self, name, **kw):
        return self.run_hook("PostToolUse", tool_name=name, **kw)

    def test_repeated_writes_are_held(self):
        response = self.run_hook("PreToolUse", tool_name="Write")
        self.assertEqual(response["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(response, self.run_hook("PreToolUse", tool_name="Write"))
        self.tool("Write")
        self.assertEqual(self.run_hook("Stop")["decision"], "block")
        self.assertFalse(self.run_hook("Stop"))

    def test_exemptions_clear_previous_turn(self):
        for message in ("work solo", "private task", "no delegation", "only use codex", "不要委派", "/dictator:doctor"):
            self.run_hook("UserPromptSubmit", prompt=message)
            for _ in range(3):
                self.tool("Write")
            self.assertFalse(self.run_hook("Stop"))
        self.assertFalse(self.run_hook("PreToolUse", tool_name="Edit", permission_mode="plan"))

    def send(self, name, **fields):
        self.tool(PREFIX + name, tool_response=[{"type":"text", "text": json.dumps(
            {"jobs":[dict(id="012345abcdef", **fields)]})}])

    def blocked(self, command=None):
        result = self.run_hook("PreToolUse", tool_name="Bash" if command else "Edit",
                               tool_input={"command": command})
        return (result or {}).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def test_shell_writes_and_read_only_commands(self):
        for cmd in ("cat > x", "echo y >>x", "cd src && sed -i '' s/a/b/ x", "apply_patch <<EOF",
                    "python3 -c 'p.write_text(x)'", "ls | tee out", "git restore src", "cp a b"):
            self.assertTrue(self.blocked(cmd), cmd)
        for cmd in ("git diff", "git status", "ls 2>/dev/null", "pytest 2>&1", "rg example src"):
            self.assertFalse(self.blocked(cmd), cmd)

    def test_review_does_not_implement(self):
        self.send("delegate", worker="codex", mode="review", status="running")
        self.send("result", worker="codex", mode="review", status="completed", report="ok")
        self.assertTrue(self.blocked())
        self.assertTrue(self.blocked("echo x > src"))
        self.assertFalse(self.run_hook("Stop"))

    def test_collect_writer_report_before_edit(self):
        writer = dict(worker="codex", mode="edit")
        self.send("delegate", status="running", **writer)
        self.assertTrue(self.blocked())
        self.send("result", status="completed", **writer)
        self.assertTrue(self.blocked())
        self.send("result", status="completed", report="done", review={"report":"ok"}, **writer)
        self.assertFalse(self.blocked())
        self.tool("Bash", tool_input={"command":"echo x > file"})
        self.assertIn("review", self.run_hook("Stop")["reason"])
        self.assertFalse(self.run_hook("Stop", stop_hook_active=True))

    def test_failure_fallback_only_for_writer(self):
        self.send("delegate", worker="codex", mode="review", status="unavailable")
        self.assertTrue(self.blocked())
        self.send("delegate", worker="codex", mode="edit", status="unavailable")
        self.assertFalse(self.blocked())

    def test_cancel_does_not_authorize_local_edit(self):
        self.send("delegate", worker="codex", mode="edit", status="running")
        self.tool(PREFIX+"cancel", tool_input={"id":"012345abcdef"})
        self.assertTrue(self.blocked())

    def test_partial_review_does_not_repeat_implementation(self):
        writer = dict(worker="codex", mode="edit")
        self.send("delegate", status="running", **writer)
        self.send("result", status="partial", report="changed", **writer)
        self.assertFalse(self.blocked())

    def test_stop_followup_keeps_gate(self):
        self.send("delegate", worker="codex", mode="review", status="running")
        self.assertEqual(self.run_hook("Stop")["decision"], "block")
        self.send("result", worker="codex", mode="review", status="completed", report="ok")
        self.assertTrue(self.blocked())

    def test_read_only_investigation(self):
        for _ in range(3):
            self.tool("Read")
        self.assertEqual(self.run_hook("Stop")["decision"], "block")

    def test_pending_jobs(self):
        self.send("delegate", status="running")
        self.send("result", status="running")
        self.assertIn("012345abcdef", self.run_hook("Stop")["reason"])

    def test_fresh_review(self):
        self.tool("Edit")
        self.send("delegate", status="running")
        self.send("result", status="completed", mode="edit", review={"report":"checked"}, report="done")
        self.assertIsNone(self.run_hook("Stop"))

    def test_review_becomes_stale_after_writes(self):
        self.send("delegate", status="running")
        self.send("result", status="completed", mode="review", report="checked")
        self.tool("Edit")
        self.assertEqual(self.run_hook("Stop")["decision"],"block")

    def test_no_stop_loop(self):
        self.tool("Write")
        self.assertIsNone(self.run_hook("Stop", stop_hook_active=True))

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
