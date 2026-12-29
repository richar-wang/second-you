"""All fixtures are synthetic. No model call or real history is needed."""

import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skill/scripts"))
import astra
import evaluate
import feedback as f
import harvest_codex as hc
import history as h
import results
import sample
import workflow


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.data = self.home / "state"
        for mock in (
            patch.multiple(
                h,
                HOME=self.home,
                DATA=self.data,
                CODEX=self.data / "codex.sqlite3",
                T3=self.home / "missing.sqlite3",
            ),
            patch.multiple(
                hc, HOME=self.home / ".codex", OUTPUT=self.data / "codex.sqlite3"
            ),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.inputs = {
            "current": {
                "conversation": [["Inspect checkout", "There is a single button."]]
            },
            "earlier_evidence": {"voice": ["I like a clear price."]},
        }
        self.ideas = [f"Would you look at test element {i}?" for i in range(8)]
        self.item = {
            "id": 1,
            "target": "HIDDEN ANSWER change the delivery date",
            "thread": "example:one",
            "kind": "paired",
        }

    def test_contract_and_holdout(self):
        calls = []
        responses = iter([json.dumps(self.ideas), "One draft", "Edited review"])

        def ask(p, effort):
            calls.append((p, effort))
            return next(responses)

        self.assertEqual(workflow.review(ask, self.inputs, v11=True), "Edited review")
        self.assertEqual([k for _, k in calls], ["low", "high", "high"])
        for i, s in enumerate(self.ideas):
            self.assertEqual(s in calls[1][0], i < 4)
        self.assertIn("One draft", calls[2][0])
        self.assertNotIn("HIDDEN ANSWER", str(calls))
        cheaper = MagicMock(side_effect=[json.dumps(self.ideas), "One draft"])
        self.assertEqual(workflow.review(cheaper, self.inputs), "One draft")
        self.assertEqual(cheaper.call_count, 2)

    def test_skip_and_invalid_output(self):
        self.assertEqual(workflow.candidates(json.dumps(self.ideas) + "]"), self.ideas)
        for suffix in ("]]", "extra", "[]", " null"):
            with self.assertRaises(ValueError):
                workflow.candidates(json.dumps(self.ideas) + suffix)
        self.assertEqual(
            workflow.final_message(lambda *_: "KEEP", self.inputs, "Precise draft"),
            "Precise draft",
        )
        ask = MagicMock(return_value="null")
        self.assertEqual(workflow.review(ask, self.inputs), "null")
        self.assertEqual(ask.call_count, 1)
        for broken in [
            "[]",
            "{}",
            '["not enough"]',
            json.dumps(["long" * 100] * 8),
            json.dumps(["two\nlines"] * 8),
        ]:
            ask = MagicMock(return_value=broken)
            with self.assertRaises(RuntimeError):
                workflow.generate(ask, self.inputs)
            self.assertEqual(ask.call_count, 2)
        ask = MagicMock(side_effect=RuntimeError("provider failure"))
        with self.assertRaises(RuntimeError):
            workflow.generate(ask, self.inputs)
        self.assertEqual(ask.call_count, 1)

    def test_retry_one_timeout_and_preserve_method(self):
        h.Profile(frozenset({"codex"}), allow_drafts=True).save()
        folder = evaluate.location("trial")
        evaluate.freeze(folder, [self.inputs], [self.item], 3)
        first, second = MagicMock(), MagicMock()
        first.resolve.return_value = second.resolve.return_value = "gpt-6.3-astra"
        first.ask.side_effect = astra.TurnTimeout("temporary timeout")
        second.ask.return_value = "null"
        with (
            patch.object(
                astra,
                "server",
                side_effect=[
                    contextlib.nullcontext(first),
                    contextlib.nullcontext(second),
                ],
            ) as mock,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            rows = evaluate.run(folder, 1)[1]
            self.assertEqual(mock.call_count, 2)
            self.assertEqual(rows[0]["scores"], [0, 0])
        with contextlib.closing(sqlite3.connect(folder / ".run.sqlite3")) as busy:
            busy.execute("BEGIN EXCLUSIVE")
            with self.assertRaisesRegex(RuntimeError, "already running"):
                evaluate.run(folder, 1)

    def test_retry_only_bad_stage_with_new_session(self):
        h.Profile(frozenset({"codex"}), allow_drafts=True).save()
        folder = evaluate.location("trial")
        evaluate.freeze(folder, [self.inputs], [self.item], 3)
        first, second = MagicMock(), MagicMock()
        first.resolve.return_value = second.resolve.return_value = "gpt-6.3-astra"
        first.ask.side_effect = [
            json.dumps(self.ideas),
            "Same forecast",
            "KEEP",
            "[2]",
            "bad",
            "bad",
        ]
        second.ask.side_effect = ["[0,1]", "[1]"]
        with (
            patch.object(
                astra,
                "server",
                side_effect=[
                    contextlib.nullcontext(first),
                    contextlib.nullcontext(second),
                ],
            ) as mock,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            rows = evaluate.run(folder, 1)[1]
        self.assertEqual(mock.call_count, 2)
        self.assertEqual(second.ask.call_count, 2)
        self.assertEqual(rows[0]["scores"], [2, 2])
        self.assertEqual(rows[0]["flags"], [[0, 1], [0, 1]])
        self.assertEqual(rows[0]["repeat"], [1, 1])

    def test_malformed_input_boundaries(self):
        h.Profile(frozenset({"claude"})).save()
        folder = self.home / ".claude/projects/demo"
        folder.mkdir(parents=True)
        events = [
            {"type": "user", "entrypoint": "cli", "message": {"content": ["bad"]}},
            {"type": "assistant", "message": {"content": [None]}},
            {
                "type": "user",
                "entrypoint": "cli",
                "message": {"content": "I want to keep the blue cart button."},
                "timestamp": "2025-12-01",
            },
        ]
        (folder / "a.jsonl").write_text("\n".join(json.dumps(m) for m in events))
        (self.home / ".claude/history.jsonl").write_text(
            json.dumps(
                {
                    "timestamp": "2025-09-01T04:00:01Z",
                    "display": "Consider the green version for checkout.",
                }
            )
        )
        h.refresh_claude()
        self.assertEqual(len(h.collect(h.load_rows())), 2)

    def test_cache_upgrade_removes_stale_excerpts(self):
        folder = self.home / ".claude/projects/demo"
        folder.mkdir(parents=True)
        path = folder / "demo.jsonl"
        path.write_text(
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2025-01-01",
                    "message": {
                        "content": "I think we need to keep the old cart link."
                    },
                }
            )
        )
        h.refresh_claude()
        self.assertEqual(len(list(f.claude_turns())), 1)
        path.unlink()
        with (
            contextlib.closing(sqlite3.connect(self.data / "claude.sqlite3")) as db,
            db,
        ):
            db.execute("delete from files")
            db.execute("pragma user_version=3")
        h.refresh_claude()
        self.assertEqual(list(f.claude_turns()), [])
        self.assertEqual(h.collect(h.load_rows()), [])

    def test_t3_deleted_edited_attachments_and_tool_exclusion(self):
        with contextlib.closing(sqlite3.connect(h.T3)) as db, db:
            db.executescript("""
            CREATE TABLE projection_projects(project_id TEXT,workspace_root TEXT,deleted_at TEXT);
            CREATE TABLE orchestration_v2_projection_threads(thread_id TEXT,project_id TEXT,deleted_at TEXT);
            CREATE TABLE orchestration_v2_projection_messages(thread_id TEXT,created_at TEXT,role TEXT,run_id TEXT,updated_at TEXT,payload_json TEXT);
            CREATE TABLE orchestration_v2_projection_runs(run_id TEXT,status TEXT,completed_at TEXT,payload_json TEXT);
            CREATE TABLE orchestration_v2_projection_checkpoints(run_id TEXT,payload_json TEXT,status TEXT);
            """)
            for name in ["normal", "deleted", "edited", "attached"]:
                db.execute(
                    "insert into projection_projects values(?,?,?)",
                    (name, ".", "2025" if name == "deleted" else None),
                )
                db.execute(
                    "insert into orchestration_v2_projection_threads values(?,?,null)",
                    (name, name),
                )
                db.execute(
                    "insert into orchestration_v2_projection_runs values(?,'completed','2025-01-05',?)",
                    (name, json.dumps({"userMessageId": name})),
                )
                msg = {
                    "text": name + " review the cart button",
                    "createdBy": "user",
                    "id": name,
                }
                if name == "attached":
                    msg["attachments"] = [{"type": "image"}]
                db.execute(
                    "insert into orchestration_v2_projection_messages values(?,'2025-01-01','user',?,?,?)",
                    (
                        name,
                        name,
                        "2026" if name == "edited" else "2025-01-01",
                        json.dumps(msg),
                    ),
                )
                for role, ts in [("assistant", "2025-01-02"), ("tool", "2025-01-03")]:
                    db.execute(
                        "insert into orchestration_v2_projection_messages values(?,?,?,?,?,?)",
                        (
                            name,
                            ts,
                            role,
                            name,
                            ts,
                            json.dumps({"text": role + " OUTPUT"}),
                        ),
                    )
        self.assertEqual(
            [r[-1] for r in h.t3_rows()], ["normal review the cart button"]
        )
        self.assertEqual(
            [(t.user, t.answer) for t in f.t3_turns() if t.user],
            [("normal review the cart button", "assistant OUTPUT")],
        )

    def test_no_tools_or_account_fallback(self):
        with (
            patch.dict(
                os.environ,
                {"PATH": os.pathsep.join([".", str(Path.cwd()), "relative"])},
            ),
            self.assertRaisesRegex(RuntimeError, "Install Codex"),
        ):
            astra.command()
        rpc = object.__new__(astra.RPC)
        for kind in ["apiKey", "amazonBedrock", "unknown", None]:
            with (
                patch.object(rpc, "call", return_value={"account": {"type": kind}}),
                self.assertRaises(RuntimeError),
            ):
                rpc.check_login()
        with patch.object(rpc, "call", return_value={"account": {"type": "chatgpt"}}):
            rpc.check_login()
        good = {
            "model": "gpt-6.3-astra",
            "modelProvider": "openai",
            "sandbox": {"type": "readOnly", "networkAccess": False},
            "approvalPolicy": "never",
            "thread": {"id": "a"},
        }
        for key, value in [
            ("modelProvider", "other"),
            ("sandbox", {"type": "readOnly", "networkAccess": True}),
            ("approvalPolicy", "on-request"),
        ]:
            with patch.object(rpc, "call", return_value={**good, key: value}) as call:
                with self.assertRaises(RuntimeError):
                    rpc.run(good["model"], self.home, "PRIVATE", inspect=False)
                self.assertNotIn("PRIVATE", str(call.call_args))
        event = {
            "method": "item/started",
            "params": {
                "threadId": "a",
                "turnId": "t",
                "item": {"type": "commandExecution"},
            },
        }
        with (
            patch.object(
                rpc, "call", side_effect=[good, {"turn": {"id": "t"}}]
            ) as call,
            patch.object(rpc, "read", return_value=event),
        ):
            with self.assertRaisesRegex(RuntimeError, "tool activity"):
                rpc.run(good["model"], self.home, "PRIVATE", inspect=False)
            self.assertFalse(
                call.call_args_list[0].kwargs["config"]["features"]["shell_tool"]
            )

    def test_project_isolation_and_loop(self):
        rpc = MagicMock(model="gpt-6.3-astra")
        rpc.run.return_value = "cart.py displays subtotal only."
        rpc.ask.side_effect = [
            json.dumps(self.ideas),
            "Draft",
            "Final review",
            "NO FINDING",
        ]
        message = astra.live(
            rpc,
            self.home,
            "checkout",
            {"voice": ["PRIVATE HISTORY"]},
            loop=True,
            v11=True,
        )
        self.assertEqual(message, "NO FINDING")
        self.assertNotIn("PRIVATE HISTORY", str(rpc.run.call_args))
        self.assertIn("PRIVATE HISTORY", str(rpc.ask.call_args_list[0]))
        self.assertNotIn("PRIVATE HISTORY", str(rpc.ask.call_args_list[-1]))
        self.assertIn("Final review", str(rpc.ask.call_args_list[-1]))

    def test_sharing_rechecked_before_each_turn(self):
        rpc = object.__new__(astra.RPC)
        rpc.profile = h.Profile(frozenset({"claude"}), allow_drafts=True)
        rpc.profile.save()
        good = {
            "model": "gpt-6.3-astra",
            "modelProvider": "openai",
            "sandbox": {"type": "readOnly"},
            "approvalPolicy": "never",
            "thread": {"id": "test"},
        }
        for changed in [h.Profile(), h.Profile(frozenset({"t3"}), allow_drafts=True)]:
            changed.save()
            with patch.object(rpc, "call", return_value=good) as call:
                with self.assertRaises(RuntimeError):
                    rpc.run(good["model"], self.home, "PRIVATE", inspect=False)
                self.assertEqual(call.call_count, 1)
                self.assertNotIn("PRIVATE", str(call.call_args))

    def test_freeze_resumable_and_order_blind(self):
        h.Profile(frozenset({"codex"}), allow_drafts=True).save()
        folder = evaluate.location("trial")
        evaluate.freeze(folder, [self.inputs], [self.item], 3)
        with self.assertRaises(ValueError):
            evaluate.freeze(folder, [self.inputs], [self.item], 3)
        self.assertEqual(evaluate.read_cases(folder), ([self.inputs], [self.item]))
        with (
            patch.object(
                astra, "server", side_effect=AssertionError("unexpected inference")
            ),
            self.assertRaisesRegex(RuntimeError, "incomplete"),
        ):
            evaluate.run(folder, 1, diagnose=True)
        with self.assertRaises(RuntimeError):
            evaluate.replay(
                folder,
                self.item,
                self.inputs,
                MagicMock(
                    side_effect=[
                        json.dumps(self.ideas),
                        "Original prediction",
                        RuntimeError("paused"),
                    ]
                ),
                True,
            )

        def ask(text, effort):
            if "draft" in text:
                self.assertNotIn(self.item["target"], text)
                return "Updated prediction"
            payload = json.loads(text.splitlines()[-1])
            self.assertEqual(payload["actual"], self.item["target"])
            self.assertNotIn("v10", str(payload))
            if "[conflict," in text:
                return json.dumps(
                    [[int(s.startswith("Original")), 0] for s in payload["forecasts"]]
                )
            return json.dumps(
                [2 if s.startswith("Updated") else 1 for s in payload["forecasts"]]
            )

        r = evaluate.replay(folder, self.item, self.inputs, ask, True)
        self.assertEqual(r["scores"], [1, 2])
        self.assertEqual(r["flags"], [[1, 0], [0, 0]])
        self.assertEqual(r["repeat"], r["scores"])
        with patch.object(
            astra, "server", side_effect=AssertionError("unexpected inference")
        ):
            self.assertEqual(evaluate.run(folder, 1, True)[1], [r])
        self.assertEqual(results.summarize([r], 1)[:6], [1, 1, 0, 0, 0, 1])
        evaluate.save(folder / "scores-0001.json", [77, 77])
        with self.assertRaisesRegex(ValueError, "Invalid scores"):
            evaluate.run(folder, 1, True)
        evaluate.save(folder / "case-0001.json", {})
        with self.assertRaisesRegex(ValueError, "changed"):
            evaluate.read_cases(folder)

    def test_cannot_use_empty_wrong_or_linked_paths(self):
        for name in ("../../private", "C:\\Users", "a/b", "", ".", "two words"):
            with self.assertRaises(ValueError):
                evaluate.location(name)
        (self.home / ".git").touch()
        with self.assertRaises(ValueError):
            evaluate.location("trial")
        with self.assertRaises(ValueError):
            h.private_db(self.data / "private.sqlite3")
        self.assertFalse(self.data.exists())
        (self.home / ".git").unlink()
        folder = evaluate.location("trial")
        with self.assertRaises(ValueError):
            evaluate.freeze(
                folder, [self.inputs, self.inputs], [self.item, self.item], 1
            )
        with self.assertRaises(ValueError):
            evaluate.freeze(
                folder, [dict(self.inputs, other=self.item["target"])], [self.item], 1
            )

    def test_export_streams_long_records_and_handles_utf8_boundaries(self):
        first = {"id": "first", "mapping": {}}
        second = {
            "id": "next",
            "note": ('unicode 🐈, [{\\"}] ' * 12000),
            "values": [True, 2.75e-6, None],
        }
        raw = json.dumps([first, second], ensure_ascii=False).encode("utf-8-sig")
        stream = io.BytesIO(raw)
        reader = h.export_conversations(stream)
        self.assertEqual(next(reader), first)
        self.assertLess(stream.tell(), len(raw))
        self.assertEqual(list(reader), [second])
        path = self.home / "history.zip"
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("conversations-001.json", raw)
            archive.writestr("nested/conversations_002.json", "[{}]")
        self.assertEqual(list(h.chatgpt_records(path)), [first, second, {}])
        for literal in ["true", "false", "null", "-1.004e+06", '"\\u0021"', '"a\\"b"']:
            for offset in range(1, len(literal)):
                prefix = '[{"test":'
                body = prefix + " " * (65536 - len(prefix) - offset) + literal + "}]"
                self.assertEqual(
                    list(h.export_conversations(io.BytesIO(body.encode()))),
                    json.loads(body),
                )

    def test_import_rolls_back_late_error_and_rejects_malformed_arrays(self):
        path = self.home / "chats.json"
        chat = {
            "id": "old",
            "current_node": "one",
            "mapping": {
                "one": {
                    "message": {
                        "author": {"role": "user"},
                        "create_time": 1680000000,
                        "content": {
                            "content_type": "text",
                            "parts": ["Show the total above the cart."],
                        },
                    }
                }
            },
        }
        path.write_text(json.dumps([chat]))
        h.import_chatgpt(path, include_replies=True)
        h.Profile(frozenset({"chatgpt"})).save()
        initial = h.load_rows(), list(f.chatgpt_turns())
        chat["id"] = "new"
        with ZipFile(self.home / "broken.zip", "w") as z:
            z.writestr("conversations-1.json", json.dumps([chat]))
            z.writestr("conversations-2.json", '[{"id":"truncated')
        with self.assertRaises(ValueError):
            h.import_chatgpt(self.home / "broken.zip")
        self.assertEqual(initial, (h.load_rows(), list(f.chatgpt_turns())))
        for invalid in ["", "{}", "[1]", "[]", "[{},]", "[{} {}]", "[{}]x", "[{}"]:
            path.write_text(invalid)
            with self.assertRaises(ValueError):
                h.import_chatgpt(path)
        self.assertEqual(initial, (h.load_rows(), list(f.chatgpt_turns())))

    def test_large_transcript_lines_are_discarded_in_pieces(self):
        class Stream(io.BytesIO):
            def readline(self, size=-1):
                if not 0 < size <= 10:
                    raise AssertionError("unexpected unbounded transcript read")
                return super().readline(size)

        source = Stream(b"first\n" + b"x" * 10000 + b"\n12345678\nlast")
        self.assertEqual(
            list(h.short_lines(source, 9)), [b"first\n", b"12345678\n", b"last"]
        )
        self.assertEqual(list(h.short_lines(Stream(b"z" * 1000), 9)), [])

    def test_active_chat_export_branch_and_opt_out(self):
        def node(role, body, stamp, parent=None, channel=None):
            return {
                "parent": parent,
                "message": {
                    "author": {"role": role},
                    "create_time": stamp,
                    "channel": channel,
                    "content": {"content_type": "text", "parts": [body]},
                },
            }

        chat = {
            "id": "sample",
            "current_node": "c",
            "mapping": {
                "a": node("user", "What should the checkout say?", 1680000000),
                "b": node(
                    "assistant", "Keep the total visible at checkout.", 1680000001, "a"
                ),
                "hidden": node(
                    "assistant", "EXCLUDED ANALYSIS", 1680000002, "b", "analysis"
                ),
                "other": node(
                    "assistant", "NEVER SHOW THIS ALTERNATIVE", 1680000003, "a"
                ),
                "c": node(
                    "user",
                    "I want to make the total more visible when the user actually checks out.",
                    1680000004,
                    "hidden",
                ),
            },
        }
        chat["mapping"]["alternate"] = node(
            "user", "I no longer want to use this message.", 1680000004, "a"
        )
        path = self.home / "chats.json"
        path.write_text(json.dumps([chat]))
        h.import_chatgpt(path, include_replies=True)
        turns = list(f.chatgpt_turns())
        self.assertEqual(len(turns), 2)
        self.assertEqual(turns[0].answer, "Keep the total visible at checkout.")
        h.Profile(frozenset({"chatgpt"})).save()
        self.assertNotIn("I no longer want", str(h.collect(h.load_rows())))
        self.assertNotIn("NEVER SHOW", str(turns))
        h.import_chatgpt(path)
        self.assertEqual(list(f.chatgpt_turns()), [])

    def test_codex_rollout_without_state(self):
        tid = "12345678-1234-1234-1234-123456789abc"
        folder = hc.HOME / "sessions"
        folder.mkdir(parents=True)
        events = [
            {
                "type": "session_meta",
                "payload": {"id": tid, "source": "cli", "cwd": "."},
            },
            {
                "type": "event_msg",
                "timestamp": "2025-05-01T00:00:00Z",
                "payload": {
                    "type": "user_message",
                    "message": "Review the subtotal on the cart page.",
                },
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "agent_message",
                    "phase": "commentary",
                    "message": "Not final",
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "Shipping is hidden until the last step.",
                        }
                    ],
                },
            },
            {
                "type": "event_msg",
                "timestamp": "2025-05-02T00:00:00Z",
                "payload": {
                    "type": "user_message",
                    "message": "My password: synthetic-example-value",
                },
            },
        ]
        path = folder / f"rollout-{tid}.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events))
        counts = hc.harvest(hc.HOME, h.CODEX)
        self.assertEqual(counts["messages"], 1)
        turns = list(f.codex_turns())
        self.assertEqual(turns[0].answer, "Shipping is hidden until the last step.")
        self.assertEqual(turns[-1].user, "")
        self.assertNotIn(b"synthetic-example-value", h.CODEX.read_bytes())

    def test_antigravity_explicit_inputs_only(self):
        root = self.home / ".gemini/antigravity-cli"
        folder = root / "brain/session-1/.system_generated/logs"
        folder.mkdir(parents=True)
        text = "Move the buy button onto the first page."
        (root / "history.jsonl").write_text(
            json.dumps(
                {
                    "conversationId": "session-1",
                    "display": text,
                    "timestamp": 1690000000000,
                }
            )
        )
        events = [
            {
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": "HOST " + text,
            },
            {
                "source": "MODEL",
                "type": "GENERIC",
                "status": "DONE",
                "content": "tool data",
            },
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "content": "The button is now on the first page.",
                "thinking": "private",
            },
        ]
        (folder / "transcript.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events)
        )
        turns = list(f.antigravity_turns())
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].user, text)
        self.assertEqual(turns[0].answer, events[-1]["content"])
        self.assertNotIn("private", str(turns))

    def test_one_case_per_thread_and_prior_only(self):
        groups = {}
        for name in ("red", "blue", "old"):
            tid = "claude:" + name
            groups[tid] = [
                f.Turn(
                    tid,
                    "2025-01-01",
                    "Look at this cart.",
                    "The price changes when shipping is added after the payment confirmation.",
                ),
                f.Turn(
                    tid,
                    "2025-01-02",
                    f"I think we should put the full total on the {name} button in the cart.",
                    "",
                ),
                f.Turn(
                    tid,
                    "2025-01-03",
                    "Future detail never visible to the reviewer.",
                    "",
                ),
            ]
        rows = [
            (
                "Claude",
                "old",
                "2024-12-01",
                "",
                "Always show price and shipping in the cart.",
            ),
            ("Claude", "old", "2025-01-04", "", "Future cart checkout detail."),
            (
                "Claude",
                "blue",
                "2024-11-01",
                "",
                "Earlier but in a held out conversation about the cart.",
            ),
        ]
        old = self.home / "prev.json"
        old.write_text(
            json.dumps([{"thread": "claude:old", "target": "Other previous target."}])
        )
        with (
            patch.object(sample, "conversations", return_value=groups),
            patch.object(h, "load_rows", return_value={"Claude": rows}),
        ):
            contexts, gold = sample.prepare(2, [old], 123, True)
            with self.assertRaisesRegex(ValueError, "Found 2"):
                sample.prepare(3, [old], 123, True)
        self.assertEqual(len({x["thread"] for x in gold}), 2)
        self.assertNotIn("Future", str(contexts))
        self.assertNotIn("held out", str(contexts))
        self.assertIn("Always show", str(contexts))
        for row in gold:
            self.assertNotIn(row["target"], str(contexts))

    def test_judge_rejects_bad_labels_and_deduplicates(self):
        for invalid in ["[true,0]", "[1,2]", "[[1,1],[0,1]]", "[0]"]:
            with self.assertRaises(workflow.InvalidResponse):
                evaluate.answers(
                    ["a", "a"], "test", MagicMock(return_value=invalid), 10, flags=True
                )
        with self.assertRaises(workflow.InvalidResponse):
            evaluate.answers(
                ["a", "b"], "test", MagicMock(return_value="[0,0]"), 10, flags=True
            )
        with self.assertRaises(RuntimeError):
            evaluate.answers(["a", "b"], "test", MagicMock(return_value="[3,1]"), 21)
        mock = MagicMock(return_value="[1]")
        self.assertEqual(evaluate.answers(["a", "a"], "test", mock, 20), [1, 1])
        mock.assert_called_once()
        self.assertEqual(evaluate.answers(["null", "null"], "test", mock, 32), [0, 0])
        mock.assert_called_once()

    def test_results_are_offline_and_escaped(self):
        folder = evaluate.location("trial")
        evaluate.freeze(folder, [self.inputs], [self.item], 3)
        for k in ["v10", "v11"]:
            evaluate.save(folder / f"{k}-0001.json", "</script><img src=bad> ü")
        evaluate.save(folder / "method.json", {"model": "test"})
        r = {
            "id": 1,
            "source": "sample",
            "kind": "paired",
            "words": [5, 5],
            "scores": [1, 1],
            "flags": [[0, 0], [0, 0]],
            "repeat": [1, 1],
        }
        with contextlib.redirect_stdout(io.StringIO()):
            results.write(folder, [r], [self.inputs])
        summary = (folder / "Results.md").read_text(encoding="utf8")
        self.assertIn("Every pair agreed", summary)
        self.assertNotIn("+0.0 to +0.0", summary)
        html = (folder / "Review.html").read_text(encoding="utf8")
        self.assertNotIn("</script><img", html)
        self.assertNotIn(self.item["target"], html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("__CASES__", html)
        if os.name == "posix":
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            for file in folder.iterdir():
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
