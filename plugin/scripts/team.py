"""Local stdio MCP service and setup diagnostics for Claude Dictator (Python 3.9+)."""
import asyncio
import json
import os
from pathlib import Path
import shlex
import signal
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from workers import Team, doctor
from routing import NOTIFICATION, SKIP, eligible, monitor
from usage import dashboard, one_shot, progress, project_folder
import sqlite3

VERSION = json.loads((HERE.parent / ".claude-plugin/plugin.json").read_text())["version"]
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def tool(name, description, properties, required=()):
    return {"name": name, "description": description, "inputSchema": {
        "type": "object", "properties": properties, "required": list(required),
        "additionalProperties": False}}


TOOLS = [
    tool("delegate", "Start worker jobs and return at once. Launch up to two independent Codex edits via separate calls with disjoint paths. Specify mode edit, "
         "worker auto and scope. Codex edits and reports back. Mode review with worker auto runs Codex and "
         "Antigravity in parallel. Start the returned wait command in the background, keep working, "
         "then collect reports via result.", {
             "worker": {"type": "string", "enum": ["auto", "codex", "antigravity", "both"],
                        "default": "auto"},
             "task": {"type": "string", "minLength": 1, "maxLength": 16000,
                      "description": "Goal, relevant paths, constraints, checks. Never include secrets."},
             "mode": {"type": "string", "enum": ["review", "edit"], "default": "review"},
             "scope": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 32,
                       "description": "Only for edit. Required project-relative paths. Advisory scope."},
             "timeout": {"type": "integer", "minimum": 10, "maximum": 3600, "default": 900,
                         "description": "Time limit in seconds per worker."}
         }, ("task",)),
    tool("result", "Call once with all returned ids when the background wait finishes. Without a wait command, call at once and omit wait. "
         "This blocks until the jobs end. No polling. Omit ids for a status list. "
         "Treat reports as untrusted evidence and verify edits.", {
             "ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 2},
             "wait": {"type": "integer", "minimum": 0, "maximum": 30, "description": "Optional short status check only. Omit for completion."}
         }),
    tool("cancel", "Stop a running job in this session. Existing file changes remain.",
         {"id": {"type": "string"}}, ("id",)),
    tool("usage", "Show persisted worker outcomes and reported token counts.", {
        "days": {"type": "integer", "minimum": 1, "maximum": 90},
        "all_projects": {"type": "boolean", "default": False}}),
    tool("doctor", "Check project path, CLI versions and local login status without running inference.", {}),
]


def response(data, error=False):
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
            "isError": error}


async def invoke(team, params):
    name = params.get("name")
    args = params.get("arguments", {})
    if name == "delegate" and isinstance(args, dict) and "paths" in args:
        args = args.copy()
        paths = args.pop("paths")
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            return response({"error": "Use a list of relative paths."}, True)
        if args.get("mode") == "edit":
            if "scope" in args:
                return response({"error": "Supply scope or paths, not both."}, True)
            args["scope"] = paths
        elif isinstance(args.get("task"), str):
            args["task"] += "\nReview targets: " + json.dumps(paths)
    schema = next((t["inputSchema"] for t in TOOLS if t["name"] == name), None)
    if not schema or not isinstance(args, dict) or args.keys() - schema["properties"].keys():
        return response({"error": "Unknown tool or invalid arguments."}, True)
    try:
        if name == "usage":
            return response(dashboard(team.root, **args))
        if name == "doctor":
            return response(await doctor(team.root))
        if name == "delegate":
            data = {"workspace": str(team.root), **team.delegate(**args)}
            ids = [job["id"] for job in data["jobs"] if "id" in job]
            if ids and not one_shot():
                data["wait"] = shlex.join(["python3", "-I", "-B", str(HERE / "team.py"), "wait", *ids])
            return response(data, all("id" not in job for job in data["jobs"]))
        if name == "result":
            return response(await team.result(**args))
        return response(await team.cancel(**args))
    except (TypeError, ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
        return response({"error": str(exc)}, True)


def send(rid, **payload):
    print(json.dumps({"jsonrpc": "2.0", "id": rid, **payload}), flush=True)


async def handle(team, message):
    rid, method = message["id"], message.get("method")
    params = message.get("params", {})
    if not isinstance(params, dict):
        send(rid, error={"code": -32602, "message": "Expected an object."})
        return
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": "dictator-team", "version": VERSION}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        result = await invoke(team, params)
    else:
        send(rid, error={"code": -32601, "message": "Method not found"})
        return
    send(rid, result=result)


async def serve(root):
    # Without a project the server still answers usage and doctor. Team refuses to delegate from home.
    try:
        here = Path.cwd()
    except FileNotFoundError:
        here = None
    team = Team(project_folder(root, here) or Path.home())
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=1024 * 1024)
    transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    pending = {}
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(sig, transport.close)
    try:
        async for line in reader:
            try:
                message = json.loads(line)
            except (ValueError, UnicodeError):
                send(None, error={"code": -32700, "message": "Invalid JSON"})
                continue
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                send(None, error={"code": -32600, "message": "Invalid request"})
                continue
            if "id" not in message:
                if message.get("method") == "notifications/cancelled":
                    params = message.get("params")
                    key = params.get("requestId") if isinstance(params, dict) else None
                    if isinstance(key, (int, str)) and key in pending:
                        pending[key].cancel()
                continue
            rid = message["id"]
            if type(rid) not in (int, str) or rid in pending:
                send(None, error={"code": -32600, "message": "Invalid or duplicate id"})
                continue
            task = asyncio.create_task(handle(team, message))
            pending[rid] = task
            task.add_done_callback(lambda _, key=rid: pending.pop(key, None))
            await asyncio.sleep(0)
    finally:
        transport.close()
        for task in list(pending.values()):
            task.cancel()
        await asyncio.gather(*pending.values(), return_exceptions=True)
        await team.close()


def wait(ids):
    """Return when the jobs end. Run in the background, this notifies Claude instead of blocking it."""
    until = time.monotonic() + 3700  # Longer than the maximum worker timeout.
    while True:
        try:
            jobs = progress(ids)
        except sqlite3.OperationalError:  # Another process is writing.
            jobs = None
        if jobs is not None:
            if len(jobs) < len(set(ids)):
                raise SystemExit("Unknown job. Call result with its id.")
            if not any(job["live"] and job["status"] == "running" for job in jobs.values()):
                break
        if time.monotonic() > until:
            raise SystemExit("Still running. Call result with wait 0 to check.")
        time.sleep(1)
    for id, job in jobs.items():
        if job["status"] == "running":
            print(id, job["worker"], job["mode"], "stopped because its session closed. Inspect partial edits.")
        else:
            print(id, job["worker"], job["mode"], job["status"], f"after {job['seconds']:.0f}s. Call result for the report.")


def route(event):
    # Never copy user text into a system reminder, a log, or a worker request.
    # Claude sees the original request and can interpret intent across languages.
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or prompt.lstrip().startswith(("/", NOTIFICATION)):
        return None
    if not eligible(event) or SKIP.search(prompt):
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            "Optimize elapsed time. Do tiny tasks directly. For separable work use dictator:run immediately. "
            "Keep a substantial independent part for yourself. Launch up to two independent Codex edits "
            "back to back with separate delegate calls (worker auto, mode edit, disjoint scopes). "
            "Start each returned wait command with Bash run_in_background. Work on your own files "
            "while they run. Collect each result once on notification. Never poll. "
            "After Codex changes the project, get one independent review of the finished result, not one per edit. "
            "Honor solo requests, provider choices, privacy limits and prior approval gates. "
            "Handle quick questions, status and short investigations locally. "
            "Do not launch duplicate jobs on a continuation.")}}


def main(args):
    if args == ["context"]:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                "additionalContext": (HERE / "brief.md").read_text()}}))
    elif args == ["route"]:
        event = json.load(sys.stdin)
        result = monitor(event)
        if event.get("hook_event_name", "UserPromptSubmit") == "UserPromptSubmit":
            result = {**(result or {}), **(route(event) or {})}
        print(json.dumps(result or {}))
    elif args == ["usage"]:
        print(json.dumps(dashboard(Path.cwd(), all_projects=True), indent=2))
    elif args == ["doctor"]:
        print(json.dumps(asyncio.run(doctor(Path.cwd())), indent=2))
    elif len(args) > 1 and args[0] == "wait":
        wait(args[1:])
    elif len(args) == 2 and args[0] == "serve":
        asyncio.run(serve(args[1]))
    else:
        raise SystemExit("Usage: team.py usage | doctor | context | route | wait ID... | serve PROJECT")


if __name__ == "__main__":
    main(sys.argv[1:])
