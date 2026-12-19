"""scripts/opencode_commands.py: commands/*.md rendered for opencode."""
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "opencode_commands.py"
NAMES = ["classify", "define", "init", "label", "pilot", "status"]

spec = importlib.util.spec_from_file_location("install_opencode", ROOT / "scripts" / "install_opencode.py")
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def listing(root="/opt/plugins/text-judge"):
    done = subprocess.run([sys.executable, str(SCRIPT), "list", "--root", root], capture_output=True,
                          text=True, check=True, timeout=30)
    return json.loads(done.stdout)


def test_every_command_rendered():
    commands = listing()
    assert [c["name"] for c in commands] == NAMES
    assert sorted(p.stem for p in (ROOT / "commands").glob("*.md")) == NAMES


def test_root_substituted_and_note_present():
    for command in listing():
        body = command["body"]
        assert "${CLAUDE_PLUGIN_ROOT}" not in body
        assert body.startswith(install.NOTE)
        assert "/text-judge/<name>" in body and "`question`" in body
        assert "---" not in body.split("\n")[0]
        assert command["description"] and not command["description"].startswith("description:")
        assert "not expanded" not in body  # the Copilot fallback does not apply here
    classify = {c["name"]: c["body"] for c in listing("/opt/plugins/text-judge")}["classify"]
    assert 'PYTHONPATH="/opt/plugins/text-judge" python3 -m text_judge predict $ARGUMENTS' in classify


def test_descriptions_are_those_of_the_command_files():
    by_name = {c["name"]: c["description"] for c in listing()}
    for path in sorted((ROOT / "commands").glob("*.md")):
        line = next(l for l in path.read_text().splitlines() if l.startswith("description:"))
        assert by_name[path.stem] == line[len("description:"):].strip().strip('"')


@pytest.mark.parametrize("name", NAMES)
def test_the_plugin_and_the_plain_files_give_the_same_text(name):
    """Both routes render through install_opencode.render()."""
    source = ROOT / "commands" / f"{name}.md"
    plain = install.render(source.read_text(encoding="utf-8"), "/opt/plugins/text-judge")
    (entry,) = [c for c in listing() if c["name"] == name]
    rebuilt = "---\ndescription: %s\n---\n\n%s" % (entry["description"], entry["body"])
    assert rebuilt == plain
    done = subprocess.run([sys.executable, str(SCRIPT), "render", "--root", "/opt/plugins/text-judge", str(source)],
                          capture_output=True, text=True, check=True, timeout=30)
    assert done.stdout == plain


def test_render_one_file():
    done = subprocess.run([sys.executable, str(SCRIPT), "render", "--root", "/r", str(ROOT / "commands" / "init.md")],
                          capture_output=True, text=True, check=True, timeout=30)
    assert done.stdout.startswith("---\ndescription: ")
    assert "${CLAUDE_PLUGIN_ROOT}" not in done.stdout and install.NOTE in done.stdout


def test_bad_directory(tmp_path):
    done = subprocess.run([sys.executable, str(SCRIPT), "list", "--root", "/r", str(tmp_path / "nope")],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 1 and "not a directory" in done.stderr
    (tmp_path / "bad.md").write_text("no frontmatter\n")
    done = subprocess.run([sys.executable, str(SCRIPT), "list", "--root", "/r", str(tmp_path)],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 1 and "no frontmatter" in done.stderr
