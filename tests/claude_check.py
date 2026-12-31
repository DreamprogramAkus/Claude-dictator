"""Optional real Claude Code handshake with a temporary home, no model request."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/scripts"))
from workers import locate


async def handshake(launcher, project, env):
    proc = await asyncio.create_subprocess_exec(
        launcher, "--verbose", "--print", "--input-format", "stream-json",
        "--output-format", "stream-json", env=env, cwd=project,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        limit=2 ** 20)
    hooks = []

    async def control(id, subtype):
        msg = {"type": "control_request", "request_id": str(id), "request": {"subtype": subtype}}
        proc.stdin.write((json.dumps(msg) + "\n").encode())
        await proc.stdin.drain()
        while line := await asyncio.wait_for(proc.stdout.readline(), 12):
            event = json.loads(line)
            if event.get("subtype") == "hook_response" and event.get("exit_code") == 0:
                hooks.append(event.get("hook_name", ""))
            response = event.get("response", {})
            if event.get("type") == "control_response" and response.get("request_id") == str(id):
                assert response.get("subtype") == "success", response
                return response["response"]
        raise AssertionError("Claude exited before initialization")

    try:
        info = await control(1, "initialize")
        agents = {a["name"]: a.get("model") for a in info["agents"]}
        assert agents.get("dictator:lookup") == "haiku"
        assert agents.get("dictator:triage") == "sonnet"
        expected = {f"dictator:{path.parent.name}" for path in (ROOT / "plugin/skills").glob("*/SKILL.md")}
        assert expected <= {item["name"] for item in info["commands"]}, "Skills missing"
        assert info["current_permission_mode"] == "auto", info["current_permission_mode"]
        for i in range(2, 17):
            await asyncio.sleep(0.3)
            status = await control(i, "mcp_status")
            servers = [s for s in status["mcpServers"] if s["name"] == "plugin:dictator:team"]
            if servers and servers[0]["status"] == "connected":
                break
        assert len(servers) == 1 and servers[0]["status"] == "connected", status
        assert {t["name"] for t in servers[0]["tools"]} == {"delegate", "result", "doctor", "cancel", "usage"}
        assert Path(servers[0]["config"]["args"][-1]).resolve() == project
        assert sum(h.startswith("SessionStart") for h in hooks) == 1, hooks
        print(launcher.name, "passed: auto, six skills, Haiku and Sonnet helpers, one session hook and five connected tools")
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.communicate(), 6)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()


async def main():
    with tempfile.TemporaryDirectory(prefix="Claude Dictator check ") as folder:
        home = Path(folder).resolve()
        project = home / "test project"
        project.mkdir()
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "CLAUDE_CONFIG_DIR": str(home / "config"),
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DICTATOR_CLAUDE": locate("claude")}
        await handshake(ROOT / "dictator", project, env)
        subprocess.run([ROOT / "dictator", "--install"], env=env, cwd=project, check=True,
                       stdout=subprocess.DEVNULL)
        listing = subprocess.check_output(
            [env["DICTATOR_CLAUDE"], "plugin", "list", "--json"], env=env, cwd=project)
        assert any(p["id"] == "dictator@skills-dir" and p["enabled"] for p in json.loads(listing))
        print("Ordinary Claude Code discovers the installed user plugin")
        await handshake(home / ".local/bin/dictator", project, env)


if __name__ == "__main__":
    asyncio.run(main())
