"""Test the installed assistant-facing flow with synthetic data and a mock provider."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from test_install import ROOT, InstalledFixture


class Onboarding(InstalledFixture):
    def install_from_checkout(self, *args, **env):
        p = self.call("--onboard", *args, script=ROOT / "install.py", **env)
        return json.loads(p.stdout)

    def cli_history(self):
        path = self.home / ".gemini/antigravity-cli/history.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "display": "CLI_MARKER Please put the account cost on the button.",
                    "conversationId": "session-1",
                    "timestamp": 1670000000000,
                }
            )
            + "\n"
        )

    def test_empty_install_and_resume(self):
        self.history()
        self.cli_history()
        before = self.install_from_checkout("--hosts", "codex", DENY_TURNS="1")
        self.assertEqual(before["installed"], ["codex"])
        self.assertEqual(before["skill"], "second-you")
        self.assertEqual(before["next"], "configure")
        self.assertEqual(before["detected_sources"], ["antigravity", "claude"])
        self.assertEqual(before["sources"], [])
        self.assertFalse(before["allow_drafts"])
        self.assertEqual(
            before["provider"], {"status": "ready", "model": "gpt-6.10-astra"}
        )
        guide = Path(before["guide"])
        self.assertEqual(
            guide.read_text(encoding="utf8"),
            (ROOT / "SETUP.md").read_text(encoding="utf8"),
        )
        self.assertIn(
            (guide.parent / "scripts/onboard.py").as_posix(), before["onboard_command"]
        )
        self.assertFalse((self.home / ".claude/skills/second-you").exists())
        self.assertFalse((self.codex / "second-you").exists())
        self.assertNotIn("MARKER", str(before))
        self.assertEqual(self.onboard("status")["next"], "configure")
        self.assertEqual(json.loads(self.call("--status").stdout)["user_examples"], 0)
        self.assertFalse(self.data.exists())
        self.assertIn("Setup required", self.call(fail=True, PATH="").stderr)
        self.onboard("configure", "--sources", "claude", "--local-only", DENY_TURNS="1")
        self.onboard("teach", stdin='{"preference":"Keep it brief."}')
        after = self.install_from_checkout(
            "--name", "sample-review", "--offline", PATH=""
        )
        self.assertTrue(after["has_preference"])
        self.assertEqual(after["provider"], {"status": "unchecked"})
        self.assertEqual(after["sources"], ["claude"])
        self.assertFalse(after["allow_drafts"])
        self.assertNotIn("Keep it brief", str(after))
        self.assertEqual(after["next"], "status")

    def test_no_model_fallback(self):
        for env, expected in [
            ({"PATH": ""}, "needs_codex"),
            ({"LOGIN_TYPE": "apiKey"}, "needs_chatgpt_login"),
            ({"HIDE_ASTRA": "1"}, "needs_astra"),
        ]:
            with self.subTest(provider=expected):
                report = self.onboard("start", DENY_TURNS="1", **env)
                self.assertEqual(report["provider"], {"status": expected})
        self.assertFalse(self.data.exists())

    def test_no_sources_wait_for_normal_use_without_enabling_anything(self):
        initial = self.install_from_checkout("--name", "sample-review", "--offline")
        self.assertEqual(initial["next"], "no_sources")
        self.assertFalse(initial["configured"])
        self.assertFalse(self.data.exists())
        self.history()
        found = self.onboard("start", "--offline")
        self.assertEqual(found["next"], "configure")
        self.assertEqual(found["detected_sources"], ["claude"])
        self.assertEqual(found["sources"], [])
        self.assertFalse(self.data.exists())

    def test_first_review_uses_normal_feedback_without_a_trial(self):
        # A source can be authorized before its first usable conversation.
        log = self.home / "model-turns.txt"
        self.env["TURN_LOG"] = str(log)
        empty = self.onboard("configure", "--sources", "claude", "--allow-drafts")
        self.assertEqual(empty["next"], "no_history")
        self.assertFalse(empty["has_example"] or empty["has_preference"])
        self.assertIn("No usable local history", self.call(fail=True).stderr)
        self.history()
        ready = self.onboard("status")
        self.assertEqual(ready["next"], "ready")
        self.assertFalse(ready["practice_completed"])
        self.assertFalse(log.exists())
        self.assertFalse((self.data / "evaluations").exists())

        # Later, a new, naturally occurring correction is present in a chat.
        # No command to teach, rate, rescan or opt in again precedes this review.
        thread = self.home / ".claude/projects/test/later.jsonl"
        correction = "Can we show the final cost before saving the invoice? The delivery fee needs to be visible."
        dialogue = [
            ("user", "Check the delivery fee on our invoice page."),
            (
                "assistant",
                "The invoice page currently shows a subtotal before saving. The delivery fee appears in the confirmation dialog.",
            ),
            ("user", correction),
        ]
        thread.write_text(
            "".join(
                json.dumps(
                    {
                        "type": role,
                        "timestamp": f"2025-03-0{i}T11:00:00Z",
                        "sessionId": "later",
                        "message": {"content": [{"type": "text", "text": text}]},
                    }
                )
                + "\n"
                for i, (role, text) in enumerate(dialogue, 1)
            ),
            encoding="utf8",
        )
        draft = self.call(
            "--focus",
            "invoice delivery fee",
            EXPECT='"feedback": "' + correction + '"',
            FORBID="Fictional spreadsheet app",
        )
        self.assertEqual(draft.stdout.strip(), "Checkout needs a total.")
        self.assertEqual(log.read_text().splitlines(), ["high", "low", "high"])
        resumed = self.onboard("status")
        self.assertEqual(resumed["next"], "ready")
        self.assertFalse(
            resumed["practice_completed"]
            or resumed["has_example"]
            or resumed["has_preference"]
        )
        self.assertFalse((self.data / "evaluations").exists())

    def test_source_choice_covers_caches_private_preview_and_replay(self):
        self.history()
        self.cli_history()
        first = self.onboard(
            "configure", "--sources", "antigravity", "--local-only", PATH=""
        )
        self.assertEqual(first["unique_by_source"], {"antigravity": 1})
        self.assertEqual(first["next"], "local_only")
        self.assertFalse((self.data / "claude.sqlite3").exists())
        self.assertFalse((self.data / "codex.sqlite3").exists())
        chosen = self.onboard(
            "configure", "--sources", "claude", "--allow-drafts", DENY_TURNS="1"
        )
        self.assertEqual(chosen["unique_messages"], 4)
        self.assertEqual(chosen["conversations"], 2)
        self.assertEqual(chosen["next"], "ready")
        self.assertNotIn("MARKER", str(chosen))
        self.assertTrue((self.data / "claude.sqlite3").is_file())
        log = self.home / "turns.txt"
        result = self.onboard(
            "practice",
            PRACTICE_ONLY="1",
            TURN_LOG=str(log),
            EXPECT="I want the final cost on the",
            FORBID="CLI_MARKER",
        )
        self.assertEqual(log.read_text().splitlines(), ["low", "high"])
        self.assertEqual(result["next"], "ready")
        self.assertIn("12 MB", result["scenario"])
        self.assertNotIn("MARKER", str(result))
        self.onboard("configure", "--sources", "antigravity", "--allow-drafts")
        preview = self.call("--preview", "--focus", "order button cost").stdout
        self.assertIn("CLI_MARKER", preview)
        self.assertNotIn("HISTORY_MARKER", preview)
        self.assertEqual(json.loads(preview)["edits"], [])
        self.assertEqual(json.loads(self.call("--status").stdout)["feedback_chains"], 0)
        p = self.call("prepare", "old", "--count", "1", script="evaluate.py", fail=True)
        self.assertIn("Found 0 eligible", p.stderr)
        self.onboard("configure", "--sources", "none", "--allow-drafts")
        self.assertIn(
            "No usable", self.onboard("practice", fail=True, PATH="")["error"]
        )
        self.assertIn("No usable", self.call("--preview", fail=True).stderr)

    def test_cold_start_correction_and_forgetting(self):
        report = self.onboard("configure", "--sources", "none", "--local-only")
        self.assertEqual(report["next"], "local_only")
        example = (
            "CALIBRATION_MARKER Can we make it $51 upfront? I’d keep the breakdown."
        )
        preference = "Lead with the concrete change."
        result = self.onboard(
            "teach", stdin=json.dumps({"example": example}, ensure_ascii=False)
        )
        self.assertTrue(result["has_example"])
        self.assertFalse(result["has_preference"])
        self.assertEqual(result["next"], "local_only")
        self.assertNotIn("CALIBRATION_MARKER", str(result))
        self.assertIn("disabled", self.onboard("practice", PATH="", fail=True)["error"])
        for mode in [[], ["--loop"], ["--v11"]]:
            self.assertIn("Local-only", self.call(*mode, PATH="", fail=True).stderr)
        self.assertEqual(self.onboard("configure", "--allow-drafts")["next"], "ready")
        draft = self.onboard("practice", EXPECT=example, PRACTICE_ONLY="1")
        self.assertTrue(draft["draft"])
        self.assertNotIn("CALIBRATION_MARKER", str(draft))
        saved = self.onboard("teach", stdin=json.dumps({"preference": preference}))
        self.assertEqual(saved["next"], "ready")
        self.assertTrue(self.onboard("start", "--offline")["practice_completed"])
        self.assertEqual(self.onboard("status")["next"], "ready")
        self.call("--focus", "checkout", EXPECT=preference)
        preview = json.loads(self.call("--preview").stdout)
        self.assertEqual(preview["user_writing_example"], example)
        self.assertEqual(preview["user_review_preference"], preference)
        self.assertEqual(preview["eligible_count"], 0)
        self.onboard("teach", stdin='{"example":"A different way to say this."}')
        self.onboard("practice", EXPECT=preference, FORBID="CALIBRATION_MARKER")
        self.assertFalse(self.onboard("forget", "example")["has_example"])
        self.onboard("forget", "both")
        self.assertEqual(self.onboard("status")["next"], "no_history")
        self.assertIn("No usable", self.call("--preview", fail=True).stderr)
        self.assertEqual([p.name for p in self.data.iterdir()], ["profile.sqlite3"])
        if os.name == "posix":
            self.assertEqual(
                (self.data / "profile.sqlite3").stat().st_mode & 0o777, 0o600
            )

    def test_bad_input_never_echoes_or_overwrites(self):
        self.onboard("configure", "--sources", "none", "--local-only")
        previous = "A valid preference stays."
        self.onboard("teach", stdin=json.dumps({"preference": previous}))
        for raw in [
            "not JSON MARKER",
            '["MARKER"]',
            '{"example":""}',
            '{"allow_drafts":true}',
            '{"preference":null}',
            '{"example":123}',
            '{"preference":"MARKER my password is fictitious"}',
            '{"preference":"MARKER 1111 1111 1111 1111"}',
            '{"example":"MARKER I want https://example.org"}',
            json.dumps({"preference": "MARKER " * 3000}),
        ]:
            response = self.onboard("teach", stdin=raw, fail=True)
            self.assertNotIn("MARKER", str(response))
        self.onboard(
            "configure", "--sources", "none", "claude", "--allow-drafts", fail=True
        )
        self.onboard("configure", "--sources", "chatgpt", "--allow-drafts", fail=True)
        self.assertEqual(
            json.loads(self.call("--preview").stdout)["user_review_preference"],
            previous,
        )
        self.assertFalse(self.onboard("status")["allow_drafts"])
        with closing(sqlite3.connect(self.data / "profile.sqlite3")) as db, db:
            db.execute("update profile set sources='[\"unknown\"]'")
        self.assertIn("error", self.onboard("start", "--offline", fail=True))
        self.assertIn("Invalid history", self.call("--status", fail=True).stderr)

    def test_abstention_and_provider_errors(self):
        self.history()
        self.onboard("configure", "--sources", "claude", "--allow-drafts")
        result = self.onboard("practice", ABSTAIN="1")
        self.assertIsNone(result["draft"])
        self.assertEqual(result["next"], "abstained")
        for env in [{"REROUTE": "1"}, {"LOGIN_TYPE": "apiKey"}, {"HIDE_ASTRA": "1"}]:
            result = self.onboard("practice", fail=True, **env)
            self.assertIn("error", result)
            self.assertNotIn("draft", result)
            self.assertNotIn("MARKER", str(result))
        self.assertFalse(self.onboard("status")["practice_completed"])

    def test_old_cache_and_mirrored_t3_sessions_do_not_bypass_selection(self):
        self.data.mkdir()
        cache = self.data / "codex.sqlite3"
        with closing(sqlite3.connect(cache)) as db, db:
            db.execute("create table messages(thread,ts,project,text)")
            db.execute(
                "insert into messages values('old','','','MIRROR Old feedback came from a wrapper.')"
            )
        self.assertEqual(json.loads(self.call("--status").stdout)["user_examples"], 0)
        state = self.codex / "state_1.sqlite"
        state.write_bytes(b"broken session database")
        report = self.onboard("configure", "--sources", "codex", "--allow-drafts")
        self.assertEqual(report["refresh_failed"], ["codex"])
        self.assertEqual(report["next"], "no_history")
        self.assertEqual(report["unique_messages"], 0)
        state.unlink()
        folder = self.codex / "sessions"
        folder.mkdir()
        for i, origin in enumerate(["cli", "T3 Code"]):
            tid = f"00000000-0000-0000-0000-{i:012d}"
            events = [
                {
                    "type": "session_meta",
                    "payload": {"id": tid, "source": "cli", "originator": origin},
                },
                {
                    "type": "event_msg",
                    "timestamp": "2025-04-01T00:00:00Z",
                    "payload": {
                        "type": "user_message",
                        "message": f"Can we review this request from {origin}?",
                    },
                },
            ]
            with (folder / f"rollout-{tid}.jsonl").open("w", encoding="utf8") as fp:
                fp.write(json.dumps(events[0]) + "\n")
                fp.write('{"type":"attachment","data":"' + "x" * 1100000 + '"}\n')
                fp.write(json.dumps(events[1]) + "\n")
        self.assertEqual(self.onboard("status")["unique_by_source"], {"codex": 1})
        preview = self.call("--preview").stdout
        self.assertIn("request from cli", preview)
        self.assertNotIn("T3 Code", preview)
        self.assertNotIn("MIRROR", preview)

    def test_incompatible_source_does_not_hide_working_source(self):
        self.history()
        folder = self.home / ".t3/userdata"
        folder.mkdir(parents=True)
        (folder / "statev2.sqlite").write_bytes(b"unsupported format")
        report = self.onboard("configure", "--sources", "t3", "claude", "--local-only")
        self.assertEqual(report["refresh_failed"], ["t3"])
        self.assertEqual(report["unique_by_source"], {"claude": 4, "t3": 0})
        self.assertEqual(report["next"], "local_only")

    def test_export_only(self):
        export = self.home / "chat export.json"
        export.write_text(
            json.dumps(
                [
                    {
                        "id": "example",
                        "current_node": "reply",
                        "mapping": {
                            "request": {
                                "message": {
                                    "author": {"role": "user"},
                                    "create_time": 1670000000,
                                    "content": {
                                        "content_type": "text",
                                        "parts": [
                                            "EXPORT_MARKER Put the total on the button."
                                        ],
                                    },
                                }
                            },
                            "reply": {
                                "parent": "request",
                                "message": {
                                    "author": {"role": "assistant"},
                                    "create_time": 1670000001,
                                    "content": {
                                        "content_type": "text",
                                        "parts": ["A synthetic assistant response."],
                                    },
                                },
                            },
                        },
                    }
                ]
            )
        )
        self.history()
        args = ["configure", "--sources", "chatgpt", "--import-chatgpt", str(export)]
        report = self.onboard(*args, "--local-only")
        self.assertEqual(report["unique_by_source"], {"chatgpt": 1})
        self.assertNotIn("MARKER", str(report))

        def answers():
            with closing(sqlite3.connect(self.data / "chatgpt.sqlite3")) as db:
                return db.execute("select answer from turns").fetchall()

        self.assertFalse(answers())
        self.onboard(*args, "--include-replies", "--allow-drafts")
        self.assertEqual(answers(), [("A synthetic assistant response.",)])
        export.write_text("invalid")
        self.onboard(*args, "--local-only", fail=True)
        self.assertTrue(self.onboard("status")["allow_drafts"])
        self.onboard("practice", EXPECT="EXPORT_MARKER", FORBID="HISTORY_MARKER")
        self.assertFalse((self.data / "claude.sqlite3").exists())

    def test_replay_respects_consent_and_ignores_later_corrections(self):
        self.history()
        self.onboard("configure", "--sources", "claude", "--local-only")
        self.onboard(
            "teach", stdin='{"preference":"CALIBRATION_MARKER Show the total."}'
        )
        self.call("prepare", "trial", "--count", "1", script="evaluate.py")
        run = self.data / "evaluations/trial"
        self.assertNotIn(
            "CALIBRATION_MARKER", (run / "case-0001.json").read_text(encoding="utf8")
        )
        for action in ["run", "diagnose"]:
            p = self.call(action, "trial", script="evaluate.py", PATH="", fail=True)
            self.assertIn("Local-only", p.stderr)
        self.onboard("configure", "--sources", "none", "--allow-drafts")
        p = self.call("run", "trial", script="evaluate.py", PATH="", fail=True)
        self.assertIn("choices changed", p.stderr)
        self.assertFalse((run / "method.json").exists())
