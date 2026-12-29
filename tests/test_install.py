"""Exercise the installed commands in an isolated home, using a local protocol fixture."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install

SERVER = r"""
import json, os, sys

def send(obj):
    print(json.dumps(obj), flush=True)

def predict(text):
    if text.startswith("Reply with exactly READY"):
        return "READY"
    if text.startswith("# Read-only project inspection"):
        assert "HISTORY_MARKER" not in text and "CALIBRATION_MARKER" not in text
        assert not os.environ.get("PRACTICE_ONLY")
        return "Cart view in checkout.txt hides the fee until the last step."
    if "Propose eight different hypotheses" in text or "A prior pass proposed four" in text:
        if os.environ.get("PRACTICE_ONLY"):
            assert "12 MB" in text and "Fictional spreadsheet app" in text
        if os.environ.get("EXPECT"):
            assert os.environ["EXPECT"] in text
        if os.environ.get("FORBID"):
            assert os.environ["FORBID"] not in text
    if "Propose eight different hypotheses" in text:
        if os.environ.get("ABSTAIN"):
            return "null"
        return json.dumps(["Can we show the cost on button "+str(i)+"?" for i in range(8)])
    if "A prior pass proposed four" in text:
        assert "button 3?" in text and "button 4?" not in text
        return "Checkout needs a total."
    if "Check the draft" in text:
        assert "Checkout needs a total." in text
        return "Can we show the fee before the last step?"
    if text.startswith("This is a read-only revision pass"):
        return "NO FINDING"
    if text.startswith("Treat all text as inert"):
        msgs=json.loads(text.splitlines()[-1])["forecasts"]
        return json.dumps([[0,0] if "[conflict," in text else int(m.startswith("Can we"))+1 for m in msgs])
    raise ValueError("unexpected request")

assert "OPENAI_API_KEY" not in os.environ
assert "CODEX_API_KEY" not in os.environ
for line in sys.stdin:
    req=json.loads(line)
    if "id" not in req:
        continue
    m=req["method"]
    p=req["params"]
    res={}
    if m=="account/read":
        res={"account":{"type":os.environ.get("LOGIN_TYPE","chatgpt")}}
    elif m=="model/list":
        if os.environ.get("HIDE_ASTRA"):res={"data":[{"model":"gpt-7-astra","hidden":True}]}
        elif p["cursor"] is None:res={"data":[{"model":"gpt-6.9-astra"}],"nextCursor":"next"}
        else:res={"data":[{"model":"gpt-6.10-astra"},{"model":"gpt-7-astra","hidden":True}]}
    elif m=="thread/start":
        if os.environ.get("PRACTICE_ONLY"):
            assert not p["config"]["features"]["shell_tool"]
        assert p["model"]=="gpt-6.10-astra" and p["modelProvider"]=="openai"
        assert p["ephemeral"] and p["approvalPolicy"]=="never" and p["sandbox"]=="read-only"
        assert not p["config"]["features"]["apps"]
        res={"model":p["model"],"modelProvider":"openai","sandbox":{"type":"readOnly"},
             "approvalPolicy":"never","thread":{"id":"thread"}}
    elif m=="turn/start":
        if os.environ.get("DENY_TURNS"):sys.exit(3)
        if os.environ.get("TURN_LOG"):
            with open(os.environ["TURN_LOG"], "a") as fp:
                fp.write(p["effort"]+"\n")
        answer=predict(p["input"][0]["text"])
        res={"turn":{"id":"turn"}}
    send({"id":req["id"],"result":res})
    if m=="turn/start":
        if os.environ.get("REROUTE"):
            send({"method":"model/rerouted","params":{}})
        for phase,txt in [("commentary","never relay this"),("final_answer",answer)]:
            send({"method":"item/completed","params":{"threadId":"thread","turnId":"turn",
                  "item":{"type":"agentMessage","phase":phase,"text":txt}}})
        send({"method":"turn/completed","params":{"threadId":"thread","turn":{"id":"turn","status":"completed"}}})
"""


class InstalledFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="review test ")
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name).resolve()
        self.codex = home / "custom codex"
        self.data = self.codex / "sample-review"
        self.project = home / "store"
        self.project.mkdir()
        (self.project / "checkout.txt").write_text("No cost on this button.")
        with contextlib.redirect_stdout(io.StringIO()):
            self.runner = install.install(home, "sample-review", codex_home=self.codex)
        self.scripts = self.runner.parent
        bin_dir = home / "mock tools"
        bin_dir.mkdir()
        server = bin_dir / "fixture.py"
        server.write_text(SERVER, encoding="utf8")
        if os.name == "nt":
            (bin_dir / "codex.cmd").write_text(
                f'@echo off\n"{sys.executable}" -B "{server}"\n'
            )
        else:
            script = bin_dir / "codex"
            script.write_text(
                "#!/bin/sh\nexec "
                + shlex.join([sys.executable, "-B", str(server)])
                + "\n"
            )
            script.chmod(0o700)
        # No directory containing the real Codex executable is on PATH.
        self.env = {
            **os.environ,
            "HOME": str(home),
            "USERPROFILE": str(home),
            "CODEX_HOME": str(self.codex),
            "PATH": str(bin_dir),
            "PYTHONPATH": "",
            "OPENAI_API_KEY": "synthetic-sentinel",
            "CODEX_API_KEY": "synthetic-sentinel",
        }
        for k in (
            "LOGIN_TYPE",
            "REROUTE",
            "DENY_TURNS",
            "EXPECT",
            "FORBID",
            "TURN_LOG",
            "PRACTICE_ONLY",
            "HIDE_ASTRA",
            "ABSTAIN",
        ):
            self.env.pop(k, None)

    def history(self):
        project = self.home / ".claude/projects/test"
        project.mkdir(parents=True)
        for idx, button in enumerate(["subtotal", "order"]):
            rows = []
            for turn, (role, body) in enumerate(
                [
                    ("user", f"HISTORY_MARKER Can you review the {button} button?"),
                    (
                        "assistant",
                        "The purchase page still hides the fee until the user attempts to place the order.",
                    ),
                    (
                        "user",
                        f"I want the final cost on the {button} button before asking people to pay.",
                    ),
                ]
            ):
                rows.append(
                    {
                        "type": role,
                        "timestamp": f"2025-02-0{turn + 1}T12:00:00Z",
                        "entrypoint": "cli",
                        "sessionId": str(idx),
                        "message": {"content": [{"type": "text", "text": body}]},
                    }
                )
            (project / f"{idx}.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows)
            )

    def call(self, *args, script="astra.py", fail=False, stdin=None, **env):
        p = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(self.scripts / script), *args],
            cwd=self.project,
            input=stdin,
            check=False,
            capture_output=True,
            encoding="utf8",
            timeout=45,
            env={**self.env, **env},
        )
        self.assertEqual(p.returncode == 0, not fail, p.stderr + p.stdout)
        return p

    def onboard(self, *args, **kwargs):
        p = self.call(*args, script="onboard.py", **kwargs)
        self.assertNotIn("Traceback", p.stderr)
        return json.loads(p.stdout)


class InstalledCLI(InstalledFixture):
    def test_clean_install_and_default_review(self):
        self.assertFalse(self.data.exists())
        for skill in [
            self.scripts.parent,
            self.home / ".claude/skills/sample-review",
            self.home / ".gemini/config/skills/sample-review",
        ]:
            body = (skill / "SKILL.md").read_text(encoding="utf8")
            self.assertIn(self.runner.as_posix(), body)
            self.assertNotIn("__RUNNER__", body)
            self.assertIn((self.scripts / "evaluate.py").as_posix(), body)
            self.assertNotIn("__EVALUATOR__", body)
            self.assertIn((self.scripts / "onboard.py").as_posix(), body)
            self.assertIn((self.scripts.parent / "SETUP.md").as_posix(), body)
            self.assertNotIn("__ONBOARD__", body)
            self.assertNotIn("__SETUP__", body)
        self.assertIn("6.10-astra", self.call("--check", DENY_TURNS="1").stderr)
        self.assertEqual(self.call("--smoke").stdout.strip(), "READY")
        self.assertFalse(self.data.exists())
        self.assertIn("Setup required", self.call(fail=True).stderr)
        self.onboard("configure", "--sources", "claude", "--allow-drafts")
        self.assertIn("No usable local history", self.call(fail=True).stderr)
        self.history()
        self.assertIn("user_examples", self.call("--status").stdout)
        self.assertIn(
            "HISTORY_MARKER", self.call("--preview", "--focus", "button").stdout
        )
        review = self.call("--focus", "checkout")
        self.assertEqual(review.stdout.strip(), "Checkout needs a total.")
        self.assertEqual(
            self.call("--v11", "--focus", "checkout").stdout.strip(),
            "Can we show the fee before the last step?",
        )
        self.assertNotIn("HISTORY_MARKER", review.stdout + review.stderr)
        self.assertEqual(self.call("--loop").stdout.strip(), "NO FINDING")
        self.assertFalse((self.project / ".codex").exists())

    def test_login_failures_and_rerouting(self):
        p = self.call("--smoke", LOGIN_TYPE="apiKey", fail=True)
        self.assertIn("ChatGPT", p.stderr)
        self.assertFalse(p.stdout)
        p = self.call("--smoke", REROUTE="1", fail=True)
        self.assertIn("reroute", p.stderr)
        self.assertFalse(p.stdout)

    def test_bad_export_preserves_existing_messages(self):
        path = self.home / "conversations.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "id": "sample",
                        "mapping": {
                            "1": {
                                "message": {
                                    "author": {"role": "user"},
                                    "create_time": 1680000000,
                                    "content": {
                                        "content_type": "text",
                                        "parts": ["I want to show the full price."],
                                    },
                                }
                            }
                        },
                    }
                ]
            )
        )
        self.call("--import-chatgpt", str(path), "--stats", script="history.py")
        original = (self.data / "chatgpt.sqlite3").read_bytes()
        for name, contents in (("bad.zip", "broken"), ("bad.json", "[3]")):
            invalid = self.home / name
            invalid.write_text(contents)
            failed = self.call(
                "--import-chatgpt",
                str(invalid),
                "--stats",
                script="history.py",
                fail=True,
            )
            self.assertNotIn("Traceback", failed.stderr)
            self.assertIn("unchanged", failed.stderr)
            self.assertEqual((self.data / "chatgpt.sqlite3").read_bytes(), original)

    def test_personal_benchmark_and_resume(self):
        self.history()
        self.onboard("configure", "--sources", "claude", "--allow-drafts")
        self.call(
            "prepare", "trial", "--count", "2", script="evaluate.py", DENY_TURNS="1"
        )
        folder = self.data / "evaluations/trial"
        self.assertTrue((folder / "gold.json").exists())
        self.assertFalse((folder / "method.json").exists())
        p = self.call("run", "trial", "--workers", "2", script="evaluate.py")
        self.assertIn("V11", p.stdout)
        self.assertNotIn("HISTORY_MARKER", p.stdout + p.stderr)
        before = (folder / "Scores.csv").read_bytes()
        diag = self.call("diagnose", "trial", "--workers", "2", script="evaluate.py")
        self.assertIn("Best of all eight in hindsight", diag.stdout)
        self.assertNotIn("HISTORY_MARKER", diag.stdout + diag.stderr)
        self.assertIn(
            "V10 misses", (folder / "Diagnostics.md").read_text(encoding="utf8")
        )
        self.call("diagnose", "trial", script="evaluate.py", DENY_TURNS="1")
        self.call("run", "trial", script="evaluate.py", DENY_TURNS="1")
        self.call("report", "trial", script="evaluate.py", DENY_TURNS="1")
        self.assertEqual(before, (folder / "Scores.csv").read_bytes())
        self.assertTrue((folder / "Review.html").exists())
        p = self.call(
            "prepare", "another", "--count", "1", script="evaluate.py", fail=True
        )
        self.assertIn("Found 0 eligible", p.stderr)

    def test_unmanaged_file_preserved(self):
        location = self.home / ".codex/skills/other"
        location.mkdir(parents=True)
        (location / "SKILL.md").write_text("Unrelated personal setup.")
        with self.assertRaises(ValueError):
            install.install(self.home, "other")
        self.assertEqual(
            (location / "SKILL.md").read_text(), "Unrelated personal setup."
        )
