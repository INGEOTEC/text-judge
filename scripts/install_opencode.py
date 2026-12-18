#!/usr/bin/env python3
"""Install the text-judge commands for opencode (standard library only).

opencode does not read Claude Code plugins; it reads plain Markdown command
files from ``~/.config/opencode/commands/``. This renders ``commands/*.md``
into ``commands/text-judge/``, so they are typed ``/text-judge/<name>``.

    python3 scripts/install_opencode.py              # install
    python3 scripts/install_opencode.py --dest DIR   # write somewhere else
    python3 scripts/install_opencode.py --uninstall  # remove the directory
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NOTE = ("In opencode these commands are typed `/text-judge/<name>`, and the question "
        "tool is `question` (wherever the steps below say `AskUserQuestion`).")

# The Copilot fallback sentence is about a variable that no longer appears.
_FALLBACK = re.compile(r"[ \t]*If `\$\{CLAUDE_PLUGIN_ROOT\}` is not expanded[^\n]*?"
                       r"installed-plugins/`\.(?:[ \t]*\n)?")


def default_dest() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    config = Path(base) if base else Path.home() / ".config"
    return config / "opencode" / "commands" / "text-judge"


def render(md_text: str, root) -> str:
    """The command as opencode reads it: only ``description`` in the frontmatter,
    the plugin root written out, and one note on the namespace and question tool."""
    frontmatter, body = "", md_text
    m = re.match(r"---\n(.*?)\n---\n?", md_text, re.DOTALL)
    if m:
        body = md_text[m.end():]
        description = next((line for line in m.group(1).splitlines()
                            if line.startswith("description:")), None)
        if description:
            frontmatter = f"---\n{description}\n---\n"
    body = _FALLBACK.sub("", body)
    body = body.replace("${CLAUDE_PLUGIN_ROOT}", str(Path(root).resolve()))
    body = re.sub(r"\n{3,}", "\n\n", body).lstrip("\n")
    return f"{frontmatter}\n{NOTE}\n\n{body}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Install the text-judge commands for opencode.")
    parser.add_argument("--dest", metavar="DIR", type=Path,
                        help="directory to write (default: the opencode commands/text-judge)")
    parser.add_argument("--uninstall", action="store_true",
                        help="remove the directory instead of writing it")
    args = parser.parse_args(argv)
    dest = args.dest or default_dest()
    if args.uninstall:
        if dest.is_dir():
            shutil.rmtree(dest)
            print(f"removed {dest}")
        else:
            print(f"nothing to remove: {dest}")
        return 0
    dest.mkdir(parents=True, exist_ok=True)
    for source in sorted((ROOT / "commands").glob("*.md")):
        target = dest / source.name
        target.write_text(render(source.read_text(encoding="utf-8"), ROOT), encoding="utf-8")
        print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
