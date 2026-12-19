import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("install_opencode", ROOT / "scripts" / "install_opencode.py")
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)

SOURCES = sorted((ROOT / "commands").glob("*.md"))


def test_the_commands_exist():
    # Every plugin command is installed; later commands are added to this list.
    assert {"classify.md", "define.md", "init.md"} <= {p.name for p in SOURCES}


@pytest.mark.parametrize("source", SOURCES, ids=lambda p: p.name)
def test_render_real_commands(source):
    text = install.render(source.read_text(encoding="utf-8"), ROOT)
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert m, "the frontmatter is kept"
    lines = m.group(1).splitlines()
    assert len(lines) == 1 and lines[0].startswith("description: ")
    assert "argument-hint" not in text
    assert "${CLAUDE_PLUGIN_ROOT}" not in text
    assert str(ROOT) in text and "python3 -m text_judge" in text
    assert install.NOTE in text and "/text-judge/<name>" in text and "`question`" in text
    assert "not expanded" not in text           # the Copilot fallback does not apply here


def test_render_small_example():
    md = ("---\ndescription: Hello\nargument-hint: x\nallowed-tools: Bash\n---\n"
          "Run ${CLAUDE_PLUGIN_ROOT}/a and ${CLAUDE_PLUGIN_ROOT}/b with $ARGUMENTS.\n")
    out = install.render(md, "/opt/tj")
    assert out.startswith("---\ndescription: Hello\n---\n")
    assert "Run /opt/tj/a and /opt/tj/b with $ARGUMENTS." in out
    assert out.count("---") == 2


def test_render_without_frontmatter():
    out = install.render("Just ${CLAUDE_PLUGIN_ROOT} text\n", "/opt/tj")
    assert out.startswith("\n" + install.NOTE) or install.NOTE in out
    assert "Just /opt/tj text" in out and "---" not in out


def test_main_with_dest(tmp_path, capsys):
    dest = tmp_path / "out" / "text-judge"
    assert install.main(["--dest", str(dest)]) == 0
    names = [p.name for p in SOURCES]
    assert sorted(p.name for p in dest.iterdir()) == names
    printed = capsys.readouterr().out.splitlines()
    assert printed == [str(dest / name) for name in names]
    for path in dest.iterdir():
        assert "${CLAUDE_PLUGIN_ROOT}" not in path.read_text(encoding="utf-8")


def test_main_is_idempotent(tmp_path):
    dest = tmp_path / "d"
    install.main(["--dest", str(dest)])
    first = {p.name: p.read_text() for p in dest.iterdir()}
    install.main(["--dest", str(dest)])
    assert {p.name: p.read_text() for p in dest.iterdir()} == first


def test_uninstall(tmp_path, capsys):
    dest = tmp_path / "d"
    install.main(["--dest", str(dest)])
    assert install.main(["--dest", str(dest), "--uninstall"]) == 0
    assert not dest.exists()
    capsys.readouterr()
    assert install.main(["--dest", str(dest), "--uninstall"]) == 0      # nothing to remove
    assert "nothing to remove" in capsys.readouterr().out


def test_default_dest(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert install.default_dest() == tmp_path / "xdg" / "opencode" / "commands" / "text-judge"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert install.default_dest() == (tmp_path / "home" / ".config" / "opencode"
                                      / "commands" / "text-judge")
