"""Track tool receipts per turn. Stop can request one extra turn, never loop."""
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from usage import database, one_shot, progress, project_folder

SKIP = re.compile(r"\b(solo|locally only|local only|offline|private|confidential|no agents?|"
                  r"no delegation|no workers?|claude only|without delegating|work alone|"
                  r"(?:don't|do not|never|without|skip|no) (?:use |using )?(?:delegat\w*|codex|antigravity|review|subagents?))\b"
                  r"|不要委派|不要分配|自己做|不用代理|不要调用|仅本地|保密", re.I)
ONE_PROVIDER = re.compile(r"\b(?:antigravity|codex)\s+only\b|\bonly (?:use )?(?:codex|antigravity)\b", re.I)
READ = {"Read", "Grep", "Glob", "Bash", "Agent"}
WRITE = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PREFIX = "mcp__plugin_dictator_team__"
# A Codex edit takes minutes, so Claude makes small changes itself. Limits apply to each prompt.
SMALL_EDITS, SMALL_LINES = 5, 60
LONG_INVESTIGATION = 12
# Claude Code submits this as a prompt when a background command ends.
NOTIFICATION = "<task-notification>"


# Detect common workspace mutations. This is a routing hint, not a shell sandbox.
SHELL_WRITE = re.compile(
    r"(?:^|[\s;|&(/])(?:apply_patch|patch|tee|touch|mkdir|mv|cp|rm|rmdir|install|rsync|truncate|dd|ln)\s"
    r"|(?:^|[\s;|&(/])(?:g?sed|perl|ruby)\b[^;\n|]*\s-\w*i"
    r"|\bgit\s+(?:apply|restore|checkout|reset|clean|mv|rm|cherry-pick|merge|rebase)\b"
    r"|\b(?:npm|pnpm|yarn|bun)\s+(?:add|remove|uninstall|create)\b"
    r"|(?<![=\-])>{1,2}(?![>&]|\s*/(?:dev/(?:null|stderr|stdout)\b|tmp/|private/tmp/))\s*\S"
)
SCRIPT_WRITE = re.compile(
    r"\b(?:write_text|write_bytes|writeFile(?:Sync)?|appendFile(?:Sync)?|write|writelines|unlink|rename)\s*\("
    r"|\bopen\s*\([^\n)]*,\s*['\"][wax]")
# These run their quoted text or heredoc as shell commands. Elsewhere it is only data.
NESTED_SHELL = re.compile(r"\b(?:bash|sh|zsh)\s+(?:-\w*c\b|[^;\n]*<<)")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1(.*?\n).*?^\s*\2\b", re.S | re.M)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", re.S)
BACKGROUND_WAIT = re.compile(r"team\.py['\"]?\s+wait\s+([a-f0-9 ]+)")


def mutates(name, event):
    if name != "Bash":
        return name in WRITE
    command = (event.get("tool_input") or {}).get("command") or ""
    if SCRIPT_WRITE.search(command):
        return True
    if not NESTED_SHELL.search(command):
        command = QUOTED.sub('""', HEREDOC.sub(r'""\3', command))
    return bool(SHELL_WRITE.search(command))


def target(state, event):
    """The file an edit tool changes and the project folder, where known. The shell folder can move."""
    data = event.get("tool_input") or {}
    path = data.get("file_path") or data.get("notebook_path")
    return (Path(path).resolve() if path else None,
            project_folder(state["workspace"], os.environ.get("CLAUDE_PROJECT_DIR"), event.get("cwd")))


def within(path, folder):
    return folder in (path, *path.parents)


def size(event):
    data = event.get("tool_input") or {}
    return sum(max(len(str(edit.get(key) or "").splitlines())
                   for key in ("old_string", "new_string", "content", "new_source", "command"))
               for edit in data.get("edits") or [data])


def small(state, event):
    return state["edits"] < SMALL_EDITS and state["lines"] + size(event) <= SMALL_LINES


def eligible(event):
    return (event.get("cwd") not in ("/", os.path.expanduser("~"))
            and not event.get("agent_id") and event.get("permission_mode") != "plan"
            and os.getenv("DICTATOR_SOLO") != "1")


def payload(response):
    if isinstance(response, dict) and "structuredContent" in response:
        response = response["structuredContent"]
    if isinstance(response, dict) and "content" in response:
        response = response["content"]
    if isinstance(response, list):
        response = next((x.get("text") for x in response if isinstance(x, dict) and "text" in x), None)
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except ValueError:
            return {}
    return response if isinstance(response, dict) else {}


def start_turn(event, old):
    """New prompts reset the turn, except for jobs that are still held by a live server."""
    prompt = event.get("prompt") or ""
    receipts = progress(old["pending"]) if old.get("pending") else {}
    pending = [id for id in old.get("pending", []) if receipts.get(id, {}).get("live")]
    exempt = bool(not eligible(event) or not prompt.strip() or SKIP.search(prompt) or ONE_PROVIDER.search(prompt)
                  or prompt.lstrip().startswith("/") and not prompt.lstrip().startswith("/dictator:run"))
    if exempt and not pending:
        return None
    state = old if pending else dict(waiting=[], workspace=old.get("workspace"), reviewed=False, failed=False, writer=None, scope=[],
                                     implemented=False, fallback=False, large=False)
    state.update(pending=pending, exempt=exempt, reads=0, edits=0, lines=0, stop_requested=False)
    return state


def before_write(state, event):
    """Return a reason to hold this change, or None."""
    path, project = target(state, event)
    if path and project and not within(path, project):
        return None
    if state["pending"]:
        if state["writer"] and path and project and small(state, event) and not any(
                within(path, (project / part).resolve()) for part in state["scope"]):
            return None
        return ("Dictator jobs " + ", ".join(state["pending"]) + " are still using the workspace" +
                (" to change " + ", ".join(state["scope"]) if state["writer"] else "") +
                ". Meanwhile read, plan or run checks" +
                (", or make small Edit changes outside those paths" if state["writer"] else "") +
                ". If they have finished, call result once with these IDs.")
    if state["fallback"] or small(state, event):
        return None
    if state["implemented"]:
        return ("Codex already handled the previous assignment. Verify its diff. For a distinct remaining "
                "change too large to make yourself, send only the new work to " + PREFIX + "delegate with "
                "worker auto, mode edit and a narrow scope. Never replay an applied change. If nothing remains, finish.")
    return ("This goes past the small changes you make yourself (" + str(SMALL_EDITS) + " edits and " +
            str(SMALL_LINES) + " changed lines per prompt). Assign it to Codex with dictator:run and " + PREFIX +
            "delegate, worker auto, mode edit, a sanitized assignment and narrow project-relative scope. "
            "Do not split it into small edits or switch tools. If the team tools are unavailable or the task is "
            "unsafe to share, explain that. The user can reply \"work solo\".")


def before_stop(state):
    """Return a reason to continue the turn, or None."""
    if state["pending"]:
        jobs = progress(state["pending"]).values()
        running = any(job["live"] and job["status"] == "running" for job in jobs)
        if running and not one_shot():
            if set(state["pending"]) <= set(state["waiting"]):
                return None
            return ("Dictator jobs " + ", ".join(state["pending"]) + " are still running. Start the wait command that "
                    "delegate returned with Bash and run_in_background, then end your turn. It notifies you on completion.")
        return ("Dictator reports are uncollected. Call result once, omitting wait, for IDs " +
                ", ".join(state["pending"]) + ". Check them or explain the specific failure. Do not repeat writes.")
    if not (state["implemented"] or state["large"]) or state["reviewed"]:
        return None
    if state["failed"]:
        return ("Independent review failed or was cancelled. Do not repeat a denied action or rewrite. "
                "Verify locally and disclose the missing review.")
    return ("The finished changes lack an independent review. Launch one with " + PREFIX + "delegate, worker auto, "
            "mode review and a concise sanitized assignment covering every change of this request. Run your own "
            "checks while it works. Respect provider choices, solo requests, permissions and privacy. "
            "If blocked, verify locally and state the gap.")


def collect(state, name, event):
    """Update job tracking from a team tool response."""
    if name == PREFIX + "cancel":
        jid = (event.get("tool_input") or {}).get("id")
        if jid in state["pending"]:
            state["pending"].remove(jid)
            state["failed"] = True
            if jid == state["writer"]:
                state["writer"] = None
        return
    data = payload(event.get("tool_response"))
    state["workspace"] = data.get("workspace") or state["workspace"]
    for job in data.get("jobs") or []:
        if not isinstance(job, dict):
            continue
        jid, status = job.get("id"), job.get("status")
        writer = job.get("mode") == "edit" and job.get("worker") == "codex"
        if name == PREFIX + "delegate" and status == "unavailable":
            state["failed"] = True
            if writer:
                state.update(implemented=False, fallback=True)
            continue
        if not isinstance(jid, str) or not re.fullmatch("[a-f0-9]{12}", jid):
            continue
        if name == PREFIX + "delegate":
            if jid not in state["pending"]:
                state["pending"].append(jid)
            if writer:
                state.update(writer=jid, scope=job.get("scope") or [], reviewed=False, implemented=False,
                             fallback=False, failed=False)
            continue
        if status == "partial":  # A server from before 2.3 whose automatic review failed.
            status = "completed"
        if jid not in state["pending"] or status not in (
                "completed", "failed", "cancelled", "timed_out"):
            continue
        if status == "completed" and not job.get("report"):
            continue  # status-only list, collect full result first
        if jid == state["writer"]:
            if not writer:
                continue
            state["writer"] = None
            state["implemented"] = status == "completed"
            state["fallback"] = status in ("failed", "timed_out")
        state["pending"].remove(jid)
        state["stop_requested"] = False  # A finished job can create new review work.
        if status != "completed":
            state["failed"] = True
        elif job.get("mode") == "review":
            state["reviewed"] = True


def gate(event):
    key = event.get("session_id")
    kind = event.get("hook_event_name")
    if not key or kind not in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
        return
    if kind == "UserPromptSubmit" and (event.get("prompt") or "").lstrip().startswith(NOTIFICATION):
        return  # The user's last request, including a solo request, still applies.
    action = None
    with database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS turns (session TEXT PRIMARY KEY, stamp REAL, state TEXT)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT state FROM turns WHERE session=?", (key,)).fetchone()
        state = json.loads(row[0]) if row else {}
        if "lines" not in state:
            state = {}  # No tracked turn, or one saved by a version before 2.3.
        name, data = event.get("tool_name", ""), event.get("tool_input") or {}
        if kind == "UserPromptSubmit":
            db.execute("DELETE FROM turns WHERE session=? OR stamp<?", (key, time.time()-86400))
            state = start_turn(event, state)
            if not state:
                return
        elif not state or not eligible(event):
            return
        elif kind == "PreToolUse":
            reason = before_write(state, event) if mutates(name, event) and not state["exempt"] else None
            return reason and {"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}
        elif kind == "Stop":
            # Ask for one more turn at most. Keep the row while jobs run so the next prompt still tracks them.
            asked = event.get("stop_hook_active") or state["stop_requested"]
            reason = None if asked or state["exempt"] else before_stop(state)
            if reason:
                state["stop_requested"] = True
                action = {"decision": "block", "reason": reason}
            elif not state["pending"]:
                db.execute("DELETE FROM turns WHERE session=?", (key,))
                return
        elif name.startswith(PREFIX):
            collect(state, name, event)
        elif name == "Bash" and data.get("run_in_background") and (
                match := BACKGROUND_WAIT.search(data.get("command") or "")):
            state["waiting"] = sorted({*state["waiting"], *match[1].split()})
        elif state["exempt"]:
            return
        elif mutates(name, event):
            path, project = target(state, event)
            if path and project and not within(path, project):
                return
            if not small(state, event):
                state.update(large=True, reviewed=False)
            state["edits"] += 1
            state["lines"] += size(event)
        elif name in READ:
            state["reads"] += 1
            if state["reads"] == LONG_INVESTIGATION and not state["pending"] and not state["implemented"]:
                action = {"hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": (
                        "This is becoming a long investigation. If a focused read-only question would help, send it "
                        "to Codex via dictator:run (worker codex, mode review) and keep working while it runs. "
                        "Skip if nearly finished, private, restricted, unrelated or already assigned.")}}
        db.execute("INSERT OR REPLACE INTO turns VALUES (?,?,?)", (key, time.time(), json.dumps(state)))
    return action


def monitor(event):
    try:
        return gate(event)
    except (OSError, TypeError, ValueError, AttributeError, sqlite3.Error):
        return {"systemMessage": "Dictator review tracking unavailable. Check the plugin data directory."}
