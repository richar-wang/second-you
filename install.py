"""Install a shared Codex reviewer with small host skill files. No dependency downloads."""

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPTS = ["astra.py", "history.py", "feedback.py", "harvest_codex.py", "benchmark.py"]
MARKER = "<!-- installed by second-you -->"


def install(home, name="second-you", hosts=("codex", "claude", "agy"), replace=False):
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("Use a short lowercase skill name with optional hyphens.")
    source = ROOT / "skill"
    base = home / ".codex/skills" / name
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
    (base / "scripts").mkdir(exist_ok=True, parents=True)
    (base / "agents").mkdir(exist_ok=True)
    for file in SCRIPTS:
        body = (source / "scripts" / file).read_text(encoding="utf8")
        if file == "history.py":
            body = body.replace('STATE_NAME = "second-you"', f'STATE_NAME = "{name}"')
        (base / "scripts" / file).write_text(body, encoding="utf8")
    display = name.replace("-", " ").title()

    def customize(body):
        return body.replace("Second You", display).replace("second-you", name)

    ui = customize((source / "agents/openai.yaml").read_text(encoding="utf8"))
    (base / "agents/openai.yaml").write_text(ui, encoding="utf8")
    shutil.copyfile(source / "review.md", base / "review.md")
    text = customize((source / "SKILL.md").read_text(encoding="utf8"))
    text = text.replace("__RUNNER__", runner.as_posix()).replace(
        "python -B", ("python" if sys.platform == "win32" else "python3") + " -B"
    )
    for host in sorted(hosts):
        folder = folders[host]
        folder.mkdir(exist_ok=True, parents=True)
        (folder / "SKILL.md").write_text(text + "\n" + MARKER + "\n", encoding="utf8")
        print("Installed", host, folder)
    return runner


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="second-you")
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
    install(Path.home(), args.name, args.hosts, args.replace)
