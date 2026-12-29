"""Prepare one chronological next-message case per conversation, locally."""

import itertools
import json
import random
import sqlite3
import sys
from collections import defaultdict
from datetime import UTC, datetime

import feedback as f
import history as h
from benchmark import norm, read


def utc(value):
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
        return (
            dt.replace(tzinfo=dt.tzinfo or UTC)
            .astimezone(UTC)
            .isoformat(timespec="microseconds")
        )
    except (ValueError, TypeError, OverflowError):
        return ""


def conversations():
    groups = defaultdict(list)
    for source in (
        f.t3_turns,
        f.codex_turns,
        f.claude_turns,
        f.antigravity_turns,
        f.chatgpt_turns,
    ):
        try:
            turns = list(source())
        except (sqlite3.Error, OSError, KeyError, ValueError, TypeError) as exc:
            print(f"Skipping {source.__name__}: {type(exc).__name__}", file=sys.stderr)
            continue
        for t in turns:
            t.ts = utc(t.ts)
            groups[t.thread].append(t)

    # Older CLI sessions can retain typed prompts after their transcripts expire.
    # Keep boundary markers for rejected messages. Never make up missing replies.
    for name, path, key in [
        ("claude", h.HOME / ".claude/history.jsonl", "sessionId"),
        (
            "antigravity",
            h.HOME / ".gemini/antigravity-cli/history.jsonl",
            "conversationId",
        ),
    ]:
        if not path.is_file():
            continue
        cli = defaultdict(list)
        for m in h.records(path):
            if not m.get(key) or m.get("type") or not m.get("timestamp"):
                continue
            tid = name + ":" + str(m[key])
            if tid in groups:
                continue
            body = f.safe(h.clean(m.get("display")))
            if m.get("pastedContents"):
                body = ""
            cli[tid].append(f.Turn(tid, utc(h.iso(m["timestamp"])), body, ""))
        groups.update(cli)
    return groups


def exclusions(paths):
    excluded, targets = set(), set()
    for path in paths:
        records = (
            read(path)
            if path.suffix == ".jsonl"
            else json.loads(path.read_text(encoding="utf-8-sig"))
        )
        for r in records:
            excluded.add(r["thread"].split(":", 1)[-1])
            targets.add(norm(r["target"]))
    return excluded, targets


def contains_answer(data, targets):
    """Inspect decoded strings so JSON-escaped quotes and line breaks cannot hide matches."""

    def parts(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from parts(item)
        elif isinstance(value, list):
            for item in value:
                yield from parts(item)

    text = norm(" ".join(parts(data)))
    return any(t in text for t in targets)


def choose(groups, count, excluded, seen, seed, paired_only=False):
    """Prefer a retained response, then longer natural reactions. Never resample a thread."""
    rng = random.Random(seed)
    choices = []
    for thread in sorted(groups):
        turns = groups[thread]
        if thread.split(":", 1)[-1] in excluded:
            continue
        for j, (a, b) in enumerate(itertools.pairwise(turns)):
            if not (
                a.ts
                and b.ts
                and a.ts < b.ts
                and len(a.user) >= 8
                and 36 <= len(b.user) <= 1200
                and len(h.words(b.user)) >= 6
            ):
                continue
            if (
                norm(b.user) in seen
                or h.SECRET.search(b.user)
                or h.PRIVATE.search(b.user)
            ):
                continue
            if len(a.answer) >= 50:
                kind = "paired"
            elif (
                not paired_only
                and thread.startswith(("claude:", "antigravity:"))
                and not any(t.answer for t in turns)
            ):
                kind = "user_only"
            else:
                continue
            if any(
                t.ts >= b.ts or norm(b.user) in norm(t.user + " " + t.answer)
                for t in turns[: j + 1]
            ):
                continue
            priority = (
                kind != "paired",
                len(b.user) < 65 or len(h.words(b.user)) < 10,
                not bool(f.REACTION.search(b.user)),
                rng.random(),
            )
            choices.append((priority, thread, j, kind))
    used, targets, selected = set(), set(seen), []
    for _, thread, j, kind in sorted(choices):
        a, b = groups[thread][j : j + 2]
        tid = thread.split(":", 1)[-1]
        if tid in used or norm(b.user) in targets:
            continue
        selected.append((a, b, j, kind))
        used.add(tid)
        targets.add(norm(b.user))
        if len(selected) == count:
            break
    if len(selected) < count:
        raise ValueError(
            f"Found {len(selected)} eligible distinct conversations for {count} requested. "
            "Import more history or choose a smaller --count."
        )
    return sorted(selected, key=lambda item: item[1].ts)


def prefix(turns, j, budget=36000):
    out = []
    for t in reversed(turns[: j + 1]):
        if not t.user or not t.ts or t.ts > turns[j].ts:
            continue
        user = f.short(t.user, 2400)
        answer = f.short(t.answer, 6000)
        if budget < len(user) + len(answer):
            break
        out.append([user, answer])
        budget -= len(user) + len(answer)
    return list(reversed(out))


def prepare(count, previous, seed, paired_only):
    groups = conversations()
    excluded, old = exclusions(previous)
    selected = choose(groups, count, excluded, old, seed, paired_only)
    held = {b.thread.split(":", 1)[-1] for _, b, _, _ in selected}
    targets = {norm(b.user) for _, b, _, _ in selected}
    # Remove every test conversation and target from the pool before retrieval.
    # A CLI and a wrapper may contain separate copies of the same message.
    rows = [
        (src, tid, utc(ts), root, text)
        for src, tid, ts, root, text in h.collect(h.load_rows())
        if tid not in held and utc(ts) and norm(text) not in targets
    ]
    chains = [
        chain
        for thread, turns in groups.items()
        if thread.split(":", 1)[-1] not in held
        for chain in f.pairs(turns)
        if chain[2]
        and chain[1].ts < chain[2].ts
        and all(norm(t.user) not in targets for t in chain)
    ]
    gold, contexts = [], []
    for i, (a, b, j, kind) in enumerate(selected, 1):
        cut = a.ts[:19]
        convo = prefix(groups[a.thread], j)
        query = f.short(a.user, 600) + " " + f.short(a.answer, 1000) + " " + a.files
        cues = sorted(h.words(query) - f.STOP, key=lambda w: (-len(w), w))[:20]
        prior = [row for row in rows if row[2][:19] < cut]
        examples = h.select(prior, h.HOME, cues, [])
        edits = f.retrieve(
            [chain for chain in chains if chain[2].ts[:19] < cut], query, 2
        )
        data = {
            "current": {
                "conversation": convo,
                "changed_files": a.files,
                "archive": kind,
            },
            "earlier_evidence": {
                "earlier": [f.short(s, 320) for _, s in examples["related_terms"][:4]],
                "voice": [f.short(s, 220) for _, s in examples["voice_only"][:3]],
                "prior_edits": edits,
            },
        }
        if not convo or contains_answer(data, targets):
            raise ValueError(
                f"Empty context or repeated target in case {i}. No test run started."
            )
        contexts.append(data)
        gold.append(
            {"id": i, "thread": b.thread, "ts": b.ts, "kind": kind, "target": b.user}
        )
    return contexts, gold
