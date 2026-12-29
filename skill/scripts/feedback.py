"""Recover dated response -> critique -> revision chains from local transcripts."""

import json
import math
import re
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import history as h

REACTION = re.compile(
    r"\b(?:but|instead|rather|still|again|actually|too|also|looks?|prefer|wrong|doesn.t|"
    r"miss(?:ed|ing)|better|worse|should|why|don.t|isn.t|can we|would|change|"
    r"remove|replace|add|fix|keep|move|like|think|feel|want|revise|issue|need)\b",
    re.IGNORECASE,
)
APPROVE = re.compile(
    r"^(?:(?:ok|okay|yeah|yes|yep)[,.! ]+)?(?:looks good|perfect|approved|love it|"
    r"i (?:really )?(?:like|love) it|great|awesome|this works|much better|good)(?:[.! ]*$|[.!]\s+)",
    re.IGNORECASE,
)
STOP = {
    "the",
    "to",
    "on",
    "of",
    "it",
    "and",
    "is",
    "so",
    "i",
    "a",
    "in",
    "me",
    "we",
    "can",
    "that",
    "you",
    "for",
    "this",
    "be",
    "my",
    "as",
    "what",
    "how",
    "at",
    "are",
    "like",
    "have",
    "need",
    "there",
    "would",
    "an",
    "or",
    "if",
    "its",
    "do",
    "ok",
    "think",
    "should",
    "but",
    "just",
    "want",
    "with",
    "was",
    "from",
    "about",
    "all",
    "some",
}


@dataclass
class Turn:
    thread: str
    ts: str
    user: str
    answer: str
    files: str = ""


def safe(s):
    if not isinstance(s, str) or h.SECRET.search(s) or h.PRIVATE.search(s):
        return ""
    s = re.sub(r"\x60{3}.*?(?:\x60{3}|\Z)", "[code]", s, flags=re.DOTALL)
    s = re.sub(r"https?://\S+|(?:[A-Za-z]:[\\/]|/Users/|/home/)\S+", "[path]", s)
    return " ".join(s.split())


def short(s, n):
    return s if len(s) <= n else s[: n * 3 // 4] + " … " + s[-n // 4 :]


def t3_turns():
    if not h.T3.exists():
        return
    with closing(h.read_db(h.T3)) as db:
        files = defaultdict(list)
        for (
            run,
            raw,
        ) in db.execute("""select run_id,payload_json from orchestration_v2_projection_checkpoints
                                      where status='ready' and run_id is not null"""):
            for f in json.loads(raw).get("files", []):
                path = Path(f.get("path", ""))
                if path.suffix.lower() in (
                    ".py",
                    ".js",
                    ".ts",
                    ".tsx",
                    ".css",
                    ".html",
                    ".rs",
                    ".md",
                    ".xlsx",
                    ".pptx",
                    ".json",
                    ".go",
                    ".docx",
                    ".pdf",
                ):
                    files[run].append(path.name)
        # Include boundary markers for interrupted runs and in-flight user steering.
        sql = """
        select m.thread_id, m.created_at,m.role,m.run_id,m.updated_at,m.payload_json,
               r.status,r.completed_at,json_extract(r.payload_json,'$.userMessageId')
        from orchestration_v2_projection_messages m
        join orchestration_v2_projection_threads t using(thread_id)
        join projection_projects p using(project_id)
        left join orchestration_v2_projection_runs r on m.run_id=r.run_id
        where m.role in ('user','assistant')
          and t.deleted_at is null and p.deleted_at is null and m.thread_id in
          (select thread_id from orchestration_v2_projection_messages where role='user'
           and json_extract(payload_json,'$.createdBy')='user')
        order by m.thread_id,m.created_at,m.rowid"""
        turns = []
        active = None
        for tid, ts, role, rid, updated, raw, status, done, mid in db.execute(sql):
            msg = json.loads(raw)
            if role == "user":
                human = msg.get("createdBy") == "user" and not msg.get("attachments")
                body = h.clean(msg.get("text")) if human else ""
                if h.PRIVATE.search(body) or updated != ts:
                    body = ""
                turn = Turn("t3:" + tid, ts, body, "")
                turns.append((turn, done))
                active = (
                    rid
                    if status == "completed" and mid == msg["id"] and human
                    else None
                )
            elif (
                role == "assistant"
                and turns
                and rid
                and rid == active
                and turns[-1][0].thread == "t3:" + tid
                and done
                and updated <= done
                and not msg.get("streaming")
            ):
                turns[-1][0].answer = safe(msg.get("text"))
                turns[-1][0].files = safe(", ".join(dict.fromkeys(files[rid]))[:160])
        for j, (t, done) in enumerate(turns):
            if (
                j + 1 < len(turns)
                and t.thread == turns[j + 1][0].thread
                and (not done or done >= turns[j + 1][0].ts)
            ):
                t.answer = ""
            yield t


def codex_turns():
    """Only visible final messages from native human sessions."""
    import harvest_codex as hc

    if not h.CODEX.exists():
        return
    with closing(h.read_db(h.CODEX)) as index:
        if not h.current_codex_index(index):
            return
        accepted = set(index.execute("select thread,ts from messages"))
    native = hc.projects_for(hc.HOME, native_only=True)
    projected = set()
    if any(hc.HOME.glob("thread_history_[0-9]*.sqlite")):
        for turn in projected_turns(hc, native, accepted):
            projected.add(turn.thread.split(":", 1)[1])
            yield turn
    for tid, path, _ in hc.rollouts(hc.HOME):
        if tid not in native or tid in projected:
            continue
        turn = None
        for event in hc.records(path, Counter()):
            data = event.get("payload") or {}
            if not isinstance(data, dict):
                continue
            if event.get("type") == "event_msg" and data.get("type") == "user_message":
                if turn:
                    yield turn
                stamp = hc.utc(event["timestamp"])
                body = hc.clean(data.get("message")) if (tid, stamp) in accepted else ""
                turn = Turn("codex:" + tid, stamp, body, "")
            elif turn and data.get("phase") == "final_answer":
                if (
                    event.get("type") == "event_msg"
                    and data.get("type") == "agent_message"
                ):
                    turn.answer = safe(data.get("message"))
                elif (
                    event.get("type") == "response_item"
                    and data.get("type") == "message"
                    and data.get("role") == "assistant"
                ):
                    turn.answer = safe(
                        " ".join(
                            part.get("text", "")
                            for part in data.get("content", [])
                            if part.get("type") == "output_text"
                        )
                    )
        if turn:
            yield turn


def projected_turns(hc, native, accepted):
    with hc.source(hc.HOME, "thread_history_[0-9]*.sqlite") as db:
        pending = None
        for (
            tid,
            rid,
            ms,
            raw,
        ) in db.execute("""select thread_id,turn_id,created_at_ms,item_json
            from thread_items where item_type in ('userMessage','agentMessage')
            order by thread_id,rollout_ordinal"""):
            if tid not in native:
                continue
            d = json.loads(raw)
            if d["type"] == "userMessage":
                if pending:
                    yield pending
                ts = hc.utc(ms)
                body = h.clean(
                    hc.clean(
                        "\n".join(
                            x["text"] for x in d["content"] if x["type"] == "text"
                        )
                    )
                )
                if (tid, ts) not in accepted or h.PRIVATE.search(body):
                    body = ""
                pending = Turn("codex:" + tid, ts, body, "")
                run = rid
            elif (
                pending
                and pending.thread == "codex:" + tid
                and rid == run
                and d.get("phase") == "final_answer"
            ):
                pending.answer = safe(d["text"])
        if pending:
            yield pending


def claude_turns():
    path = h.DATA / "claude.sqlite3"
    if path.exists():
        with closing(h.read_db(path)) as db:
            for tid, ts, body, answer in db.execute(
                "select thread,ts,user,answer from turns order by thread,rowid"
            ):
                yield Turn("claude:" + tid, ts, body, answer)


def chatgpt_turns():
    path = h.DATA / "chatgpt.sqlite3"
    if path.exists():
        with closing(h.read_db(path)) as db:
            if db.execute(
                "select 1 from sqlite_master where type='table' and name='turns'"
            ).fetchone():
                for tid, ts, body, answer in db.execute(
                    "select thread,ts,user,answer from turns order by thread,rowid"
                ):
                    yield Turn("chatgpt:" + tid, ts, body, answer)


def antigravity_turns():
    """Join only explicit CLI inputs to final visible responses in the same session."""
    root = h.HOME / ".gemini/antigravity-cli"
    log = root / "history.jsonl"
    if not log.is_file():
        return
    by_id = defaultdict(list)
    for item in h.records(log):
        tid = item.get("conversationId")
        if (
            isinstance(tid, str)
            and re.fullmatch(r"[\w-]{1,80}", tid)
            and not item.get("type")
            and item.get("display")
            and item.get("timestamp")
        ):
            by_id[tid].append(item)
    for tid, entries in by_id.items():
        path = root / "brain" / tid / ".system_generated/logs/transcript.jsonl"
        if not path.is_file():
            continue
        turns, pos = [], 0
        for msg in h.records(path):
            if msg.get("source") == "USER_EXPLICIT" and msg.get("type") == "USER_INPUT":
                # Transcript text can include host reminders. Use only the typed input.
                text = msg.get("content") or ""
                turn = Turn("antigravity:" + tid, msg.get("created_at") or "", "", "")
                turns.append(turn)
                for j in range(pos, len(entries)):
                    raw = entries[j]["display"]
                    if isinstance(raw, str) and raw in text:
                        pos = j + 1
                        turn.user = safe(h.clean(raw))
                        turn.ts = h.iso(entries[j]["timestamp"])
                        break
            elif (
                turns
                and msg.get("source") == "MODEL"
                and msg.get("type") == "PLANNER_RESPONSE"
                and msg.get("status") == "DONE"
            ):
                turns[-1].answer = short(safe(msg.get("content")), 1200)
        yield from turns


def selected_readers():
    enabled = h.enabled_sources()
    for name, reader in (
        ("t3", t3_turns),
        ("codex", codex_turns),
        ("claude", claude_turns),
        ("antigravity", antigravity_turns),
        ("chatgpt", chatgpt_turns),
    ):
        if name in enabled:
            yield reader


def examples():
    """No approval inferred from silence, thread termination, or a change of topic."""
    import sqlite3
    import sys

    out = []
    for source in selected_readers():
        try:
            out.extend(pairs(source()))
        except (sqlite3.Error, OSError, KeyError, ValueError, TypeError) as exc:
            print(f"Skipping {source.__name__}: {type(exc).__name__}", file=sys.stderr)
    return out


def pairs(turns):
    groups = defaultdict(list)
    for t in turns:
        groups[t.thread].append(t)
    for group in groups.values():
        for i in range(1, len(group)):
            a, b = group[i - 1 : i + 1]
            if (
                len(a.user) < 8
                or len(a.answer) < 70
                or not b.user
                or a.ts >= b.ts
                or len(b.user) < 65
                or not REACTION.search(b.user)
            ):
                continue
            c = group[i + 1] if i + 1 < len(group) else None
            yield a, b, c


def retrieve(examples, query, limit=4):
    tokens = h.words(query) - STOP
    matches, counts = [], Counter()
    for i, (a, b, _) in enumerate(examples):
        doc = h.words(a.user + " " + a.answer + " " + b.user) - STOP
        shared = doc & tokens
        counts.update(shared)
        if len(shared) >= 2:
            matches.append((i, len(doc), shared))
    scored = []
    for i, length, shared in matches:
        score = (
            sum(math.log((len(examples) + 1) / counts[w]) for w in sorted(shared))
            / length**0.3
        )
        scored.append((score, i))
    out = []
    for _, i in sorted(scored, reverse=True)[:limit]:
        a, b, c = examples[i]
        row = {
            "date": b.ts[:10],
            "before": short(a.answer, 250),
            "feedback": short(b.user, 300),
        }
        if b.answer and c:
            row["revision"] = short(b.answer, 220)
            if APPROVE.match(c.user):
                # Preserve qualifications or remaining objections in the same reply.
                row["positive_opening_and_followup"] = short(c.user, 220)
            elif c.user and REACTION.search(c.user):
                row["subsequent_message"] = short(c.user, 150)
        out.append(row)
    return out
