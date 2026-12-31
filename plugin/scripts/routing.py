"""Track tool receipts per turn. Stop can request one extra turn, never loop."""
import json
import os
import re
import sqlite3
import time

from usage import database

SKIP = re.compile(r"\b(solo|locally only|local only|offline|private|confidential|no agents?|"
                  r"no delegation|no workers?|claude only|without delegating|work alone|"
                  r"(?:don't|do not|never|without|skip|no) (?:use |using )?(?:delegat\w*|codex|antigravity|review|subagents?))\b"
                  r"|不要委派|不要分配|自己做|不用代理|不要调用|仅本地|保密", re.I)
CODE = re.compile(r"\b(implement|build|debug|fix|refactor|optimi[sz]e|migrate|port|integrate|"
                  r"redesign|polish|upgrade|review|audit|diagnose|investigate|rewrite|"
                  r"continue|add|develop|create|test|update|modify|change|replace|remove|improve|finish|make|patch|edit|extend|repair|complete|revamp|rework|style|design|ship)\b|实现|重构|修复|排查|优化|继续|审查|修改|新增|开发|更新|完善|改进|添加|升级|编写|改写", re.I)
READ = {"Read", "Grep", "Glob", "Bash", "Agent"}
WRITE = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PREFIX = "mcp__plugin_dictator_team__"


# Detect common workspace mutations. This is a routing hint, not a shell sandbox.
SHELL_WRITE = re.compile(
    r"(?:^|[\s;|&(/])(?:apply_patch|patch|tee|touch|mkdir|mv|cp|rm|rmdir|install|rsync|truncate|dd|ln)\s"
    r"|(?:^|[\s;|&(/])(?:g?sed|perl|ruby)\b[^;\n|]*\s-\w*i"
    r"|\bgit\s+(?:apply|restore|checkout|reset|clean|mv|rm|cherry-pick|merge|rebase)\b"
    r"|\b(?:npm|pnpm|yarn|bun)\s+(?:add|remove|uninstall|create)\b"
    r"|\b(?:write_text|write_bytes|writeFile(?:Sync)?|appendFile(?:Sync)?|write|writelines|unlink|rename)\s*\("
    r"|\bopen\s*\([^\n)]*,\s*['\"][wax]"
    r"|(?<![=\-])>{1,2}(?![>&]|\s*/dev/(?:null|stderr|stdout)\b)\s*\S"
    r"|\b(?:python[\d.]*|node|ruby|bash|sh|zsh)\s+[^;\n]*<<"
)


def mutates(name, event):
    if name == "Bash":
        return bool(SHELL_WRITE.search(event.get("tool_input", {}).get("command", "")))
    return name in WRITE


def eligible(event):
    return (event.get("cwd") not in ("/", os.path.expanduser("~"))
            and not event.get("agent_id") and event.get("permission_mode") != "plan"
            and os.getenv("DICTATOR_SOLO") != "1")


def receipts(response):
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
            return []
    jobs = response.get("jobs") if isinstance(response, dict) else None
    return jobs if isinstance(jobs, list) else []


def gate(event):
    key = event.get("session_id")
    kind = event.get("hook_event_name")
    if not key or kind not in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
        return
    action = None
    with database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS turns (session TEXT PRIMARY KEY, stamp REAL, state TEXT)")
        db.execute("BEGIN IMMEDIATE")
        if kind == "UserPromptSubmit":
            db.execute("DELETE FROM turns WHERE session=? OR stamp<?", (key, time.time()-86400))
            prompt = event.get("prompt") or ""
            if (not eligible(event) or not prompt.strip() or SKIP.search(prompt) or re.search(r"(?i)\b(?:antigravity|codex)\s+only\b|\bonly (?:use )?(?:codex|antigravity)\b",prompt) or
                    prompt.lstrip().startswith("/") and not prompt.lstrip().startswith("/dictator:run")):
                return
            state = dict(substantial=bool(CODE.search(prompt)), reads=0, edits=0,
                         pending=[], reviewed=False, failed=False, writer=None,
                         implemented=False, fallback=False)
        else:
            row = db.execute("SELECT state FROM turns WHERE session=?", (key,)).fetchone()
            if not row or not eligible(event):
                return
            state = json.loads(row[0])
            # Keep tracking during the extra Stop turn, including any follow-up edits.
            if kind == "Stop":
                if event.get("stop_hook_active") or state.get("stop_requested"):
                    db.execute("DELETE FROM turns WHERE session=?", (key,))
                    return
                state["stop_requested"] = True
                db.execute("UPDATE turns SET state=? WHERE session=?", (json.dumps(state), key))
                if state["pending"]:
                    return {"decision": "block", "reason":
                            "Dictator jobs are still outstanding. Call result once, omitting wait, for IDs " +
                            ", ".join(state["pending"]) + ". Check the reports or explain the specific failure. Do not repeat writes."}
                needs_review = (state.get("implemented") or state["edits"] >= 2 or
                                state["substantial"] and (state["edits"] or state["reads"] >= 3))
                if needs_review and not state["reviewed"]:
                    if state["failed"]:
                        reason = ("Independent review failed or was cancelled. Do not repeat a denied action or rewrite. "
                                  "Verify locally and disclose the missing review.")
                    else:
                        reason = ("Substantial work lacks an independent review of the latest changes. Before finishing, "
                                  "use mcp__plugin_dictator_team__delegate in review mode with a concise sanitized "
                                  "assignment and collect result. Use Codex by default for this check. Respect provider "
                                  "choices, solo requests, permissions and privacy. If blocked, verify locally and state the gap.")
                    return {"decision": "block", "reason": reason}
                db.execute("DELETE FROM turns WHERE session=?", (key,))
                return
            name = event.get("tool_name", "")
            writing = mutates(name, event)
            if kind == "PreToolUse":
                if not writing:
                    return
                if state["pending"]:
                    reason = ("Wait for active Dictator jobs. Call result once, omitting wait, for " +
                              ", ".join(state["pending"]) + " before changing the workspace.")
                elif state.get("implemented"):
                    reason = ("Codex already handled the previous assignment. Verify its diff. "
                              "For a distinct remaining change or failing test, send only the new "
                              "work to mcp__plugin_dictator_team__delegate with worker auto, mode edit "
                              "and a narrow scope. Never replay an applied change. If nothing remains, finish.")
                elif not state.get("fallback"):
                    reason = ("Assign the implementation before editing. Use dictator:run and "
                              "mcp__plugin_dictator_team__delegate with worker auto, mode edit, "
                              "a sanitized assignment and narrow project-relative scope. Collect result "
                              "by ID. Review jobs do not count. Do not retry locally or switch tools. "
                              "If unsafe or blocked, explain the issue. The user can request work solo.")
                else:
                    return
                return {"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": reason}}
            if writing:
                state["edits"] += 1
                state["reviewed"] = False
            elif name in READ:
                state["reads"] += 1
                if (state["reads"] == 3 and not state["pending"] and not state["reviewed"]
                        and not state["failed"] and not state.get("implemented")):
                    action = {"hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": (
                            "For remaining project investigation, send a focused read-only question "
                            "to Codex via dictator:run (worker codex, mode review). If a change is "
                            "already clear, go directly to worker auto, mode edit with scope. "
                            "Skip if finished, private, restricted, unrelated or already assigned.")}}
            elif name == PREFIX + "cancel":
                jid = event.get("tool_input", {}).get("id")
                if jid in state["pending"]:
                    state["pending"].remove(jid)
                    state["failed"] = True
                    if jid == state.get("writer"):
                        state["writer"] = None
            elif name in (PREFIX + "delegate", PREFIX + "result"):
                for job in receipts(event.get("tool_response")):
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
                            state.update(writer=jid, reviewed=False, implemented=False, fallback=False, failed=False)
                        continue
                    if jid not in state["pending"] or status not in (
                            "completed", "partial", "failed", "cancelled", "timed_out"):
                        continue
                    if status in ("completed", "partial") and not job.get("report"):
                        continue  # status-only list, collect full result first
                    if jid == state.get("writer"):
                        if not writer:
                            continue
                        state["writer"] = None
                        state["implemented"] = status in ("completed", "partial")
                        state["fallback"] = status in ("failed", "timed_out")
                    state["pending"].remove(jid)
                    if status != "completed":
                        state["failed"] = True
                    elif job.get("mode") == "review" or job.get("review", {}).get("report"):
                        state["reviewed"] = True
        db.execute("INSERT OR REPLACE INTO turns VALUES (?,?,?)", (key, time.time(), json.dumps(state)))
    return action


def monitor(event):
    try:
        return gate(event)
    except (OSError, TypeError, ValueError, AttributeError, sqlite3.Error):
        return {"systemMessage": "Dictator review tracking unavailable. Check the plugin data directory."}
