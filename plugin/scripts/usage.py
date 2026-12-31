"""Per-user worker receipts. Never store prompts, file contents or replies."""
import os
import sqlite3
import re
from contextlib import contextmanager
from pathlib import Path
import time


def config_folder():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def project_folder(*candidates):
    """First usable folder. The desktop app can name a temporary spare that is already gone."""
    spares = (config_folder() / "spares").resolve()
    for path in filter(None, candidates):
        folder = Path(path).resolve()
        if folder.is_dir() and spares not in (folder, *folder.parents):
            return folder
    return None


def one_shot():
    """Print and SDK sessions stop their workers when the turn ends, so a background wait is unsafe."""
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk")


@contextmanager
def database():
    folder = config_folder() / "plugins/data/dictator-skills-dir"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / "usage.sqlite"
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    db = sqlite3.connect(path, timeout=2)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, project TEXT, worker TEXT, mode TEXT, started REAL,
                status TEXT, seconds REAL, input INTEGER, output INTEGER, note TEXT)""")
            db.execute("CREATE TABLE IF NOT EXISTS review_pause (worker TEXT PRIMARY KEY, until REAL)")
            # Separate from runs because servers from before 2.3 insert rows there by position.
            db.execute("CREATE TABLE IF NOT EXISTS live (id TEXT PRIMARY KEY, pid INTEGER)")
            yield db
    finally:
        db.close()


def quota_delay(error):
    """Recognize the CLI's quota diagnostic, never free-form worker replies."""
    if not re.match(r"(?i)^(?:error: )?individual quota reached\b", error.strip()):
        return 0
    match = re.search(r"(?i)resets in\s+(?:(\d{1,3})h)?(?:(\d{1,2})m)?(?:(\d{1,2})s)?", error)
    if match:
        h, m, s = map(int, match.groups("0"))
        return min(86400, max(1, h*3600 + m*60 + s)) if any((h,m,s)) else 900
    return 900


def review_paused():
    try:
        with database() as db:
            row = db.execute("SELECT until FROM review_pause WHERE worker='antigravity'").fetchone()
            return bool(row and row[0] > time.time())
    except (sqlite3.Error, OSError):
        return False


def record(job, root):
    data = job.details
    tokens = data.get("tokens", {})
    error = data.get("error", "").lower()
    note = ""
    delay = quota_delay(error) if job.provider == "antigravity" and job.status == "failed" else 0
    if delay:
        note = "quota reached"
    elif "empty response" in error:
        note = "empty response"
    elif "login" in error or "signed in" in error:
        note = "check login"
    elif "warning" in data:
        note = "check denials"
    elif error:
        note = "CLI error"
    try:
        with database() as db:
            if delay:
                db.execute("INSERT OR REPLACE INTO review_pause VALUES (?,?)",
                           (job.provider, time.time() + delay))
            elif job.provider == "antigravity" and job.status == "completed":
                db.execute("DELETE FROM review_pause WHERE worker=?", (job.provider,))
            db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (job.id, str(root), job.provider, job.mode, job.wall_start, job.status,
                        job.view()["seconds"], tokens.get("input_tokens"), tokens.get("output_tokens"), note))
            db.execute("DELETE FROM runs WHERE started < ?", (time.time()-90*86400,))
            db.execute("INSERT OR REPLACE INTO live VALUES (?,?)", (job.id, os.getpid()))
            db.execute("DELETE FROM live WHERE id NOT IN (SELECT id FROM runs)")
    except (OSError, sqlite3.Error):
        data["logging_error"] = "Cannot save the usage receipt."


def progress(ids):
    """Job receipts by id. "live" says whether the server that owns the job is still up."""
    with database() as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT runs.id, worker, mode, status, seconds, pid FROM runs JOIN live USING (id) "
                          "WHERE runs.id IN (" + ",".join("?" * len(ids)) + ")", list(ids))
        jobs = {row["id"]: dict(row) for row in rows}
    for job in jobs.values():
        try:
            os.kill(job["pid"], 0)
            job["live"] = True
        except ProcessLookupError:
            job["live"] = False
        except PermissionError:
            job["live"] = True
    return jobs


def dashboard(root, days=7, all_projects=False):
    if type(days) != int or not 1 <= days <= 90 or type(all_projects) != bool:
        raise ValueError("Choose 1–90 days and a boolean all_projects flag.")
    where = " WHERE started >= ?"
    params = [time.time()-days*86400]
    if not all_projects:
        where += " AND project=?"
        params.append(str(root))
    with database() as db:
        db.row_factory = sqlite3.Row
        counts = db.execute("""SELECT worker, mode, status, count(*) AS jobs, round(sum(seconds),1) AS seconds,
            count(input) AS metered_jobs, sum(input) AS input_tokens, sum(output) AS output_tokens
            FROM runs""" + where + " GROUP BY worker,mode,status ORDER BY worker,mode,status", params)
        totals = [dict(row) for row in counts]
        recent = db.execute("""SELECT datetime(started,'unixepoch','localtime') AS local_time, id,
            project, worker, mode, status, seconds, input, output, note FROM runs""" + where +
            " ORDER BY started DESC LIMIT 20", params)
        rows = [dict(row) for row in recent]
    for row in rows:
        row["project"] = Path(row["project"]).name
    return {"days": days, "totals": totals, "recent": rows,
            "note": "CLI-reported tokens only. Null means unknown. Running entries can be stale after a crash. No account quota or cost estimate."}


def render(data):
    """Compact terminal dashboard, usable without a model request."""
    def cell(value):
        if value is None:
            return "—"
        return "".join(c for c in str(value) if c.isprintable())

    def table(rows, fields):
        cells = [list(fields.values())] + [[cell(row[k]) for k in fields] for row in rows]
        widths = [max(map(len, column)) for column in zip(*cells)]
        return "\n".join("  ".join(v.ljust(w) for v, w in zip(row, widths)).rstrip() for row in cells)

    title = f"Dictator · last {data['days']} days · all projects"
    if not data["totals"]:
        return title + "\nNo recorded worker jobs yet."
    totals = table(data["totals"], dict(worker="Worker", mode="Task", status="Outcome", jobs="Jobs",
                   metered_jobs="Metered", seconds="Seconds", input_tokens="Input", output_tokens="Output"))
    recent = table(data["recent"], dict(local_time="Started", project="Project", worker="Worker",
                   mode="Task", status="Outcome", seconds="Sec", input="In", output="Out", note="Note"))
    return "\n\n".join((title, totals, recent, data["note"]))
