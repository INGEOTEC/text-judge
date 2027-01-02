"""Offline checks for the installed Codex workflows."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "codex/skills"
VERBS = {"init", "define", "pilot", "classify", "label", "status"}


def skill(verb):
    return (SKILLS / f"text-judge-{verb}/SKILL.md").read_text()


def test_manifest_and_discovery():
    manifest = json.loads((ROOT / ".codex-plugin/plugin.json").read_text())
    original = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
    del original["$schema"]
    assert manifest == dict(original, skills="./codex/skills/")
    assert manifest["name"] == "text-judge"
    assert {p.name for p in SKILLS.iterdir()} == {"text-judge-" + v for v in VERBS}
    for verb in VERBS:
        body = skill(verb)
        description = (ROOT / f"commands/{verb}.md").read_text().splitlines()[1]
        assert body.startswith(f"---\nname: text-judge-{verb}\n{description}\n---\n")
        for token in ("CLAUDE", "$ARGUMENTS", "Copilot", "AskUserQuestion",
                      "ask_user", "opencode", "/text-judge:", "commands/"):
            assert token not in body
        assert 'PYTHONPATH="$ROOT"' in body
        assert "numbered message and wait" in body
        assert "missing required inputs" in body


def test_workflow():
    for flag in ("--advanced", "--project"):
        assert f"`ARGS` contains `{flag}`" in skill("init")
    assert "approve the rubric" in skill("define")
    assert "pilot ARGS --max-seconds 480" in skill("pilot")
    assert "$text-judge-define" in skill("pilot")
    assert "status ARGS" in skill("status")
    classify = skill("classify")
    assert classify.index("explicit confirmation") < classify.index("predict ARGS")
    assert "$text-judge-status" in classify
    label = skill("label")
    assert "explicit confirmation at step 6" in label
    assert "If FILE is missing" in label
    assert "CLI columns FILE [--sheet S]" in label
    steps = ["$text-judge-init", "$text-judge-define", "approves formulation 1",
             "CLI pilot", "CLI estimate", "Start the full run in the background",
             "CLI start --input", "$text-judge-status", "$text-judge-label FILE"]
    positions = [label.index(step) for step in steps]
    assert positions == sorted(positions)


@pytest.mark.parametrize("change", ["missing", "stale", "extra"])
def test_check_is_read_only(tmp_path, change):
    for folder in ("scripts", "commands"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    cmd = [sys.executable, str(tmp_path / "scripts/codex_skills.py")]
    subprocess.run(cmd, check=True)
    skills = tmp_path / "codex/skills"

    def snapshot(directory):
        return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("SKILL.md")}

    assert snapshot(skills) == snapshot(SKILLS)
    subprocess.run(cmd, check=True)
    subprocess.run(cmd + ["--check"], check=True)
    target = skills / "text-judge-init/SKILL.md"
    if change == "missing":
        target.unlink()
    elif change == "stale":
        target.write_text("old")
    else:
        (skills / "extra").mkdir()
        (skills / "extra/SKILL.md").write_text("extra")
    before = snapshot(skills)
    assert subprocess.run(cmd + ["--check"]).returncode == 1
    assert snapshot(skills) == before


def test_installed_root_and_project(tmp_path):
    install = tmp_path / "installed plugin"
    project = tmp_path / "data project"
    project.mkdir()
    path = install / "codex/skills/text-judge-init/SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(skill("init"))
    link = tmp_path / "linked skill"
    link.symlink_to(path.parent)
    setup = skill("init").split("```sh\n")[1].split("```")[0]
    command = skill("init").split("CLI` stands for `")[1].split("`")[0]

    def run():
        return subprocess.run(["sh", "-c", setup + command + " config set --project pause 7"],
                              cwd=project, env=dict(os.environ, SKILL=str(link / "SKILL.md"),
                                                    HOME=str(tmp_path)))

    assert run().returncode == 1
    shutil.copytree(ROOT / "text_judge", install / "text_judge")
    assert run().returncode == 0
    assert json.loads((project / ".text-judge.json").read_text())["pause"] == 7


def test_status_preserves_project_engine(tmp_path):
    project = tmp_path / "synthetic project"
    project.mkdir()
    config = project / ".text-judge.json"
    config.write_text('{"engine":"claude"}')
    before = config.read_bytes()
    setup = skill("status").split("```sh\n")[1].split("```")[0]
    command = skill("status").split("CLI` stands for `")[1].split("`")[0]
    subprocess.run(["sh", "-c", setup + command + " status"], cwd=project, check=True,
                   env=dict(os.environ, HOME=str(tmp_path), XDG_STATE_HOME=str(tmp_path / "state"),
                            SKILL=str(SKILLS / "text-judge-status/SKILL.md")))
    assert config.read_bytes() == before
