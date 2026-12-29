"""Local comparison reports. All resampling units are distinct conversations."""

import csv
import io
import json
import os
import random
import statistics
import tempfile
from pathlib import Path


def measured(row, i):
    grade = row["scores"][i]
    conflict, _ = row["flags"][i]
    return [int(grade > 0 and not conflict), int(grade == 2), int(grade > 0), conflict]


def difference(rows):
    # A single resample preserves matching across arms and outcomes.
    diffs = [tuple(b - a for a, b in zip(measured(r, 0), measured(r, 1))) for r in rows]
    rng = random.Random(317)
    samples = [[] for _ in diffs[0]]
    for _ in range(10000):
        draw = rng.choices(diffs, k=len(diffs))
        for vals, sample in zip(zip(*draw), samples):
            sample.append(sum(vals) * 100 / len(draw))
    for change, sample in zip(zip(*diffs), samples):
        sample.sort()
        yield [statistics.mean(change) * 100, sample[249], sample[9749]]


def summarize(rows, arm):
    grades = [row["scores"][arm] for row in rows]
    words = [row["words"][arm] for row in rows if row["words"][arm]]
    return [
        len(rows),
        grades.count(2),
        grades.count(1),
        grades.count(0),
        sum(row["flags"][arm][0] for row in rows),
        sum(measured(row, arm)[0] for row in rows),
        len(rows) - len(words),
        statistics.median(words) if words else 0,
    ]


def report(rows, model):
    lines = [
        "# Second You | Historical comparison",
        "",
        (
            f"{len(rows)} conversations, one reply each. The generator and grader both used {model}. "
            "V10 combines four of eight candidate ideas. V11 checks that same draft against the available evidence and edits it."
        ),
        "",
        (
            "A main match captures the specific issue and the direction of the request. Partial matches capture a concrete part. "
            "A shared topic alone earns no credit. Skips count as misses. The primary measure counts cases with a main or partial match and no direct contradiction flagged by a separate call."
        ),
        "",
        "| Cases | Version | N | Main | Partial | Miss | Conflict | Match without conflict | Skipped | Median words |",
        "|:--|:--|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    groups = [
        ("All", rows),
        ("Paired", [r for r in rows if r["kind"] == "paired"]),
        ("User only", [r for r in rows if r["kind"] == "user_only"]),
    ]
    groups.extend(
        (src, [r for r in rows if r["source"] == src])
        for src in sorted({r["source"] for r in rows})
    )
    for name, group in groups:
        if group:
            for i in [0, 1]:
                lines.append(
                    f"| {name} | V{10 + i} | "
                    + " | ".join(map(str, summarize(group, i)))
                    + " |"
                )
    lines.extend(
        [
            "",
            "## V11 change in percentage points",
            "",
            "Each exploratory 95% interval resamples conversations 10,000 times with both versions kept together. When every pair agrees, resampling cannot measure uncertainty. A tie on these cases does not establish equivalence elsewhere.",
            "",
            "| Measure | Change | Interval |",
            "|:--|--:|--:|",
        ]
    )
    names = [
        "Match without a conflict flag",
        "Main match",
        "Any match",
        "Conflict flag",
    ]
    for i, (name, (delta, lo, hi)) in enumerate(zip(names, difference(rows))):
        bounds = f"{lo:+.1f} to {hi:+.1f}"
        if all(measured(r, 0)[i] == measured(r, 1)[i] for r in rows):
            bounds = "Every pair agreed"
        elif lo == hi:
            bounds = "No resampling variation"
        lines.append(f"| {name} | {delta:+.1f} | {bounds} |")
    checks = [
        (a, b)
        for r in rows
        if r["repeat"] is not None
        for a, b in zip(r["scores"], r["repeat"])
    ]
    extra = [sum(r["flags"][i][1] for r in rows) for i in [0, 1]]
    outcomes = [measured(r, 1)[0] - measured(r, 0)[0] for r in rows]
    if all("edited" in r for r in rows):
        lines.extend(
            [
                "",
                (
                    f"V11 changed {sum(r['edited'] for r in rows)} of {len(rows)} predictions. "
                    f"On the primary measure it gained {outcomes.count(1)} matches and lost {outcomes.count(-1)}. "
                    f"The other {outcomes.count(0)} outcomes were unchanged."
                ),
            ]
        )
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            (
                "Paired cases include the preceding assistant response. User-only cases rely on typed history, with the assistant response unavailable. "
                "Each prediction uses earlier evidence and the retained conversation prefix. The sampler prefers substantive follow-ups. Historical replay cannot reconstruct the project or screen as it appeared then."
            ),
            "",
            (
                f"Rechecking {len(checks) // 2} cases with a second shuffle reproduced {sum(a == b for a, b in checks)} of {len(checks)} grades. "
                "These checks are not independent human judgments. Exact duplicate forecasts are scored once per case."
            ),
            "",
            (
                f"The judge flagged unconfirmed complaints in {extra[0]} V10 and {extra[1]} V11 messages. "
                "An unmentioned point can still be useful. Only explicit incompatibility on the same issue counts as a conflict. "
                "The flags can be wrong. Use the offline rating page to record what you would actually endorse."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def private_text(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
    try:
        tmp.write_text(text, encoding="utf8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_diagnostic(folder, rows):
    scores = [r["grades"] for r in rows]
    lines = [
        "# Where do matches get lost?",
        "",
        (
            "The judge saw the actual reply and a fresh shuffle of all eight ideas and both drafts. "
            "This separate pass measures whether a matching idea was available. It does not use the conflict flags and it never changes the primary results. "
            "Choosing the best candidate in hindsight requires the real reply. A live review cannot make that choice."
        ),
        "",
        "| Prediction | Main | Partial | Miss |",
        "|:--|--:|--:|--:|",
    ]
    for name, start, stop in [
        ("First idea", 0, 1),
        ("Best of first four in hindsight", 0, 4),
        ("Best of all eight in hindsight", 0, 8),
        ("V10", 8, 9),
        ("V11", 9, 10),
    ]:
        grades = [max(g[start:stop]) for g in scores]
        lines.append(
            f"| {name} | {grades.count(2)} | {grades.count(1)} | {grades.count(0)} |"
        )
    lines.extend(["", "## V10 misses", ""])
    misses = [g for g in scores if not g[8]]
    first = sum(bool(max(g[:4])) for g in misses)
    any_idea = sum(bool(max(g[:8])) for g in misses)
    lines.extend(
        [
            (
                f"Among {len(misses)} V10 misses, {first} had a match in the four ideas used for drafting. "
                f"Another {any_idea - first} had one only in positions five to eight. "
                f"In {len(misses) - any_idea}, none of the eight ideas matched."
            ),
            "",
        ]
    )
    report = "\n".join(lines)
    private_text(folder / "Diagnostics.md", report)
    print(report)


def write(folder, rows, inputs):
    from evaluate import digest, load

    method = load(folder / "method.json")
    summary = report(rows, method["model"])
    private_text(folder / "Results.md", summary)
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(
        [
            "id",
            "source",
            "kind",
            "version",
            "score",
            "conflict",
            "unconfirmed_complaint",
            "words",
            "repeat_score",
        ]
    )
    cases = []
    for r, data in zip(rows, inputs):
        options = {}
        for arm in (0, 1):
            key = f"v{10 + arm}"
            w.writerow(
                [
                    r["id"],
                    r["source"],
                    r["kind"],
                    key,
                    r["scores"][arm],
                    *r["flags"][arm],
                    r["words"][arm],
                    r["repeat"][arm] if r["repeat"] else "",
                ]
            )
            suggestion = load(folder / f"{key}-{r['id']:04d}.json")
            if suggestion.lower() != "null":
                options.setdefault(suggestion, []).append(key.upper())
        if options:
            choices = list(options.items())
            random.Random(7842 + r["id"]).shuffle(choices)
            cases.append(
                {
                    "id": r["id"],
                    "context": data["current"]["conversation"][-3:],
                    "choices": choices,
                }
            )
    private_text(folder / "Scores.csv", out.getvalue())
    random.Random(2105).shuffle(cases)
    template = (Path(__file__).resolve().parents[1] / "ratings.html").read_text(
        encoding="utf8"
    )
    # Embed as inert JSON. Do not insert untrusted text as markup.
    payload = json.dumps(cases, ensure_ascii=True).replace("<", r"\u003c")
    page = template.replace("__RUN_ID__", digest(cases)[:20]).replace(
        "__CASES__", payload
    )
    private_text(folder / "Review.html", page)
    print(summary)
