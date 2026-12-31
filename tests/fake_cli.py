#!/usr/bin/env python3
"""A deterministic CLI double. Assertions here exercise both wire formats."""
import json
import os
from pathlib import Path
import sys
import time

name, args = Path(sys.argv[0]).name, sys.argv[1:]
if name == "claude":
    if args == ["auth", "status", "--json"]:
        print('{"loggedIn": true}')
    elif args == ["--version"]:
        print("Test Claude")
    else:
        print(json.dumps(args))
    sys.exit(0)
if args == ["--version"]:
    print(name + " test")
    sys.exit(0)
if args in (["login", "--status"], ["login", "status"]):
    print("Fake login address: sensitive@example.com")
    sys.exit(0)
assert "ANTHROPIC_API_KEY" not in os.environ
assert "EXTRA_PRIVATE_VALUE" not in os.environ
assert os.getcwd() == str(Path.home().resolve() / "demo") or Path(".git").is_dir()
assert not any("dangerous" in arg for arg in args)
if name == "codex":
    assert args[:4] == ["--ask-for-approval", "never", "exec", "--ephemeral"]
    assert args[-1] == "-"
    text = sys.stdin.read()
    assert args[args.index("--sandbox")+1] == ("read-only" if "Review only." in text else "workspace-write")
else:
    assert name == "agy"
    assert "--sandbox" in args and "--disable-slash-commands" in args
    assert args[-4:] == ["--input-format", "stream-json", "--output-format", "stream-json"]
    events = sys.stdin.readlines()
    assert len(events) == 1
    event = json.loads(events[0])
    assert event["event"] == "user"
    text = event["message"]["content"]
    assert args[args.index("--mode")+1] == ("plan" if "Review only." in text else "auto")
    print(json.dumps({"event": "step_update", "step_update": "omit internal text"}))
task = text.split("Assignment from Claude:\n", 1)[1]
assert task not in args
if "Independently verify the implementation in" in text:
    assert "Review only." in text
    assert Path("fix.txt").read_text() == "codex"
    assert "codex private report" not in text
    if task in ("write-quota", "write-denied") and name == "agy":
        error = ("Individual quota reached. Please upgrade your subscription to increase your limits. "
                 "Resets in 14h38m0s." if task == "write-quota" else "Permission denied")
        print(json.dumps({"event":"result","result":{"status":"ERROR","error":error}}))
        sys.exit(1)
    if task == "write-empty-review" and name == "agy":
        print(json.dumps({"event":"result","result":{"status":"SUCCESS","response":""}}))
        sys.exit(0)
    task = "wait" if task == "write-slow-review" else "checked after edit"
elif task in ("write-quota", "write-denied", "write", "write-slow-review", "write-empty-review"):
    assert '["fix.txt"]' in text
    Path("fix.txt").write_text(name)
    task = "private report"
if task == "roles":
    assert ("Focus on correctness" if name == "codex" else "Focus on user-visible") in text
if task == "wait":
    Path(name + ".pid").write_text(str(os.getpid()))
    time.sleep(50)
if task == "barrier":
    Path(name + ".ready").touch()
    other = Path(("agy" if name == "codex" else "codex") + ".ready")
    until = time.monotonic() + 3
    while not other.exists():
        assert time.monotonic() < until
        time.sleep(0.01)
if task == "break":
    print("private prompt text", file=sys.stderr)
    print("Error: missing token=supersecret", file=sys.stderr)
    sys.exit(4)
if task == "empty":
    sys.exit(0)
if task == "deny":
    print("tool was denied by policy", file=sys.stderr)
reply = "READY" if "Respond with just READY." in task else name + " " + task
if task == "long":
    reply = "x" * 20000 + "conclusion"
if name == "codex":
    assert "--json" in args
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": reply}}))
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 111, "output_tokens": 22}}))
else:
    status = "ERROR" if task == "error" else "SUCCESS"
    print(json.dumps({"event": "result", "result": {"status": status, "response": reply, "error": "oops"}}))
