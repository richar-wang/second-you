"""Local user-only evidence for Second You. No network or model calls."""

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import TextIOWrapper
from pathlib import Path
from zipfile import BadZipFile, ZipFile

HOME = Path.home()
CODEX_HOME = (
    Path(os.environ.get("CODEX_HOME") or HOME / ".codex").expanduser().resolve()
)
STATE_NAME = "second-you"
DATA = CODEX_HOME / STATE_NAME
CODEX = DATA / "codex.sqlite3"
T3 = HOME / ".t3/userdata/statev2.sqlite"
SOURCES = frozenset({"codex", "claude", "antigravity", "t3", "chatgpt"})
EXCLUDE = re.compile(
    r"^(/[\w-]+(?:\s|$)|<|#{1,3}\s*(?:AGENTS|Instructions|Task|Environment|Context)|"
    r"delegated task node:|You are (?:an? |the |Codex)|This (?:is an app-generated|session is being continued)|"
    r"\[(?:request interrupted|pasted|image|attached)|(?:implement|execute) the following plan|"
    r"Assistant:|System:|Human:|(?:PS )?[A-Z]:\\|https?://\S+$)",
    re.IGNORECASE,
)
SECRET = re.compile(
    r"(?i)(?:\b(?:bearer|password|passphrase|api[_ -]?key|access[_ -]?token|secret|private key)"
    r"[\s:=]+[\"']?\S{6,}|(?:sk-|ghp_|github_pat_|xox[baprs]-|AKIA|AIza)[\w-]{12,}|"
    r"-----BEGIN .*PRIVATE KEY|[A-Za-z0-9_+/=-]{48,}|[\w.+-]+@[\w.-]+\.\w+|"
    r"(?:\d[ -]?){13,19}\b)"
)


def clean(raw):
    if not isinstance(raw, str):
        return ""
    s = raw.strip()
    if EXCLUDE.search(s) or SECRET.search(s):
        return ""
    # Exclude pasted artifacts, code fences and quoted conversations.
    s = re.split(
        r"(?m)^ *(?:\x60{3}|> |<\w+|---+$|\[Pasted |#{1,4} |This is an app-generated request|(?:user|assistant): )",
        s,
    )[0]
    if len(s) > 3000 or len(s.splitlines()) > 22 or s.count("{") > 2:
        return ""
    s = re.sub(r"https?://\S+|(?:[A-Za-z]:[\\/]|/Users/|/home/)\S+", "[path]", s)
    return s.strip()


def iso(ts):
    try:
        if isinstance(ts, str):
            dt = datetime.fromisoformat(ts)
            return dt.replace(tzinfo=dt.tzinfo or UTC).astimezone(UTC).isoformat()
        return datetime.fromtimestamp(ts / 1000, UTC).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def check_cache(path=None):
    folder = path or DATA
    if (
        folder.is_symlink()
        or folder.resolve() != folder.parent.resolve() / folder.name
        or any(
            (p / ".git").exists() for p in (folder.resolve(), *folder.resolve().parents)
        )
    ):
        raise ValueError(
            "Keep the history cache outside version control in a private, unlinked directory."
        )


def private_db(path):
    """Protect this skill's derived cache before SQLite writes any excerpts."""
    folder = path.parent
    check_cache(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.resolve() != folder.parent.resolve() / folder.name or path.is_symlink():
        raise PermissionError("Refusing a linked cache directory or database")
    if os.name == "posix":
        folder.chmod(0o700)
        if not path.exists():
            path.touch(mode=0o600, exist_ok=False)
        elif path.stat().st_mode & 0o077:
            # Keep old descriptors from observing new writes after an upgrade.
            if any(
                Path(str(path) + suffix).exists()
                for suffix in ("-journal", "-wal", "-shm")
            ):
                raise PermissionError(
                    "Retry cache migration when no other writer is active"
                )
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as pending:
                tmp = Path(pending.name)
            try:
                with (
                    closing(read_db(path)) as old,
                    closing(sqlite3.connect(tmp)) as fresh,
                ):
                    old.backup(fresh)
                path.chmod(0o600)
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
        path.chmod(0o600)
    return sqlite3.connect(path)


def read_db(path):
    if path.parent == DATA:
        check_cache()
        if path.is_symlink():
            raise ValueError("Refusing a linked history cache.")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


@dataclass(frozen=True)
class Profile:
    sources: frozenset[str] = frozenset()
    allow_drafts: bool = False
    example: str = ""
    preference: str = ""
    practice_completed: bool = field(default=False, compare=False)

    def __post_init__(self):
        if not self.sources <= SOURCES or type(self.allow_drafts) is not bool:
            raise ValueError("Invalid history or sharing selection.")
        for note in (self.example, self.preference):
            if not isinstance(note, str) or (
                note
                and (
                    len(note) > 1200
                    or len(note) < 2
                    or clean(note) != note
                    or PRIVATE.search(note)
                )
            ):
                raise ValueError("Use a short, non-sensitive example or preference.")

    def check_sharing(self):
        if self != require_drafts():
            raise RuntimeError(
                "Your settings changed. Restart with the current choices."
            )

    def save(self):
        with closing(private_db(DATA / "profile.sqlite3")) as db, db:
            db.execute("pragma secure_delete=on")
            db.execute("""create table if not exists profile (
                id integer primary key check(id=1), sources text not null,
                drafts integer not null, example text not null, preference text not null,
                practiced integer not null)""")
            db.execute(
                "insert or replace into profile values(1,?,?,?,?,?)",
                (
                    json.dumps(sorted(self.sources)),
                    self.allow_drafts,
                    self.example,
                    self.preference,
                    self.practice_completed,
                ),
            )


def profile():
    """A missing or unreadable choice must never opt a user into any history."""
    check_cache()
    path = DATA / "profile.sqlite3"
    if not path.exists() and not path.is_symlink():
        return None
    with closing(read_db(path)) as db:
        row = db.execute(
            "select sources,drafts,example,preference,practiced from profile where id=1"
        ).fetchone()
    if not row or row[1] not in (0, 1) or row[4] not in (0, 1):
        raise ValueError("Invalid profile. Run setup again.")
    names = json.loads(row[0])
    if not isinstance(names, list) or not all(isinstance(s, str) for s in names):
        raise ValueError("Invalid history selection.")
    return Profile(frozenset(names), bool(row[1]), row[2], row[3], bool(row[4]))


def mark_practiced():
    # A long model turn must never restore old permissions or overwrite a correction.
    with closing(private_db(DATA / "profile.sqlite3")) as db, db:
        db.execute("update profile set practiced=1 where id=1")


def enabled_sources():
    return (profile() or Profile()).sources


def require_drafts():
    saved = profile()
    if saved is None:
        raise RuntimeError(
            "Setup required. No history sources or sharing permissions configured."
        )
    if not saved.allow_drafts:
        raise RuntimeError(
            "Local-only setup. Enable drafts in setup before sending examples to Astra."
        )
    return saved


def records(path):
    with path.open("rb") as f:
        for line in short_lines(f, 1024 * 1024):
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    yield item
            except ValueError:
                continue


def short_lines(stream, limit):
    """Discard oversized transcript rows without buffering their attachments."""
    while line := stream.readline(limit + 1):
        if len(line) <= limit:
            yield line
            continue
        while line and not line.endswith(b"\n"):
            line = stream.readline(limit + 1)


def t3_rows():
    db = read_db(T3)
    try:
        for tid, ts, root, text in db.execute("""
            select m.thread_id,m.created_at,p.workspace_root,json_extract(m.payload_json,'$.text')
            from orchestration_v2_projection_messages m
            join orchestration_v2_projection_threads t using(thread_id)
            join projection_projects p using(project_id)
            where m.role='user' and json_extract(m.payload_json,'$.createdBy')='user'
            and t.deleted_at is null and p.deleted_at is null
            and m.updated_at=m.created_at
            and coalesce(json_array_length(m.payload_json,'$.attachments'),0)=0
        """):
            yield "t3", tid, ts, root, text
    finally:
        db.close()


def refresh_claude():
    # Supplement CLI history with typed turns retained only in full sessions.
    # Main session files only. Avoid pulling tool results into the index.
    db = private_db(DATA / "claude.sqlite3")
    db.executescript("""
        create table if not exists files(path text primary key, stamp integer);
        create table if not exists messages(path text,thread text,ts text,project text,text text);
        create index if not exists byfile on messages(path);
    """)
    from feedback import safe, short

    db.execute("pragma secure_delete=on")
    if db.execute("pragma user_version").fetchone()[0] != 4:
        # Older indexes may have orphaned rows for transcripts removed before
        # the upgrade. Discard all derived rows when invalidating file stamps.
        with db:
            db.execute("begin immediate")
            db.execute(
                "create table if not exists turns(path text, thread text, ts text, user text, answer text)"
            )
            db.execute("delete from messages")
            db.execute("delete from turns")
            db.execute("delete from files")
            db.execute("pragma user_version=4")
    old = dict(db.execute("select path,stamp from files"))
    for p in (HOME / ".claude/projects").glob("*/*.jsonl"):
        stamp = p.stat().st_mtime_ns
        if old.pop(str(p), None) == stamp:
            continue
        rows, turns = [], []
        with p.open("rb") as f:
            for line in short_lines(f, 100000):
                if b'"assistant"' not in line and b'"user"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or not isinstance(d.get("message"), dict):
                    continue
                if d.get("type") == "assistant" and turns and not d.get("isSidechain"):
                    blocks = d.get("message", {}).get("content", [])
                    if isinstance(blocks, list) and not all(
                        isinstance(b, dict) for b in blocks
                    ):
                        turns[-1][-1] = ""
                        continue
                    if isinstance(blocks, list) and any(
                        b.get("type") == "tool_use" for b in blocks
                    ):
                        turns[-1][-1] = ""
                    elif isinstance(blocks, list):
                        text = " ".join(
                            b["text"]
                            for b in blocks
                            if b.get("type") == "text"
                            and isinstance(b.get("text"), str)
                        )
                        if text:
                            turns[-1][-1] = short(safe(text), 1200)
                    continue
                if (
                    d.get("type") != "user"
                    or d.get("entrypoint") not in ("cli", None)
                    or d.get("turnOrigin") not in ("human", None)
                    or any(
                        d.get(k)
                        for k in [
                            "isSidechain",
                            "isMeta",
                            "isCompactSummary",
                            "toolUseResult",
                        ]
                    )
                ):
                    continue
                raw = d["message"].get("content")
                if isinstance(raw, list):
                    # Keep the boundary of an attachment but never index its contents.
                    if any(
                        isinstance(b, dict) and b.get("type") == "tool_result"
                        for b in raw
                    ):
                        continue
                    raw = (
                        "\n".join(
                            b.get("text", "") for b in raw if b.get("type") == "text"
                        )
                        if all(
                            isinstance(b, dict)
                            and b.get("type") == "text"
                            and isinstance(b.get("text"), str)
                            for b in raw
                        )
                        else ""
                    )
                if not isinstance(raw, str):
                    continue
                text = clean(raw)
                if text and not PRIVATE.search(text):
                    rows.append(
                        (
                            str(p),
                            d.get("sessionId", p.stem),
                            d.get("timestamp"),
                            d.get("cwd"),
                            text,
                        )
                    )
                turns.append([str(p), p.stem, d.get("timestamp") or "", safe(text), ""])
        with db:
            db.execute("delete from turns where path=?", (str(p),))
            db.executemany("insert into turns values(?,?,?,?,?)", turns)
            db.execute("delete from messages where path=?", (str(p),))
            db.executemany("insert into messages values(?,?,?,?,?)", rows)
            db.execute("insert or replace into files values(?,?)", (str(p), stamp))
    with db:
        for path in old:
            db.execute("delete from turns where path=?", (path,))
            db.execute("delete from messages where path=?", (path,))
            db.execute("delete from files where path=?", (path,))
    db.close()


def export_conversations(raw):
    """Decode the outer JSON array incrementally, including inside a ZIP."""
    chunk = 64 * 1024
    decoder = json.JSONDecoder()
    whitespace = re.compile(r"[ \r\n\t]*")
    invalid = "Invalid ChatGPT conversation list. Existing index unchanged."
    with TextIOWrapper(raw, encoding="utf-8-sig") as stream:
        buf, pos = "", 0

        def peek():
            nonlocal buf, pos
            while True:
                pos = whitespace.match(buf, pos).end()
                if pos < len(buf):
                    return buf[pos]
                buf, pos = stream.read(chunk), 0
                if not buf:
                    return ""

        if peek() != "[":
            raise ValueError(invalid)
        pos += 1
        if peek() != "]":
            while True:
                if peek() != "{":
                    raise ValueError(invalid)
                while True:
                    try:
                        chat, pos = decoder.raw_decode(buf, pos)
                        break
                    except json.JSONDecodeError as err:
                        # A chunk can end within a string, escape or literal.
                        # Don't keep reading past an already malformed value.
                        if err.pos + 8 < len(buf) and not err.msg.startswith(
                            "Unterminated string"
                        ):
                            raise
                        more = stream.read(max(chunk, len(buf) - pos))
                        if not more:
                            raise
                        buf, pos = buf[pos:] + more, 0
                        del more
                yield chat
                del chat
                separator = peek()
                if separator == "]":
                    break
                if separator != ",":
                    raise ValueError(invalid)
                pos += 1
        pos += 1
        if peek():
            raise ValueError(invalid)


def chatgpt_records(path):
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            for name in archive.namelist():
                if re.fullmatch(r"conversations(?:[-_]\d+)?\.json", Path(name).name):
                    with archive.open(name) as stream:
                        yield from export_conversations(stream)
    else:
        with path.open("rb") as stream:
            yield from export_conversations(stream)


def active_messages(chat):
    """Use the active branch only. Never combine sibling responses."""
    mapping = chat.get("mapping") or {}
    node_id = chat.get("current_node")
    path, seen = [], set()
    while node_id and node_id in mapping:
        if node_id in seen:
            raise ValueError("Invalid conversation branch")
        seen.add(node_id)
        node = mapping[node_id]
        path.append(node.get("message") or {})
        node_id = node.get("parent")
    if node_id:
        raise ValueError("Incomplete active conversation branch")
    return list(reversed(path))


def chatgpt_branch(messages):
    from feedback import safe, short

    turns = []
    for msg in messages:
        role = (msg.get("author") or {}).get("role")
        if role not in ("user", "assistant") or (msg.get("metadata") or {}).get(
            "is_visually_hidden_from_conversation"
        ):
            continue
        content = msg.get("content") or {}
        parts = content.get("parts") or []
        text = (
            " ".join(t for t in parts if isinstance(t, str))
            if content.get("content_type") == "text"
            else ""
        )
        if role == "user":
            stamp = msg.get("create_time")
            turns.append([iso(stamp * 1000) if stamp else "", safe(clean(text)), ""])
        elif (
            turns
            and msg.get("recipient", "all") == "all"
            and msg.get("channel") in (None, "final")
        ):
            turns[-1][-1] = short(safe(text), 1200)
    return turns


def index_chat(db, chat, include_replies):
    thread = chat.get("conversation_id") or chat.get("id")
    if not thread:
        return
    messages = active_messages(chat)
    if messages and include_replies:
        db.executemany(
            "insert into turns values(?,?,?,?)",
            ((thread, *t) for t in chatgpt_branch(messages)),
        )
    if not messages:
        # Only use legacy flat exports when there is no branch ambiguity.
        nodes = (chat.get("mapping") or {}).values()
        if any(n.get("parent") or n.get("children") for n in nodes):
            return
        messages = [node.get("message") or {} for node in nodes]
    for msg in messages:
        if (msg.get("author") or {}).get("role") != "user" or (
            msg.get("metadata") or {}
        ).get("is_visually_hidden_from_conversation"):
            continue
        content = msg.get("content") or {}
        if content.get("content_type") not in ("text", "multimodal_text"):
            continue
        text = clean(
            "\n".join(s for s in content.get("parts", []) if isinstance(s, str))
        )
        if text and not PRIVATE.search(text):
            ts = msg.get("create_time") or chat.get("create_time")
            db.execute(
                "insert into messages values(?,?,?,?)",
                (thread, iso(ts * 1000) if ts else "", "", text),
            )


def import_chatgpt(path, include_replies=False):
    """Stream into one transaction. Any failure restores the previous index."""
    with closing(private_db(DATA / "chatgpt.sqlite3")) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute(
            "create table if not exists messages(thread text,ts text,project text,text text)"
        )
        db.execute(
            "create table if not exists turns(thread text,ts text,user text,answer text)"
        )
        db.execute("begin immediate")
        db.execute("delete from messages")
        db.execute("delete from turns")
        for chat in chatgpt_records(path):
            index_chat(db, chat, include_replies)
            del chat
        if db.execute("select 1 from messages limit 1").fetchone() is None:
            raise ValueError(
                "No usable ChatGPT messages found. Existing index unchanged."
            )


def current_codex_index(db):
    # Pre-onboarding indexes could include T3-originated sessions. Rebuild first.
    return db.execute("pragma user_version").fetchone()[0] == 1


def load_rows(*, failed=None):
    check_cache()
    enabled = enabled_sources()
    sources = {}
    for label, path in [
        ("Claude", HOME / ".claude/history.jsonl"),
        ("Antigravity", HOME / ".gemini/antigravity-cli/history.jsonl"),
    ]:
        if label.lower() in enabled and path.exists():
            sources[label] = [
                (
                    label,
                    d.get("sessionId")
                    or d.get("conversationId")
                    or str(d["timestamp"]),
                    iso(d["timestamp"]),
                    d.get("project") or d.get("workspace"),
                    d.get("display"),
                )
                for d in records(path)
                if not d.get("type")
                and d.get("timestamp")
                and iso(d["timestamp"])
                and not d.get("pastedContents")
            ]
    if "t3" in enabled and T3.exists():
        try:
            sources["T3"] = list(t3_rows())
        except sqlite3.Error as err:
            if failed is not None:
                failed.append("t3")
            print(f"T3 unavailable: {type(err).__name__}", file=sys.stderr)
    for label, path in [
        ("Claude", DATA / "claude.sqlite3"),
        ("Codex", CODEX),
        ("ChatGPT", DATA / "chatgpt.sqlite3"),
    ]:
        if label.lower() in enabled and path.exists():
            db = read_db(path)
            try:
                if label == "Codex" and not current_codex_index(db):
                    continue
                sources.setdefault(label, []).extend(
                    (label, *r)
                    for r in db.execute("select thread,ts,project,text from messages")
                )
            finally:
                db.close()
    return sources


OPINION = re.compile(
    r"\b(?:i (?:think|feel|like|hate|love|prefer|mean|want|would|don't|dont|just|actually)|"
    r"we (?:should|could|need)|why (?:would|are|is|do)|what if|my (?:issue|point|problem|concern)|"
    r"makes? sense|instead|rather|doesn't|looks?|seems?|but|honestly|actually)\b",
    re.IGNORECASE,
)
PRIVATE = re.compile(
    r"\b(?:girlfriend|boyfriend|my (?:wife|husband|family|mom|dad)|therap\w+|suicid\w*|"
    r"diagnos\w*|medication|password|secret|token|credentials?|private key|api[ _-]?key)\b",
    re.IGNORECASE,
)


def words(s):
    return set(re.findall(r"[^\W_]{2,}", s.lower()))


def collect(sources):
    unique = {}
    # Identical text can occur in native and wrapper logs, or in forked threads.
    for rows in sources.values():
        for label, tid, ts, root, raw in rows:
            body = clean(raw)
            if len(body) < 12 or len(words(body)) < 3 or PRIVATE.search(body):
                continue
            key = " ".join(body.lower().split())
            if key in unique:
                continue
            unique[key] = (label, str(tid), ts or "", root or "", body)
    return sorted(unique.values(), key=lambda x: x[2])


def select(rows, project, terms, aliases):
    # Many projects share the same home-directory working directory.
    # Weight explicit project references over directory and topic inference.
    path = Path(project).resolve()
    target = path != HOME and path != Path(path.anchor)
    names = [s for s in ([path.name] if target else []) + aliases if s.strip()]
    patterns = []
    for name in names:
        parts = re.findall(r"\w+", name.lower().replace("_", " "))
        if parts:
            patterns.append(
                re.compile(
                    r"(?<!\w)" + r"[\W_]*".join(map(re.escape, parts)) + r"(?!\w)"
                )
            )
    cues = words(" ".join(terms + names))
    # Retain only matches, not a second copy of each message's entire vocabulary.
    tokens = [words(x[4]) & cues for x in rows]
    freq = Counter(w for ws in tokens for w in ws)
    direct, local, related, voice = {}, {}, {}, {}
    neighbors = {}
    for i, (source, tid, ts, root, body) in enumerate(rows):
        key = (source, tid)
        if any(p.search(body.lower()) for p in patterns):
            direct[i] = 2
            neighbors[key] = ts
        elif target and root and (Path(root) == path or path in Path(root).parents):
            direct[i] = 1
        elif key in neighbors and ts[:10] == neighbors[key][:10]:
            local[i] = 1
        score = sum(
            math.log((1 + len(rows)) / (freq[t] + 1)) + 0.1 for t in sorted(tokens[i])
        )
        editorial = int(bool(OPINION.search(body)))
        if score:
            related[i] = score + 2 * editorial
        if (
            55 <= len(body) <= 650
            and len(body.splitlines()) <= 5
            and "[path]" not in body
            and not re.search(
                r"(?i)\b(?:second.you|autocomplete|system prompt|roleplay)\b", body
            )
        ):
            voice[i] = editorial * 2 + int(len(body) >= 120)
    seen = set()

    def take(scores, limit, cap, width):
        result, counts = [], Counter()
        for i in sorted(scores, key=lambda j: (scores[j], j), reverse=True):
            source, tid, ts, _root, body = rows[i]
            if i in seen or counts[source, tid] >= cap:
                continue
            seen.add(i)
            counts[source, tid] += 1
            result.append([ts[:10], body if len(body) <= width else body[:width] + "…"])
            if len(result) >= limit:
                break
        return result

    result = {
        "project_mentions_or_folder": take(direct, 12, 6, 800),
        "nearby_same_day_context": take(local, 5, 3, 500),
        "related_terms": take(related, 10, 3, 600),
    }
    # Spread writing samples over time, with extra weight on the latest quarter.
    result["voice_only"] = []
    for quarter in reversed(range(4)):
        sample = {i: s for i, s in voice.items() if i * 4 // len(rows) == quarter}
        result["voice_only"].extend(take(sample, 4 if quarter == 3 else 2, 1, 650))
    if rows and not any(result.values()):
        result["voice_only"] = take(dict.fromkeys(range(len(rows)), 1), 3, 1, 220)
    return result


def refresh():
    import harvest_codex

    check_cache()
    enabled = enabled_sources()
    failed = []
    for name, fn in (("claude", refresh_claude), ("codex", harvest_codex.harvest)):
        if name not in enabled:
            continue
        try:
            fn()
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            failed.append(name)
            print(
                f"Could not refresh {fn.__name__} ({type(exc).__name__}). Using any previous index.",
                file=sys.stderr,
            )
    return failed


def evidence(project, focus, *, refresh_indexes=True):
    from feedback import examples, retrieve

    if (
        project.resolve() == DATA.resolve()
        or project.resolve() in DATA.resolve().parents
        or DATA.resolve() in project.resolve().parents
    ):
        raise ValueError("Choose a project separate from the private history cache.")
    if refresh_indexes:
        refresh()
    saved = profile() or Profile()
    rows = collect(load_rows())
    if not (rows or saved.example or saved.preference):
        raise RuntimeError(
            "No usable local history yet. Selected sources refresh on the next review."
            if saved.sources
            else "No usable local history. No sources selected."
        )
    terms = sorted(
        words(focus)
        - {"the", "with", "and", "this", "from", "what", "review", "project", "for"}
    )
    data = select(rows, project, terms, [])
    # Project-specific earlier requests give related episodes more context.
    query = (
        project.name.replace("-", " ")
        + " "
        + focus
        + " "
        + " ".join(s for _, s in data["project_mentions_or_folder"][:3])
    )
    data["edits"] = retrieve(examples(), query)
    data["eligible_count"] = len(rows)
    if saved.example:
        data["user_writing_example"] = saved.example
    if saved.preference:
        data["user_review_preference"] = saved.preference
    return data


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument(
        "--alias",
        action="append",
        default=[],
        help="Project name or distinctive shorthand",
    )
    ap.add_argument(
        "--terms", nargs="*", default=[], help="Distinctive subject or review terms"
    )
    ap.add_argument("--stats", action="store_true", help="Omit excerpts")
    ap.add_argument(
        "--refresh",
        action="store_true",
        help="Re-index local Codex and Claude Code sessions",
    )
    ap.add_argument(
        "--import-chatgpt",
        type=Path,
        help="Replace the optional ChatGPT index from an export ZIP or conversations.json",
    )
    ap.add_argument(
        "--include-replies",
        action="store_true",
        help="Include visible ChatGPT answer excerpts for paired evaluation and revision examples",
    )
    args = ap.parse_args()
    if args.include_replies and not args.import_chatgpt:
        ap.error("--include-replies requires --import-chatgpt")
    if args.import_chatgpt:
        try:
            import_chatgpt(args.import_chatgpt, args.include_replies)
        except (
            BadZipFile,
            AttributeError,
            TypeError,
            KeyError,
            json.JSONDecodeError,
            RuntimeError,
        ):
            ap.error(
                "Invalid ChatGPT export. Choose a readable ZIP or conversations JSON file. Existing index unchanged."
            )
    if args.refresh:
        refresh()
    sources = load_rows()
    rows = collect(sources)
    report = {
        "available_rows": {k: len(v) for k, v in sources.items()},
        "unique_eligible": len(rows),
        "date_range": [rows[0][2][:10], rows[-1][2][:10]] if rows else [],
    }
    if not args.stats:
        report.update(select(rows, args.project, args.terms, args.alias))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(f"History update stopped. {exc}")
