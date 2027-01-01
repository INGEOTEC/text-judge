import json

import pytest

from text_judge import config
from text_judge.config import (ConfigError, load, parse_value, resolve_run,
                               set_value, unset_value, valid_keys, validate)
from text_judge.engines import ClaudeEngine


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_global_path_env():
    assert config.global_path().name == "config.json"
    assert config.global_path().parent.name == "config"  # tmp_path/config


def test_global_path_xdg(tmp_path, monkeypatch):
    monkeypatch.delenv("TEXT_JUDGE_CONFIG_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert config.global_path() == tmp_path / "xdg" / "text-judge" / "config.json"


def test_global_path_home(tmp_path, monkeypatch):
    monkeypatch.delenv("TEXT_JUDGE_CONFIG_DIR")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert config.global_path() == tmp_path / "home" / ".config" / "text-judge" / "config.json"


def test_find_project_path(tmp_path, monkeypatch):
    deep = tmp_path / "proj" / "a" / "b"
    deep.mkdir(parents=True)
    assert config.find_project_path(deep) is None
    f = write(tmp_path / "proj" / ".text-judge.json", {})
    assert config.find_project_path(deep) == f
    monkeypatch.chdir(deep)
    assert config.find_project_path() == f


def test_valid_keys():
    assert valid_keys() == ["engine", "pause",
                            "models.claude", "limits.claude.calls_per_5h",
                            "limits.claude.calls_per_day",
                            "models.copilot", "limits.copilot.calls_per_5h",
                            "limits.copilot.calls_per_day",
                            "models.opencode", "limits.opencode.calls_per_5h",
                            "limits.opencode.calls_per_day",
                            "models.codex", "limits.codex.calls_per_5h",
                            "limits.codex.calls_per_day"]


def test_opencode_keys_are_accepted(tmp_path):
    path = tmp_path / "c.json"
    set_value(path, "models.opencode", "ollama/qwen3:4b-instruct#high")
    set_value(path, "limits.opencode.calls_per_day", 500)
    set_value(path, "engine", "opencode")
    assert json.loads(path.read_text()) == {
        "models": {"opencode": "ollama/qwen3:4b-instruct#high"},
        "limits": {"opencode": {"calls_per_day": 500}}, "engine": "opencode"}


def test_opencode_without_a_model_is_a_config_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError, match="/text-judge:init"):
        resolve_run(load(), engine="opencode")
    assert resolve_run(load(), engine="opencode", model="p/m").model == "p/m"


def test_copilot_keys_are_accepted(tmp_path):
    path = tmp_path / "c.json"
    set_value(path, "models.copilot", "claude-haiku-5.5")
    set_value(path, "limits.copilot.calls_per_5h", 50)
    set_value(path, "engine", "copilot")
    assert json.loads(path.read_text()) == {
        "models": {"copilot": "claude-haiku-5.5"},
        "limits": {"copilot": {"calls_per_5h": 50}}, "engine": "copilot"}
    assert resolve_run(load()).engine == "claude"


def test_defaults_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load()
    assert cfg.values == {"engine": "claude", "models": {}, "pause": 2.0, "limits": {}}
    assert cfg.sources == {"engine": "default", "pause": "default"}
    assert cfg.project_file is None


def test_resolution_order_and_sources(tmp_path, monkeypatch):
    g = write(config.global_path(), {
        "models": {"claude": "sonnet"}, "pause": 5,
        "limits": {"claude": {"calls_per_5h": 100, "calls_per_day": 400}}})
    proj = tmp_path / "proj"
    p = write(proj / ".text-judge.json", {
        "models": {"claude": "opus"},
        "limits": {"claude": {"calls_per_5h": None}}})
    work = proj / "sub"
    work.mkdir()
    monkeypatch.chdir(work)
    cfg = load()
    assert cfg.values["models"]["claude"] == "opus"
    assert cfg.values["pause"] == 5
    assert cfg.values["limits"]["claude"] == {"calls_per_5h": None, "calls_per_day": 400}
    assert cfg.sources["models.claude"] == str(p)
    assert cfg.sources["pause"] == str(g)
    assert cfg.sources["engine"] == "default"
    assert cfg.sources["limits.claude.calls_per_5h"] == str(p)
    assert cfg.sources["limits.claude.calls_per_day"] == str(g)
    assert cfg.global_file == g and cfg.project_file == p


def test_set_value_creates_and_preserves(tmp_path):
    path = tmp_path / "new" / "c.json"
    set_value(path, "models.claude", "sonnet")
    set_value(path, "limits.claude.calls_per_5h", 10)
    set_value(path, "pause", 3)
    assert json.loads(path.read_text()) == {
        "models": {"claude": "sonnet"},
        "limits": {"claude": {"calls_per_5h": 10}}, "pause": 3}
    assert path.read_text().endswith("\n")
    set_value(path, "models.claude", "opus")
    assert json.loads(path.read_text())["limits"] == {"claude": {"calls_per_5h": 10}}
    assert [p.name for p in path.parent.iterdir()] == ["c.json"]


def test_set_value_invalid_leaves_file_identical(tmp_path):
    path = write(tmp_path / "d" / "c.json", {"pause": 3})
    before = path.read_bytes()
    for key, value in [("pause", -1), ("engine", "nope"), ("models.unknown", "x"),
                       ("limits.claude.calls_per_5h", 0), ("pause.x", 1)]:
        with pytest.raises(ConfigError):
            set_value(path, key, value)
    assert path.read_bytes() == before
    assert [p.name for p in path.parent.iterdir()] == ["c.json"]


def test_set_value_invalid_does_not_create_file(tmp_path):
    path = tmp_path / "c.json"
    with pytest.raises(ConfigError):
        set_value(path, "pause", -1)
    assert not path.exists()


def test_unset_value_prunes(tmp_path):
    path = write(tmp_path / "c.json", {
        "pause": 3, "limits": {"claude": {"calls_per_5h": 10}}})
    unset_value(path, "limits.claude.calls_per_5h")
    assert json.loads(path.read_text()) == {"pause": 3}
    unset_value(path, "limits.claude.calls_per_5h")  # absent: no-op
    unset_value(path, "nothing.here")
    assert json.loads(path.read_text()) == {"pause": 3}
    unset_value(tmp_path / "missing.json", "pause")  # no file: no-op
    assert not (tmp_path / "missing.json").exists()


def test_parse_value():
    assert parse_value("3") == 3 and isinstance(parse_value("3"), int)
    assert parse_value("2.5") == 2.5
    assert parse_value("null") is None
    assert parse_value("haiku") == "haiku"
    assert parse_value("true") is True
    with pytest.raises(ConfigError, match="calls_per_5h"):
        validate({"limits": {"claude": {"calls_per_5h": parse_value("true")}}}, "src")


@pytest.mark.parametrize("data, key", [
    ({"bogus": 1}, "bogus"),
    ({"engine": "nope"}, "engine"),
    ({"pause": -1}, "pause"),
    ({"pause": True}, "pause"),
    ({"pause": "2"}, "pause"),
    ({"models": []}, "models"),
    ({"models": {"other": "x"}}, "models.other"),
    ({"models": {"claude": ""}}, "models.claude"),
    ({"models": {"claude": 3}}, "models.claude"),
    ({"limits": 5}, "limits"),
    ({"limits": {"claude": 5}}, "limits.claude"),
    ({"limits": {"other": {}}}, "limits.other"),
    ({"limits": {"claude": {"calls_per_week": 1}}}, "limits.claude.calls_per_week"),
    ({"limits": {"claude": {"calls_per_5h": 0}}}, "limits.claude.calls_per_5h"),
    ({"limits": {"claude": {"calls_per_5h": -2}}}, "limits.claude.calls_per_5h"),
    ({"limits": {"claude": {"calls_per_day": 1.5}}}, "limits.claude.calls_per_day"),
    ({"limits": {"claude": {"calls_per_day": True}}}, "limits.claude.calls_per_day"),
])
def test_validate_errors(tmp_path, data, key):
    path = write(tmp_path / "bad.json", data)
    with pytest.raises(ConfigError) as exc:
        validate(data, str(path))
    assert str(path) in str(exc.value) and key in str(exc.value)


def test_validate_accepts_nulls():
    validate({"models": {"claude": None},
              "limits": {"claude": {"calls_per_5h": None, "calls_per_day": 3}},
              "pause": 0}, "src")


def test_validate_command_line_source():
    with pytest.raises(ConfigError, match="command line"):
        validate({"pause": -1}, "command line")


def test_broken_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    g = config.global_path()
    g.write_text("{broken", encoding="utf-8")
    with pytest.raises(ConfigError, match=str(g)):
        load()
    g.write_text("[1]", encoding="utf-8")
    with pytest.raises(ConfigError, match=str(g)):
        load()
    g.unlink()
    p = write(tmp_path / ".text-judge.json", {"pause": -4})
    with pytest.raises(ConfigError, match="pause"):
        load()
    assert str(p) in str(pytest.raises(ConfigError, load).value)


def test_resolve_run_layers(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = load()
    rs = resolve_run(cfg)
    assert (rs.engine, rs.model, rs.pause) == ("claude", "haiku", 2.0)
    assert rs.limits == {"calls_per_5h": None, "calls_per_day": None}

    write(config.global_path(), {"models": {"claude": "sonnet"}, "pause": 4,
                                 "limits": {"claude": {"calls_per_5h": 7}}})
    cfg = load()
    rs = resolve_run(cfg)
    assert (rs.model, rs.pause) == ("sonnet", 4.0)
    assert rs.limits == {"calls_per_5h": 7, "calls_per_day": None}

    write(tmp_path / ".text-judge.json", {"models": {"claude": "opus"}})
    cfg = load()
    assert resolve_run(cfg).model == "opus"
    rs = resolve_run(cfg, model="haiku-x", pause=0)
    assert (rs.model, rs.pause) == ("haiku-x", 0.0)
    assert resolve_run(cfg, engine="claude").model == "opus"


def test_resolve_run_unknown_engine(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConfigError, match="claude"):
        resolve_run(load(), engine="nope")


def test_resolve_run_no_model(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ClaudeEngine, "default_model", None)
    with pytest.raises(ConfigError, match="/text-judge:init"):
        resolve_run(load())
    assert resolve_run(load(), model="m").model == "m"


def test_codex_session_respects_engine_and_overrides(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CODEX_THREAD_ID", "test")
    monkeypatch.setenv("PATH", "")
    assert resolve_run(load()).engine == "claude"
    set_value(config.global_path(), "models.codex", "manual")
    set_value(config.global_path(), "engine", "codex")
    assert resolve_run(load()).model == "manual"
    for name in ("claude", "copilot", "opencode"):
        assert resolve_run(load(), engine=name, model="override").engine == name
