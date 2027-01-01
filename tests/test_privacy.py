import json
import re
from pathlib import Path

from text_judge import cli, config, data, privacy, usage

DOC = Path(__file__).resolve().parent.parent / "docs" / "privacy.md"

SECTIONS = ["In one paragraph", "Where the texts go",
            "What text-judge stores on this computer",
            "What is never stored by text-judge", "Files that contain your texts",
            "Before you start: anonymise", "Deleting everything",
            "A paragraph for your ethics committee"]


def tree(root):
    return sorted(str(p) for p in Path(root).rglob("*"))


def test_summary_has_the_real_paths_and_the_engine(tmp_path):
    text = privacy.summary()
    assert str(tmp_path / "state" / "usage.jsonl") in text
    assert str(tmp_path / "state" / "jobs") in text
    assert str(tmp_path / "cache") in text
    assert str(tmp_path / "config" / "config.json") in text
    assert "engine: claude" in text
    assert "sent to the model provider behind claude" in text
    assert "text-judge does not anonymise" in text
    assert f"({privacy.DOC})" in text
    assert privacy.DOC.is_file()


def test_paths_match_the_modules_that_use_them():
    assert privacy.state_path() == usage.state_dir()
    assert privacy.cache_path() == data.cache_dir()
    f = privacy.facts()
    assert f["ledger"] == str(usage.ledger_path())
    assert f["global_config"] == str(config.global_path())
    assert f["jobs"] == str(usage.state_dir() / "jobs")


def test_paths_follow_the_xdg_variables(tmp_path, monkeypatch):
    monkeypatch.delenv("TEXT_JUDGE_STATE_DIR")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert privacy.state_path() == tmp_path / "xdg" / "text-judge"
    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert privacy.state_path() == tmp_path / "home" / ".local" / "state" / "text-judge"
    monkeypatch.delenv("TEXT_JUDGE_CACHE")
    assert privacy.cache_path() == tmp_path / "home" / ".cache" / "text-judge"


def test_configured_engine_and_model_are_shown(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config.set_value(config.global_path(), "engine", "copilot")
    config.set_value(config.global_path(), "models.copilot", "gpt-x")
    f = privacy.facts()
    assert (f["engine"], f["model"]) == ("copilot", "gpt-x")
    assert "engine: copilot (model gpt-x)" in privacy.summary()


def test_no_model_does_not_fail(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config.set_value(config.global_path(), "engine", "opencode")
    assert privacy.facts()["model"] is None
    assert "no model configured yet" in privacy.summary()


def test_privacy_creates_no_directory(tmp_path, monkeypatch, capsys):
    import shutil
    monkeypatch.chdir(tmp_path)
    for sub in ("state", "cache", "config"):
        shutil.rmtree(tmp_path / sub)
    before = tree(tmp_path)
    assert cli.main(["privacy"]) == 0
    assert cli.main(["privacy", "--json"]) == 0
    assert tree(tmp_path) == before


def test_privacy_command_prints_the_summary(capsys):
    assert cli.main(["privacy"]) == 0
    out = capsys.readouterr().out
    assert "usage ledger:" in out and "docs/privacy.md" in out


def test_privacy_json_keys(tmp_path, capsys):
    assert cli.main(["privacy", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert set(d) == {"engine", "model", "texts_sent_to", "results_file", "ledger",
                      "state_dir", "jobs", "cache", "global_config", "project_config",
                      "project_config_exists", "files_with_texts", "statement"}
    assert d["ledger"] == str(tmp_path / "state" / "usage.jsonl")
    assert d["cache"] == str(tmp_path / "cache")
    assert d["engine"] == "claude"
    assert d["project_config_exists"] is False
    assert d["statement"] == str(privacy.DOC)


def test_project_config_is_reported_when_found(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / ".text-judge.json").write_text("{}")
    monkeypatch.chdir(work)
    f = privacy.facts()
    assert f["project_config_exists"] is True
    assert f["project_config"] == str(work / ".text-judge.json")


def test_document_has_the_eight_sections():
    text = DOC.read_text(encoding="utf-8")
    headings = re.findall(r"^## (.+)$", text, flags=re.M)
    assert headings == SECTIONS


def test_document_mentions_the_variables_and_flags():
    text = DOC.read_text(encoding="utf-8")
    for needle in ("TEXT_JUDGE_STATE_DIR", "TEXT_JUDGE_CACHE", "TEXT_JUDGE_CONFIG_DIR",
                   "--no-session-persistence", "--keep-responses", "--standalone",
                   "--ephemeral", "`codex`", "standard input", "--available-tools", "`claude`", "`copilot`", "`opencode`",
                   "<engine>", "<provider>", "<model>", "<n texts>",
                   "Español", "does **not** anonymise"):
        assert needle in text, needle


def test_document_names_every_ledger_field():
    from tests.conftest import FakeEngine  # noqa: F401
    from text_judge.engines.base import Reply
    entry = usage.record("claude", "m", reply=Reply(text="x", model_id="id"))
    text = DOC.read_text(encoding="utf-8")
    for field in entry:
        assert f"`{field}`" in text, field


def test_document_claims_match_the_engine_flags():
    from text_judge.engines import ClaudeEngine, CopilotEngine, OpencodeEngine
    text = DOC.read_text(encoding="utf-8")
    for flag in ClaudeEngine("haiku").build_argv("p"):
        if flag.startswith("--"):
            assert flag in text, flag
    for flag in CopilotEngine("m").build_argv("p", "u"):
        if flag.startswith("--"):
            assert flag in text, flag
    engine = OpencodeEngine.__new__(OpencodeEngine)    # no __init__: it lists models
    engine.model = "m"
    for flag in engine.build_argv("p"):
        if flag.startswith("--"):
            assert flag in text, flag
