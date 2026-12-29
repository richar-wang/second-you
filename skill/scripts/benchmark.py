"""Chronological, paired tests. Private inputs and results stay outside the package."""

import argparse
import json
import os
import random
import statistics
from pathlib import Path

import history as h
from feedback import STOP, pairs, retrieve, short, t3_turns


def norm(s):
    return " ".join(s.lower().split())


def write(p, objects):
    with open(
        p, "x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)
    ) as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in objects)


def read(p):
    return [
        json.loads(s)
        for s in p.read_text(encoding="utf-8-sig").splitlines()
        if s.strip()
    ]


def prepare(folder, count=100):
    if "t3" not in h.enabled_sources():
        raise ValueError("This comparison needs T3 history selected in setup.")
    turns = list(t3_turns())
    candidates = sorted(pairs(turns), key=lambda p: p[1].ts)
    rows = h.collect(h.load_rows())
    rng = random.Random(412)
    cases = []
    seen = set()
    for a, b, c in candidates:
        if (
            norm(b.user) in seen
            or len(b.user) > 1200
            or len(h.words(b.user)) < 10
            or norm(b.user) in norm(a.user + " " + a.answer)
            or any(norm(b.user) == norm(r[4]) and r[2][:19] < a.ts[:19] for r in rows)
        ):
            continue
        cases.append((a, b, c))
        seen.add(norm(b.user))
    chosen = sorted(rng.sample(cases, min(count, len(cases))), key=lambda p: p[1].ts)
    if not chosen:
        raise ValueError("No eligible cases in local T3 history")
    # Previous assistant output is visible. Latest snapshots and later edits never enter a prompt.
    gold, control, personal = [], [], []
    all_targets = {norm(b.user) for a, b, c in chosen}
    history = [r for r in rows if norm(r[4]) not in all_targets]
    for i, (a, b, _) in enumerate(chosen):
        case = {
            "id": i + 1,
            "request": short(a.user, 470),
            "reply": short(a.answer, 1000),
        }
        if a.files:
            case["changed_files"] = a.files
        prior = [r for r in history if r[2] and r[2][:19] < a.ts[:19]]
        # Only use chains whose subsequent user turn was already visible.
        prior_chains = [
            (x, y, z)
            for x, y, z in candidates
            if z
            and z.ts < a.ts
            and all(norm(t.user) not in all_targets for t in (x, y, z))
        ]
        query = case["request"] + " " + case["reply"] + " " + a.files
        cues = sorted(h.words(query) - STOP, key=lambda w: (-len(w), w))[:18]
        snippets = h.select(prior, h.HOME, cues, [])
        extra = {
            "earlier": [short(s, 215) for _, s in snippets["related_terms"][:3]],
            "voice": [short(s, 180) for _, s in snippets["voice_only"][:2]],
            "prior_edits": retrieve(prior_chains, query, 1),
        }
        if any(t in norm(json.dumps(extra, ensure_ascii=False)) for t in all_targets):
            raise ValueError("Duplicate answer in evidence")
        gold.append({"id": i + 1, "thread": b.thread, "ts": b.ts, "target": b.user})
        control.append(case)
        personal.append({**case, **extra})
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    write(folder / "gold.jsonl", gold)
    for name, arm in [("control", control), ("personal", personal)]:
        # A later request may be an earlier case's answer. Never batch cases.
        for i, row in enumerate(arm):
            write(folder / f"{name}-{i:04d}.jsonl", [row])
    print(
        len(gold),
        "cases,",
        len({g["thread"] for g in gold}),
        "threads,",
        sum("changed_files" in c for c in control),
        "file lists,",
        sum(bool(p["prior_edits"]) for p in personal),
        "with previous edits",
    )


def keyed(folder, name, ids):
    rows = read(folder / name)
    indexed = {r["id"]: r for r in rows}
    if len(rows) != len(ids) or set(indexed) != ids:
        raise ValueError(f"Missing or duplicate ids in {name}")
    return indexed


def swapped(i):
    return random.Random(57109 + i).choice((True, False))


def blind(folder):
    gold = read(folder / "gold.jsonl")
    ids = {g["id"] for g in gold}
    preds = [
        keyed(folder, name + "-out.jsonl", ids) for name in ("control", "personal")
    ]
    tests = []
    for g in gold:
        i = g["id"]
        a, b = [arm[i]["prediction"] for arm in preds]
        if any(
            v is not None and (not isinstance(v, str) or len(v) > 240 or "\n" in v)
            for v in (a, b)
        ):
            raise ValueError(f"Expected one line up to 240 characters at {i}")
        if swapped(i):
            a, b = b, a
        tests.append({"id": i, "actual": g["target"], "A": a, "B": b})
    write(folder / "blind.jsonl", tests)


def results(folder):
    gold = read(folder / "gold.jsonl")
    scores = keyed(folder, "scores.jsonl", {g["id"] for g in gold})
    clusters = {}
    for g in gold:
        i = g["id"]
        s = scores[i]
        a, b = s["A"], s["B"]
        if a not in (0, 1, 2) or b not in (0, 1, 2):
            raise ValueError(i)
        clusters.setdefault(g["thread"], []).append((b, a) if swapped(i) else (a, b))
    data = [pair for group in clusters.values() for pair in group]
    print("cases", len(data), "threads", len(clusters))
    for j, name in enumerate(("control", "personal")):
        print(
            name,
            "0/1/2",
            [sum(pair[j] == v for pair in data) for v in range(3)],
            "mean",
            round(statistics.mean(pair[j] for pair in data), 3),
        )
    print(
        "personal wins/ties/losses",
        sum(b > a for a, b in data),
        sum(b == a for a, b in data),
        sum(b < a for a, b in data),
    )
    rng = random.Random(42)
    sampled = []
    for _ in range(5000):
        draw = rng.choices(list(clusters.values()), k=len(clusters))
        sampled.append(
            sum(b - a for group in draw for a, b in group) / sum(map(len, draw))
        )
    sampled.sort()
    print(
        "95% thread bootstrap interval for paired improvement",
        round(sampled[125], 3),
        round(sampled[4874], 3),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--count", type=int, default=100)
    p.add_argument("--step", choices=["prepare", "blind", "results"], default="prepare")
    a = p.parse_args()
    if a.step == "prepare":
        prepare(a.folder, a.count)
    else:
        {"blind": blind, "results": results}[a.step](a.folder)
