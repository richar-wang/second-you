"""Assistant-facing setup. The separate 'practice' command is opt-in."""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from zipfile import BadZipFile

import astra
import history as h

SCENARIO = (
    "A spreadsheet app accepts CSV files up to 10 MB. I tried importing a 12 MB file. "
    "It uploaded all the way, then showed 'Something went wrong'. The existing data "
    "was unchanged. The team is deciding whether to ship this import screen."
)


class SetupError(Exception):
    """Only fixed, non-sensitive instructions may reach the host through this error."""


def detect():
    """Look only for known files and directories. Never open a transcript here."""
    locations = {
        "codex": [
            h.CODEX_HOME / name
            for name in ("sessions", "archived_sessions", "history.jsonl")
        ],
        "claude": [h.HOME / ".claude" / name for name in ("history.jsonl", "projects")],
        "antigravity": [h.HOME / ".gemini/antigravity-cli/history.jsonl"],
        "t3": [h.T3],
        "chatgpt": [h.DATA / "chatgpt.sqlite3"],
    }
    found = {
        name for name, paths in locations.items() if any(p.exists() for p in paths)
    }
    if any(h.CODEX_HOME.glob("thread_history_[0-9]*.sqlite")):
        found.add("codex")
    return sorted(found)


def describe(saved):
    return {
        "skill": h.STATE_NAME,
        "configured": saved is not None,
        "sources": sorted(saved.sources) if saved else [],
        "allow_drafts": bool(saved and saved.allow_drafts),
        "has_example": bool(saved and saved.example),
        "has_preference": bool(saved and saved.preference),
        "practice_completed": bool(saved and saved.practice_completed),
    }


def provider():
    try:
        with astra.server(45) as rpc:
            return {"status": "ready", "model": rpc.resolve()}
    except astra.MissingCLI:
        return {"status": "needs_codex"}
    except astra.LoginRequired:
        return {"status": "needs_chatgpt_login"}
    except astra.NoAstra:
        return {"status": "needs_astra"}
    except (OSError, RuntimeError, KeyError, TypeError, ValueError, AttributeError):
        return {"status": "check_failed"}


def start(saved, offline):
    detected = detect()
    next_action = "status" if saved else "configure" if detected else "no_sources"
    return {
        **describe(saved),
        "detected_sources": detected,
        "provider": {"status": "unchecked"} if offline else provider(),
        "next": next_action,
    }


def next_step(saved, has_messages=False):
    if not saved.allow_drafts:
        return "local_only"
    if not (has_messages or saved.example or saved.preference):
        return "no_history"
    return "ready"


def status(saved):
    if not saved:
        return start(saved, offline=True)
    failed = h.refresh()
    rows = h.collect(h.load_rows(failed=failed))
    counts = Counter(r[0].lower() for r in rows)
    return {
        **describe(saved),
        "unique_messages": len(rows),
        "conversations": len({(r[0], r[1]) for r in rows}),
        "unique_by_source": {
            source: counts[source] for source in sorted(saved.sources)
        },
        "refresh_failed": failed,
        "next": next_step(saved, bool(rows)),
    }


def configure(saved, args):
    names = frozenset(args.sources) if args.sources else None
    if not names and not saved:
        raise SetupError("Choose sources or explicitly select none.")
    if names and "none" in names:
        if len(names) != 1:
            raise SetupError("Use none by itself.")
        names = frozenset()
    if names is None:
        names = saved.sources
    if args.include_replies and not args.import_chatgpt:
        raise SetupError("Include replies requires an explicit export.")
    if args.import_chatgpt and "chatgpt" not in names:
        raise SetupError("Select chatgpt to use an export.")
    if "chatgpt" in names and not (
        args.import_chatgpt or (h.DATA / "chatgpt.sqlite3").is_file()
    ):
        raise SetupError("Supply a ChatGPT export ZIP or conversations JSON.")
    updated = replace(
        saved or h.Profile(), sources=names, allow_drafts=args.allow_drafts
    )
    if args.import_chatgpt:
        try:
            h.import_chatgpt(args.import_chatgpt, args.include_replies)
        except (
            AttributeError,
            BadZipFile,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
            sqlite3.Error,
        ):
            raise SetupError(
                "ChatGPT import failed. Check the export. Previous choices are unchanged."
            ) from None
    updated.save()
    return status(updated)


def teach(saved):
    if not saved:
        raise SetupError("Configure sources or choose none before saving an example.")
    try:
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            raise ValueError()
        fields = json.loads(raw.decode("utf-8-sig"))
        if (
            not isinstance(fields, dict)
            or not fields
            or fields.keys() - {"example", "preference"}
        ):
            raise ValueError()
        if any(
            not isinstance(value, str) or not value.strip() for value in fields.values()
        ):
            raise ValueError()
        updated = replace(
            saved, **{key: value.strip() for key, value in fields.items()}
        )
    except (TypeError, ValueError, RecursionError):
        raise SetupError(
            "No change. Send a JSON object with example or preference. Use plain, non-sensitive "
            "text, 2 to 1200 characters per field. Omit links and paths."
        ) from None
    updated.save()
    return {**describe(updated), "next": next_step(updated)}


def practice(saved):
    if not saved or not saved.allow_drafts:
        raise SetupError("Drafts are disabled.")
    # Use a fictional brief instead of inspecting the user's current directory.
    # Reuse the indexes just refreshed by configure/status.
    try:
        data = h.evidence(h.HOME / "sample-csv-import", SCENARIO, refresh_indexes=False)
    except RuntimeError:
        raise SetupError(
            "No usable examples yet. Run status to refresh selected sources."
        ) from None
    import workflow

    try:
        with astra.server(600, profile=saved) as rpc:
            model = rpc.resolve()
            draft = workflow.review(
                rpc.ask,
                {
                    "current": {
                        "project": "Fictional spreadsheet app",
                        "work": SCENARIO,
                        "focus": "What would I say to the team about shipping this?",
                    },
                    "earlier_evidence": data,
                },
            )
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, AttributeError):
        raise SetupError(
            "No verified practice draft. Run start to check Codex. Settings are saved."
        ) from None
    if draft.lower() == "null":
        return {
            "scenario": SCENARIO,
            "model": model,
            "draft": None,
            "next": "abstained",
        }
    h.mark_practiced()
    return {"scenario": SCENARIO, "model": model, "draft": draft, "next": "ready"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    begin = commands.add_parser(
        "start", help="Check the account and look for source locations only."
    )
    begin.add_argument(
        "--offline", action="store_true", help="Skip the Codex account check."
    )
    setup = commands.add_parser(
        "configure", help="Save choices and refresh the selected sources."
    )
    setup.add_argument("--sources", nargs="+", choices=sorted(h.SOURCES | {"none"}))
    mode = setup.add_mutually_exclusive_group(required=True)
    mode.add_argument("--allow-drafts", dest="allow_drafts", action="store_true")
    mode.add_argument("--local-only", dest="allow_drafts", action="store_false")
    setup.add_argument("--import-chatgpt", type=Path)
    setup.add_argument("--include-replies", action="store_true")
    commands.add_parser("status", help="Refresh selected sources and show counts only.")
    commands.add_parser("teach", help="Read an example or preference as JSON on stdin.")
    forget = commands.add_parser(
        "forget", help="Clear supplied examples or preferences."
    )
    forget.add_argument("field", choices=("example", "preference", "both"))
    commands.add_parser(
        "practice", help="Optional demo on a fictional project through Codex."
    )
    args = parser.parse_args()
    saved = h.profile()
    if args.action == "start":
        return start(saved, args.offline)
    if args.action == "configure":
        return configure(saved, args)
    if args.action == "status":
        return status(saved)
    if args.action == "teach":
        return teach(saved)
    if args.action == "forget":
        if saved:
            saved = replace(
                saved,
                example="" if args.field in ("both", "example") else saved.example,
                preference=""
                if args.field in ("both", "preference")
                else saved.preference,
            )
            saved.save()
        return {**describe(saved), "next": "status"}
    return practice(saved)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except SetupError as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(1)
    except (
        OSError,
        ValueError,
        TypeError,
        sqlite3.Error,
        KeyError,
        AttributeError,
    ) as exc:
        print(
            json.dumps(
                {
                    "error": "Check private storage, permissions and selected sources.",
                    "kind": type(exc).__name__,
                }
            )
        )
        sys.exit(1)
