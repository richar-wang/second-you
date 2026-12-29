"""Install a shared Codex reviewer with small host skill files. No dependency downloads."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = [
    "astra.py",
    "history.py",
    "onboard.py",
    "feedback.py",
    "harvest_codex.py",
    "benchmark.py",
    "workflow.py",
    "sample.py",
    "evaluate.py",
    "results.py",
]
MARKER = "<!-- installed by second-you -->"


def command(runner):
    exe = Path(sys.executable).resolve().as_posix()
    if sys.platform == "win32":

        def quote(s):
            return "'" + s.replace("'", "''") + "'"

        return "& " + quote(exe) + " -B -X utf8 " + quote(runner.as_posix())
    return shlex.quote(exe) + " -B -X utf8 " + shlex.quote(runner.as_posix())


def install(
    home,
    name="second-you",
    hosts=("codex", "claude", "agy"),
    replace=False,
    codex_home=None,
    *,
    quiet=False,
):
    if sys.version_info < (3, 11):  # noqa: UP036 - validate the installing interpreter
        raise ValueError("Use Python 3.11 or newer.")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("Use a short lowercase skill name with optional hyphens.")
    if name in {
        "skills",
        "sessions",
        "plugins",
        "rules",
        "log",
        "cache",
        "tmp",
        "memories",
        "vendor",
    }:
        raise ValueError("That name is reserved by Codex. Choose another skill name.")
    source = ROOT / "skill"
    base = (codex_home or home / ".codex") / "skills" / name
    runner = base / "scripts/astra.py"
    folders = {
        "codex": base,
        "claude": home / ".claude/skills" / name,
        "agy": home / ".gemini/config/skills" / name,
    }
    hosts = set(hosts) | {"codex"}
    for host in hosts:
        path = folders[host]
        if path.exists() and (
            path.is_symlink() or path.resolve() != path.parent.resolve() / name
        ):
            raise ValueError(f"Refusing to overwrite linked skill: {path}")
        skill = path / "SKILL.md"
        if (
            path.exists()
            and not replace
            and (not skill.exists() or MARKER not in skill.read_text(encoding="utf8"))
        ):
            raise ValueError(
                f"Existing unrelated skill: {path}. Choose --name or back it up first."
            )
    pending = {}
    for file in SCRIPTS:
        body = (source / "scripts" / file).read_text(encoding="utf8")
        if file == "history.py":
            body = body.replace('STATE_NAME = "second-you"', f'STATE_NAME = "{name}"')
        pending[base / "scripts" / file] = body
    display = name.replace("-", " ").title()

    def customize(body):
        return body.replace("Second You", display).replace("second-you", name)

    ui = customize((source / "agents/openai.yaml").read_text(encoding="utf8"))
    pending[base / "agents/openai.yaml"] = ui
    for file in ("review.md", "ratings.html"):
        pending[base / file] = (source / file).read_text(encoding="utf8")
    pending[base / "SETUP.md"] = (ROOT / "SETUP.md").read_text(encoding="utf8")
    text = customize((source / "SKILL.md").read_text(encoding="utf8"))
    text = text.replace('python -B -X utf8 "__RUNNER__"', command(runner))
    text = text.replace("__SETUP__", (base / "SETUP.md").as_posix())
    text = text.replace(
        'python -B -X utf8 "__ONBOARD__"', command(runner.with_name("onboard.py"))
    )
    text = text.replace(
        'python -B -X utf8 "__EVALUATOR__"', command(runner.with_name("evaluate.py"))
    )
    for host in sorted(hosts):
        folder = folders[host]
        pending[folder / "SKILL.md"] = text + "\n" + MARKER + "\n"
    for file in pending:
        if (
            file.is_symlink()
            or file.parent.is_symlink()
            or file.parent.resolve() != file.parent.parent.resolve() / file.parent.name
            or (file.exists() and not file.is_file())
        ):
            raise ValueError(f"Refusing to overwrite linked or invalid path: {file}")
    for file, body in pending.items():
        file.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as fp:
            tmp = Path(fp.name)
        try:
            tmp.write_text(body, encoding="utf8")
            os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)
    if not quiet:
        for host in sorted(hosts):
            print("Installed", host, folders[host])
    return runner


def onboard(runner, hosts, offline):
    script = runner.with_name("onboard.py")
    child = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(script), "start"]
        + (["--offline"] if offline else []),
        check=False,
        capture_output=True,
        encoding="utf8",
        timeout=90,
    )
    try:
        result = json.loads(child.stdout)
    except ValueError:
        raise ValueError(
            "Installed. Setup check failed. Run the installed onboarding command again."
        ) from None
    print(
        json.dumps(
            {
                "installed": sorted(set(hosts) | {"codex"}),
                "onboard_command": command(script),
                "guide": (script.parents[1] / "SETUP.md").as_posix(),
                **result,
            }
        )
    )
    return child.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="second-you")
    parser.add_argument(
        "--onboard",
        action="store_true",
        help="Start assistant-led setup and print JSON.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip the Codex login check during --onboard.",
    )
    parser.add_argument(
        "--hosts",
        nargs="+",
        choices=["codex", "claude", "agy"],
        default=["codex", "claude", "agy"],
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace a previous unmanaged version with this name",
    )
    args = parser.parse_args()
    if args.offline and not args.onboard:
        parser.error("--offline requires --onboard")
    try:
        runner = install(
            Path.home(),
            args.name,
            args.hosts,
            args.replace,
            Path(os.environ["CODEX_HOME"]).expanduser().resolve()
            if os.environ.get("CODEX_HOME")
            else None,
            quiet=args.onboard,
        )
        if args.onboard:
            sys.exit(onboard(runner, args.hosts, args.offline))
        print(
            "Follow SETUP.md. Begin with",
            command(runner.with_name("onboard.py")),
            "start",
        )
        print("Check login and model with", command(runner), "--check")
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
