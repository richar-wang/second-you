"""Rebuild the private Codex index using only local user events. Python 3.11+."""

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import history

HOME = Path.home() / ".codex"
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
    text = text.strip()
    if SYNTHETIC.search(text):
        return ""
    text = ATTACHED.sub("", text).strip()
    if SYNTHETIC.search(text) or SENSITIVE.search(text):
        return ""
    return text


def utc(ts):
    if isinstance(ts, str):
        dt = datetime.fromisoformat(ts)
    else:
        dt = datetime.fromtimestamp(ts / 1000 if ts > 10**11 else ts, UTC)
    return dt.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def source(home, pattern):
    # Fail before replacing the last usable index on an unsupported schema.
    path = max(home.glob(pattern), key=lambda p: int(p.stem.rsplit("_", 1)[1]))
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def records(path, counts):
    with path.open("rb") as stream:
        for line in stream:
            try:
                yield json.loads(line)
            except (ValueError, UnicodeError):
                counts["invalid_records"] += 1


def harvest(home=HOME, output=OUTPUT):
    counts = Counter()
    if not any(home.glob("state_[0-9]*.sqlite")):
        return {"messages": 0, "status": "No local Codex state"}
    with source(home, "state_[0-9]*.sqlite") as db:
        projects = dict(
            db.execute("""
            SELECT id,cwd FROM threads
            WHERE source IN ('cli','vscode','desktop')
              AND coalesce(thread_source,'user') = 'user'
              AND agent_path IS NULL AND agent_role IS NULL
              AND id NOT IN (SELECT child_thread_id FROM thread_spawn_edges)
        """)
        )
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
        rows.append((thread, utc(ts), cwd, body))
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
    for folder in ("sessions", "archived_sessions"):
        for path in (home / folder).rglob("rollout-*.jsonl"):
            thread = path.stem[-36:]
            if thread not in projects or thread in paginated:
                continue
            for event in records(path, counts):
                if event.get("type") != "event_msg":
                    continue
                data = event["payload"]
                if data.get("type") == "user_message":
                    add(thread, event["timestamp"], data["message"], folder)

    history = home / "history.jsonl"
    if history.is_file():
        for item in records(history, counts):
            thread = item.get("session_id")
            if thread in projects:
                add(thread, item["ts"], item["text"], "cli_history")

    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(output)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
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
    print(json.dumps(harvest(), sort_keys=True))
