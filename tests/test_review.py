"""Synthetic-only regression tests, with no access to real chat stores or models."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "skill/scripts"), str(ROOT)]
import astra
import benchmark
import feedback as f
import history as h

import install


class Review(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        paths = patch.multiple(
            h,
            HOME=self.home,
            DATA=self.home / "data",
            CODEX=self.home / "missing",
            T3=self.home / "missing",
        )
        paths.start()
        self.addCleanup(paths.stop)

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_private_permissions(self):
        mask = os.umask(0o022)
        try:
            h.refresh_claude()
            self.test_export()
            for p in [h.DATA / "claude.sqlite3", h.DATA / "chatgpt.sqlite3"]:
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(h.DATA.stat().st_mode & 0o777, 0o700)
            h.DATA.chmod(0o755)
            p = h.DATA / "claude.sqlite3"
            p.chmod(0o644)
            with p.open("rb") as old:
                before = old.read()
                folder = self.home / ".claude/projects/upgrade"
                folder.mkdir(parents=True)
                line = json.dumps(
                    {
                        "type": "user",
                        "entrypoint": "cli",
                        "timestamp": "2022-01-01",
                        "message": {
                            "content": "Fresh synthetic private message after upgrade."
                        },
                    }
                )
                (folder / "session.jsonl").write_text(line + "\n")
                h.refresh_claude()
                old.seek(0)
                self.assertEqual(before, old.read())
                self.assertNotEqual(os.fstat(old.fileno()).st_ino, p.stat().st_ino)
                self.assertIn(b"Fresh synthetic private message", p.read_bytes())
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertEqual(h.DATA.stat().st_mode & 0o777, 0o700)
            out = self.home / "demo.jsonl"
            benchmark.write(out, [{"id": 1}])
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        finally:
            os.umask(mask)

    def test_models(self):
        models = ["gpt-7-sol", "gpt-6.9-astra", "gpt-6.10-astra", "gpt-7-astra-preview"]
        self.assertEqual(
            astra.latest(
                [{"model": m} for m in models]
                + [{"model": "gpt-8-astra", "hidden": True}]
            ),
            models[2],
        )
        with self.assertRaises(RuntimeError):
            astra.latest([{"model": models[0]}])
        with self.assertRaises(RuntimeError):
            astra.guard({"method": "model/rerouted"})

    def test_install(self):
        with redirect_stdout(io.StringIO()):
            for _ in range(2):
                runner = install.install(self.home, "test-review")
        for root in [".codex/skills", ".claude/skills", ".gemini/config/skills"]:
            skill = (self.home / root / "test-review/SKILL.md").read_text(
                encoding="utf8"
            )
            self.assertIn("name: test-review", skill)
            self.assertIn(runner.as_posix(), skill)
        self.assertTrue(runner.is_file())
        self.assertIn(
            'STATE_NAME = "test-review"', (runner.parent / "history.py").read_text()
        )
        with self.assertRaises(ValueError):
            install.install(self.home, "../other")

    def test_export(self):
        h.Profile(frozenset({"chatgpt"})).save()

        def msg(role, text):
            return {
                "message": {
                    "author": {"role": role},
                    "content": {"content_type": "text", "parts": [text]},
                    "create_time": 1650000000,
                }
            }

        user = msg("user", "I want to remove the extra button.")
        rows = [
            {
                "id": "demo",
                "mapping": {
                    "1": user,
                    "2": msg("assistant", "Here is my unrelated answer."),
                    "3": user,
                },
            }
        ]
        export = self.home / "demo.zip"
        with ZipFile(export, "w") as z:
            z.writestr("conversations-001.json", json.dumps(rows))
        h.import_chatgpt(export)
        self.assertEqual(len(h.collect(h.load_rows())), 1)
        self.assertFalse(h.clean("Here is my password: fictitious"))
        self.assertFalse(h.clean("Delegated task node: do some work"))

    def test_claude(self):
        folder = self.home / ".claude/projects/demo"
        folder.mkdir(parents=True)
        path = folder / "x.jsonl"
        rows = [
            {
                "type": "user",
                "entrypoint": "cli",
                "timestamp": "2020-01-01",
                "message": {"content": "Show me the checkout button."},
            },
            {
                "message": {
                    "content": [{"type": "text", "text": "I added it. " * 140}]
                },
                "type": "assistant",
            },
            {
                "type": "user",
                "entrypoint": "cli",
                "timestamp": "2020-01-02",
                "message": {
                    "content": "I think the checkout button should say how much the total purchase costs."
                },
            },
        ]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        for _ in range(2):
            h.refresh_claude()
        pairs = list(f.pairs(f.claude_turns()))
        self.assertEqual(len(pairs), 1)
        self.assertNotIn(
            "positive_opening_and_followup", f.retrieve(pairs, "checkout button")[0]
        )
        a, b, _ = pairs[0]
        b.answer = "The price now appears beside the checkout button."
        for reaction, expected in [
            ("Much better. I still want a total.", True),
            ("What about the shipping rules?", False),
            ("Good question.", False),
        ]:
            c = f.Turn("example", "2020-01-03", reaction, "")
            got = f.retrieve([(a, b, c)], "checkout button")[0]
            self.assertEqual("positive_opening_and_followup" in got, expected)
        path.unlink()
        h.refresh_claude()
        self.assertEqual(list(f.claude_turns()), [])

    def test_never_expose_the_next_request_in_same_case(self):
        h.Profile(frozenset({"t3"})).save()
        turns = [
            f.Turn(
                "demo",
                "2024-05-01",
                "Inspect the catalog.",
                "I inspected the catalog and found the item quantity defaults to one per order.",
            ),
            f.Turn(
                "demo",
                "2024-05-02",
                "I think we should change the default quantity to three for bulk orders.",
                "The new catalog defaults to three for bulk orders and one for individual orders.",
            ),
            f.Turn(
                "demo",
                "2024-05-03",
                "Why do we still display the old default on the purchase confirmation screen?",
                "",
            ),
        ]
        with (
            patch.object(benchmark, "t3_turns", return_value=turns),
            patch.object(h, "load_rows", return_value={}),
            redirect_stdout(io.StringIO()),
        ):
            benchmark.prepare(self.home)
        for arm in ["control", "personal"]:
            first = benchmark.read(self.home / f"{arm}-0000.jsonl")
            second = benchmark.read(self.home / f"{arm}-0001.jsonl")
            self.assertEqual(len(first), 1)
            self.assertNotIn(turns[1].user, str(first))
            self.assertEqual(second[0]["request"], turns[1].user)
            self.assertNotIn(turns[2].user, str(second))

    def test_discard_wrong_model_before_sending_evidence(self):
        rpc = object.__new__(astra.RPC)
        with patch.object(rpc, "call", return_value={"model": "other"}) as call:
            with self.assertRaises(RuntimeError):
                rpc.run("gpt-6.3-astra", self.home, "PRIVATE_EVIDENCE")
            self.assertEqual(call.call_count, 1)
            self.assertNotIn("PRIVATE_EVIDENCE", str(call.call_args))

    def test_evaluation(self):
        h.Profile(frozenset({"t3"})).save()
        turns = [
            f.Turn(
                "example",
                "2022-01-01",
                "Check the pricing page.",
                "We now show the yearly price on the landing page and in the cart for clarity.",
            ),
            f.Turn(
                "example",
                "2022-01-02",
                "I think we should keep both prices visible on the pricing page at all times.",
                "",
            ),
            f.Turn(
                "example",
                "2022-01-03",
                "The pricing page should include this FUTURE_SENTINEL.",
                "",
            ),
        ]
        rows = [("example", "x", t.ts, "", t.user) for t in turns]
        with (
            patch.object(benchmark, "t3_turns", return_value=turns),
            patch.object(h, "load_rows", return_value={"demo": rows}),
            redirect_stdout(io.StringIO()),
        ):
            benchmark.prepare(self.home)
        for arm in ["control", "personal"]:
            text = (self.home / f"{arm}-0000.jsonl").read_text()
            self.assertNotIn("FUTURE_SENTINEL", text)
            self.assertNotIn("both prices", text)
            benchmark.write(
                self.home / f"{arm}-out.jsonl", [{"id": 1, "prediction": arm}]
            )
        benchmark.blind(self.home)
        r = benchmark.read(self.home / "blind.jsonl")[0]
        self.assertEqual({r["A"], r["B"]}, {"control", "personal"})


if __name__ == "__main__":
    unittest.main()
