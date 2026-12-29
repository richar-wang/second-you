"""Rebuild the private Codex index using only local user events. Python 3.11+."""

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime

import history

HOME = history.CODEX_HOME
OUTPUT = history.CODEX

# Some T3 notifications and imported transcripts appear as user messages.
SYNTHETIC = re.compile(
    r"^(?:Delegated task (?:node:|completed\b)|This session is being continued from "
    r"|This is an app-generated request|\[Request interrupted|# AGENTS\.md instructions"
    r"|Base directory for this skill:|<(?:(?:local-)?command-|bash-|task-notification"
    r"|turn_aborted|subagent_notification|system-reminder|environment_context|permissions "
    r"|developer|guardian_|user_instructions|INSTRUCTIONS|t3_code))",
    re.IGNORECASE,
)
ATTACHED = re.compile(
    r"<(t3_context|pasted_content|environment_context|system-reminder|attachments|"
    r"task-notification|subagent_notification)\b[^>]*>.*?(?:</\1>|\Z)",
    re.DOTALL | re.IGNORECASE,
)
# Omit suspect rows altogether. This is a heuristic, not a guarantee of anonymity.
SENSITIVE = re.compile(
    r"(?i)\b(?:password|passphrase|passcode|secret|credentials?|api[-_ ]?key|access[-_ ]?token"
    r"|auth[-_ ]?token|refresh[-_ ]?token|bearer|private[-_ ]?key|cookie|authorization)\b"
    r"|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|eyJ)[a-z0-9._-]{12,}"
    r"|[a-z0-9_+/=-]{32,}|https?://\S+:[^/\s]+@"
    r"|\b(?:token|signature|sig|key|auth)\s*[:=]\s*\S+|^\S{12,}$"
)


def clean(text):
    if not isinstance(text, str):
        return ""
    text = text.strip()
    if SYNTHETIC.search(text):
        return ""
    text = ATTACHED.sub("", text).strip()
    if SYNTHETIC.search(text) or SENSITIVE.search(text):
        return ""
    text = history.clean(text)
    return "" if history.PRIVATE.search(text) else text


def utc(ts):
    if isinstance(ts, str):
        dt = datetime.fromisoformat(ts)
    else:
        dt = datetime.fromtimestamp(ts / 1000 if ts > 10**11 else ts, UTC)
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def source(home, pattern):
    # Fail before replacing the last usable index on an unsupported schema.
    paths = [p for p in home.glob(pattern) if p.stem.rsplit("_", 1)[-1].isdigit()]
    if not paths:
        raise ValueError("Missing local Codex database")
    path = max(paths, key=lambda p: int(p.stem.rsplit("_", 1)[1]))
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def records(path, counts):
    with path.open("rb") as stream:
        for line in history.short_lines(stream, 1024 * 1024):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    yield obj
            except (ValueError, UnicodeError):
                counts["invalid_records"] += 1


def rollouts(home):
    for folder in ("sessions", "archived_sessions"):
        for path in (home / folder).rglob("rollout-*.jsonl"):
            yield path.stem[-36:], path, folder


def projects_for(home, native_only=False):
    """Select human sessions, including clients that predate projected history."""
    if any(home.glob("state_[0-9]*.sqlite")):
        with source(home, "state_[0-9]*.sqlite") as db:
            cols = {r[1] for r in db.execute("pragma table_info(threads)")}
            filters = ["source IN ('cli','vscode','desktop')"]
            if "thread_source" in cols:
                filters.append("coalesce(thread_source,'user') = 'user'")
            for name in ["agent_path", "agent_role"]:
                if name in cols:
                    filters.append(name + " IS NULL")
            if native_only and "originator" in cols:
                filters.append("coalesce(originator,'') NOT LIKE '%t3%'")
            if db.execute("pragma table_info(thread_spawn_edges)").fetchall():
                filters.append(
                    "id NOT IN (SELECT child_thread_id FROM thread_spawn_edges)"
                )
            return dict(
                db.execute("SELECT id,cwd FROM threads WHERE " + " AND ".join(filters))
            )
    projects = {}
    for tid, path, _ in rollouts(home):
        first = next(records(path, Counter()), {})
        meta = first.get("payload") or {}
        if (
            first.get("type") == "session_meta"
            and meta.get("id") == tid
            and meta.get("source") in ("cli", "desktop", "vscode")
            and meta.get("thread_source") in (None, "user")
            and not meta.get("agent_path")
            and not meta.get("agent_role")
            and (not native_only or "t3" not in str(meta.get("originator")).lower())
        ):
            projects[tid] = meta.get("cwd", "")
    return projects


def harvest(home=HOME, output=OUTPUT):
    counts = Counter()
    # T3-originated sessions have their own opt-in reader.
    projects = projects_for(home, native_only=True)
    rows, seen = [], set()

    def add(thread, ts, message, origin):
        body = clean(message)
        if not body:
            counts["filtered"] += 1
            return
        key = (thread, body)
        if key in seen:
            counts["duplicates"] += 1
            return
        seen.add(key)
        cwd = (projects[thread] or "").removeprefix("\\\\?\\")
        try:
            stamp = utc(ts)
        except (ValueError, TypeError, OverflowError, OSError):
            counts["invalid_records"] += 1
            return
        rows.append((thread, stamp, cwd, body))
        counts[origin] += 1

    paginated = set()
    if any(home.glob("thread_history_[0-9]*.sqlite")):
        with source(home, "thread_history_[0-9]*.sqlite") as db:
            for thread, ts, raw in db.execute("""
            SELECT thread_id,created_at_ms,item_json FROM thread_items
            WHERE item_type='userMessage' ORDER BY created_at_ms
        """):
                if thread not in projects:
                    continue
                paginated.add(thread)
                item = json.loads(raw)
                text = "\n".join(
                    part["text"] for part in item["content"] if part["type"] == "text"
                )
                add(thread, ts, text, "sqlite")

    # Avoid reading large tool transcripts for threads with a user projection.
    for thread, path, folder in rollouts(home):
        if thread not in projects or thread in paginated:
            continue
        for event in records(path, counts):
            if event.get("type") != "event_msg":
                continue
            data = event.get("payload") or {}
            if data.get("type") == "user_message":
                add(thread, event.get("timestamp"), data.get("message"), folder)

    log = home / "history.jsonl"
    if log.is_file():
        for item in records(log, counts):
            thread = item.get("session_id")
            if thread in projects:
                add(thread, item["ts"], item["text"], "cli_history")

    with closing(history.private_db(output)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("PRAGMA user_version=1")
        db.execute(
            "CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, thread TEXT, ts TEXT, project TEXT, text TEXT)"
        )
        db.execute("DELETE FROM messages")
        db.executemany(
            "INSERT INTO messages(thread,ts,project,text) VALUES(?,?,?,?)",
            sorted(rows, key=lambda r: r[1]),
        )
        for column in ("thread", "ts", "project"):
            db.execute(f"CREATE INDEX IF NOT EXISTS idx_{column} ON messages({column})")
    counts.update(
        messages=len(rows),
        threads=len({row[0] for row in rows}),
        eligible_threads=len(projects),
        projects=len({row[2] for row in rows}),
    )
    return dict(counts)


if __name__ == "__main__":
    if "codex" not in history.enabled_sources():
        raise SystemExit("Choose Codex as a history source in setup first.")
    print(json.dumps(harvest(), sort_keys=True))
