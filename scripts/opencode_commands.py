#!/usr/bin/env python3
"""Render the text-judge commands for opencode, from the one source: commands/*.md.

opencode reads no Claude Code plugin, so its commands are made from the same
files. There is one renderer, ``render()`` of ``install_opencode.py``: the
frontmatter is reduced to its ``description``, ``${CLAUDE_PLUGIN_ROOT}`` is
replaced by the plugin's directory, the Copilot fallback sentence is dropped and
one note says what differs in opencode (the ``/text-judge/<name>`` spelling, the
``question`` tool). The plain files that ``install_opencode.py`` writes and the
opencode plugin (``opencode/index.js``), which runs ``list`` and registers what
it prints, therefore give the same command text.

    opencode_commands.py render --root DIR FILE
        the markdown for one command file (frontmatter included)
    opencode_commands.py list --root DIR [COMMANDS_DIR]
        JSON: [{"name", "description", "body"}, ...], one per command file; the
        default COMMANDS_DIR is commands/ next to this script's directory

Standard library only (modelled on bib-curator's script of the same name).
"""
import argparse
import json
import pathlib
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parent
COMMANDS = SCRIPTS.parent / "commands"

sys.path.insert(0, str(SCRIPTS))
from install_opencode import render as render_text  # noqa: E402


class CommandError(Exception):
    pass


def split(text, path):
    """(description line, body) of a rendered command; the body has no frontmatter."""
    lines = text.split("\n")
    if lines[0] != "---" or "---" not in lines[1:]:
        raise CommandError(f"{path} has no frontmatter")
    end = lines.index("---", 1)
    description = [line for line in lines[1:end] if line.startswith("description:")]
    if len(description) != 1:
        raise CommandError(f"{path} needs exactly one description line")
    return description[0], "\n".join(lines[end + 1:]).lstrip("\n")


def description_text(line):
    """The value of a ``description: ...`` line, unquoted as YAML would."""
    value = line[len("description:"):].strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def render(path, root):
    return render_text(pathlib.Path(path).read_text(encoding="utf-8"), root)


def listing(directory, root):
    if not pathlib.Path(directory).is_dir():
        raise CommandError(f"{directory} is not a directory of commands")
    out = []
    for path in sorted(pathlib.Path(directory).glob("*.md")):
        description, body = split(render(path, root), path)
        out.append({"name": path.stem, "description": description_text(description),
                    "body": body})
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode in ("render", "list"):
        p = sub.add_parser(mode)
        p.add_argument("--root", required=True, help="the directory written for ${CLAUDE_PLUGIN_ROOT}")
        p.add_argument("target", nargs="?" if mode == "list" else None)
    args = parser.parse_args(argv)
    try:
        if args.mode == "render":
            sys.stdout.write(render(args.target, args.root))
        else:
            json.dump(listing(args.target or COMMANDS, args.root), sys.stdout)
            sys.stdout.write("\n")
    except (CommandError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
