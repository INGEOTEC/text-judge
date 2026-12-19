"""Every plugin command file is well formed and names only real subcommands."""
import argparse
import re
from pathlib import Path

import pytest

from text_judge import cli

COMMANDS = Path(__file__).resolve().parent.parent / "commands"
FILES = sorted(COMMANDS.glob("*.md"))

# `CLI <word>` right after a backtick or at the start of a line is an invocation;
# "the CLI is deterministic" is prose.
INVOCATION = re.compile(r"(?:^[ \t]*|`)CLI ([a-z_][a-z0-9_-]*)", re.M)


def subcommands() -> set[str]:
    parser = cli.build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    raise AssertionError("no subparsers")


def frontmatter(text: str) -> dict:
    """The ``key: value`` lines between the first two ``---`` lines."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError("does not start with a --- frontmatter block")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise ValueError("the frontmatter block is not closed") from None
    fields = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"not a key: value line: {line!r}")
        fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields


def check_command_file(path: Path) -> list[str]:
    """The problems of one command file (empty when it is fine)."""
    text = Path(path).read_text(encoding="utf-8")
    problems = []
    try:
        fields = frontmatter(text)
    except ValueError as exc:
        problems.append(f"frontmatter: {exc}")
    else:
        for key in ("description", "argument-hint"):
            if not fields.get(key):
                problems.append(f"frontmatter: {key} is missing or empty")
    known = subcommands()
    for name in INVOCATION.findall(text):
        if name not in known:
            problems.append(f"`CLI {name}` is not a subcommand")
    return problems


def test_there_are_command_files():
    assert {p.name for p in FILES} >= {"init.md", "classify.md", "define.md",
                                       "pilot.md", "status.md", "label.md"}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_command_file_is_valid(path):
    assert check_command_file(path) == []


def test_checker_catches_a_misspelled_subcommand(tmp_path):
    bad = tmp_path / "bad.md"
    bad.write_text("---\ndescription: d\nargument-hint: a\n---\n\n"
                   "1. Run `CLI pilott --x`.\n   CLI stauts\n"
                   "The CLI is deterministic.\n", encoding="utf-8")
    problems = check_command_file(bad)
    assert problems == ["`CLI pilott` is not a subcommand",
                        "`CLI stauts` is not a subcommand"]


def test_checker_catches_bad_frontmatter(tmp_path):
    for text in ("no frontmatter\n", "---\ndescription: d\n---\nbody\n",
                 "---\ndescription: \nargument-hint: a\n---\n", "---\ndescription: d\n"):
        bad = tmp_path / "bad.md"
        bad.write_text(text, encoding="utf-8")
        assert check_command_file(bad), text


def test_prose_is_not_an_invocation():
    assert INVOCATION.findall("the CLI is deterministic; use `CLI show-rubric R`") \
        == ["show-rubric"]


def test_label_covers_the_whole_guided_flow():
    text = (COMMANDS / "label.md").read_text(encoding="utf-8")
    for name in ("columns", "define", "pilot", "estimate", "start", "status", "export",
                 "review", "report", "sample", "agreement", "privacy"):
        assert f"CLI {name}" in text, name
    assert set(INVOCATION.findall(text)) >= {
        "columns", "pilot", "estimate", "start", "status", "export", "review",
        "report", "sample", "agreement", "privacy"}
    assert "--exclude-pilot" in text and "--map" in text
    for host_tool in ("AskUserQuestion", "ask_user", "question"):
        assert host_tool in text
    assert "Never open or read `FILE` directly" in text
    assert "Never label a text yourself" in text


def test_plugin_json_version():
    import json
    path = COMMANDS.parent / ".claude-plugin" / "plugin.json"
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == "0.1.0"
