import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugin/scripts"
sys.path.insert(0, str(SCRIPTS))
from workers import Team, MAX_RESPONSE, doctor


class Fixture:
    def setup_fixture(self):
        tmp = tempfile.TemporaryDirectory(prefix="Dictator tests ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.demo = self.home / "demo"
        self.demo.mkdir()
        self.config = self.home / "claude config"
        env = dict(HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.config),
                   ANTHROPIC_API_KEY="never-sent", EXTRA_PRIVATE_VALUE="also-private")
        for name in ("claude", "codex", "agy"):
            binary = self.home / name
            binary.symlink_to(ROOT / "tests/fake_cli.py")
            env["DICTATOR_" + name.upper()] = str(binary)
        p = patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)


class WorkerTests(Fixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.setup_fixture()
        self.team = Team(self.demo)
        self.addAsyncCleanup(self.team.close)

    def start(self, worker="codex", task="check", **kw):
        return [j["id"] for j in self.team.delegate(worker, task, **kw)["jobs"]]

    async def collect(self, ids):
        return (await self.team.result(ids, wait=6))["jobs"]

    async def test_parallel_reports_and_barrier(self):
        ids = self.start("both", "barrier")
        self.assertEqual(len((await self.team.result())["jobs"]), 2)
        with self.assertRaises(ValueError):
            self.start()
        with self.assertRaises(ValueError):
            self.start(mode="edit", scope=["fix.txt"])
        jobs = await self.collect(ids)
        self.assertEqual([j.get("report") for j in jobs], ["codex barrier", "agy barrier"], jobs)

    async def test_untrusted_prompt_is_data(self):
        task = 'echo $(touch injected) && /exit\n"quoted" 你好'
        jobs = await self.collect(self.start("both", task))
        self.assertEqual([j.get("report") for j in jobs], ["codex " + task, "agy " + task], jobs)
        self.assertFalse((self.demo / "injected").exists())

    async def test_edit_scopes_and_exclusivity(self):
        for worker, author in [("codex", "codex"), ("antigravity", "agy")]:
            ids = self.start(worker, "write", mode="edit", scope=["fix.txt"])
            with self.assertRaisesRegex(ValueError, "exclusive"):
                self.start()
            job, = await self.collect(ids)
            self.assertEqual(job["status"], "completed", job)
            self.assertEqual((self.demo / "fix.txt").read_text(), author)

    async def test_bad_assignments(self):
        (self.demo / "alias").symlink_to(self.home)
        for scope in [None, [], [".."], ["/tmp"], ["."], [".env"], [".git/config"],
                      [".ENV"], [".Git/config"], [".Claude/settings.json"], ["alias/file"],
                      ["dir/../example"], ["a\nb"], [False]]:
            with self.assertRaises(ValueError):
                self.start(mode="edit", scope=scope)
        for options in [dict(worker="both", mode="edit", scope=["a"]), dict(worker="bash"),
                        dict(task=""), dict(mode="bogus"), dict(timeout=5), dict(scope=["a"])]:
            with self.assertRaises(ValueError):
                self.start(**options)
        with self.assertRaises(ValueError):
            await self.team.result(["unknown"])
        with self.assertRaises(ValueError):
            await self.team.result(wait=120)

    async def test_errors_and_empty_results(self):
        for task in ("break", "empty"):
            for job in await self.collect(self.start("both", task)):
                self.assertEqual(job["status"], "failed", job)
                self.assertNotIn("supersecret", str(job))
                self.assertNotIn("private prompt", str(job))
        job, = await self.collect(self.start("antigravity", "error"))
        self.assertEqual(job["status"], "failed")
        self.assertIn("oops", job["error"])

    async def test_limits_and_soft_denials(self):
        for job in await self.collect(self.start("both", "long")):
            self.assertLessEqual(len(job["report"]), MAX_RESPONSE)
            self.assertTrue(job["report"].endswith("conclusion"))
        for job in await self.collect(self.start("both", "deny")):
            self.assertIn("warning", job)

    async def test_missing_worker_does_not_prevent_healthy_one(self):
        with patch.dict(os.environ, {"DICTATOR_AGY": str(self.home / "missing")}):
            a, b = self.team.delegate("both", "check")["jobs"]
            self.assertEqual(b["status"], "unavailable")
            job, = await self.collect([a["id"]])
            self.assertEqual(job["report"], "codex check")

    async def test_cancel_immediately_and_while_running(self):
        id, = self.start(task="wait")
        self.assertEqual((await self.team.cancel(id))["status"], "cancelled")
        id, = self.start(task="wait")
        for _ in range(150):
            if (self.demo / "codex.pid").exists():
                break
            await asyncio.sleep(0.02)
        pid = int((self.demo / "codex.pid").read_text())
        self.assertEqual((await self.team.cancel(id))["status"], "cancelled")
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    async def test_timeout_and_recovery(self):
        id, = self.start(task="wait")
        self.team.get(id).timeout = 0.15
        job, = await self.collect([id])
        self.assertEqual(job["status"], "timed_out")
        job, = await self.collect(self.start())
        self.assertEqual(job["status"], "completed")

    async def test_doctor_never_emits_account_identity(self):
        result = await doctor(self.demo)
        self.assertNotIn("@", str(result))
        for name in ("claude", "codex", "antigravity"):
            self.assertEqual(result[name]["login"], "ready")


class LauncherTests(Fixture, unittest.TestCase):
    def setUp(self):
        self.setup_fixture()

    def launch(self, *args, check=True):
        return subprocess.run([ROOT / "dictator", *args], cwd=self.demo, check=check, timeout=15,
                              text=True, capture_output=True)

    def test_session_modes_and_prompt(self):
        args = json.loads(self.launch("-p", 'task "x"').stdout)
        self.assertEqual(args[-2:], ["-p", 'task "x"'])
        self.assertEqual(args[args.index("--permission-mode") + 1], "auto")
        self.assertEqual(args[args.index("--permission-prompts") + 1], "none")
        self.assertNotIn("Bash", " ".join(args))
        self.assertNotIn("bypass", " ".join(args))
        args = json.loads(self.launch("--permission-mode=plan", "inspect").stdout)
        self.assertNotIn("--allowedTools", args)
        self.assertEqual(args[-2:], ["plan", "inspect"])

    def test_install_uninstall(self):
        plugin = self.config / "skills/dictator"
        self.launch("--install")
        self.launch("--install")
        self.assertEqual(plugin.resolve(), ROOT / "plugin")
        self.assertIn("--plugin-dir", json.loads(self.launch("--setting-sources", "project", "go").stdout))
        self.assertFalse((self.config / "settings.json").exists())
        self.launch("--uninstall")
        self.assertFalse(plugin.exists())
        plugin.mkdir()
        self.assertNotEqual(self.launch("--install", check=False).returncode, 0)
        self.launch("--uninstall")
        self.assertTrue(plugin.is_dir())

    def test_smoke_against_stubs(self):
        self.assertEqual(self.launch("--smoke").stdout.splitlines(), ["codex ready", "antigravity ready"])


class StdioTests(Fixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.setup_fixture()
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-B", SCRIPTS / "team.py", "serve", str(self.demo),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        self.addAsyncCleanup(self.close)
        self.count = 0

    async def close(self):
        self.proc.stdin.close()
        await asyncio.wait_for(self.proc.wait(), 5)
        self.assertEqual(self.proc.returncode, 0, await self.proc.stderr.read())

    async def rpc(self, method, **params):
        self.count += 1
        message = {"jsonrpc": "2.0", "id": self.count, "method": method, "params": params}
        self.proc.stdin.write((json.dumps(message) + "\n").encode())
        await self.proc.stdin.drain()
        res = json.loads(await asyncio.wait_for(self.proc.stdout.readline(), 8))
        self.assertEqual(res["id"], self.count)
        return res["result"]

    async def call(self, name, is_error=False, **args):
        result = await self.rpc("tools/call", name=name, arguments=args)
        self.assertEqual(result["isError"], is_error, result)
        return json.loads(result["content"][0]["text"])

    async def test_mcp_roundtrip(self):
        response = await self.rpc("initialize", protocolVersion="2025-06-18")
        self.assertEqual(response["protocolVersion"], "2025-06-18")
        tools = (await self.rpc("tools/list"))["tools"]
        self.assertEqual(set(t["name"] for t in tools), {"doctor", "delegate", "result", "cancel"})
        await self.call("delegate", True, worker="codex", task="bad", cwd="/tmp")
        await self.call("delegate", True, worker="both", mode="edit", task="bad")
        reply = await self.call("delegate", worker="both", task="check")
        ids = [j["id"] for j in reply["jobs"]]
        jobs = (await self.call("result", ids=ids, wait=6))["jobs"]
        self.assertEqual([j.get("report") for j in jobs], ["codex check", "agy check"], jobs)
        self.assertEqual((await self.call("doctor"))["workspace"], str(self.demo))

    async def test_shutdown_cancels_jobs(self):
        await self.call("delegate", worker="antigravity", task="wait")
        for _ in range(100):
            if (self.demo / "agy.pid").exists():
                break
            await asyncio.sleep(0.02)
        pid = int((self.demo / "agy.pid").read_text())
        self.proc.stdin.close()
        await asyncio.wait_for(self.proc.wait(), 5)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()
