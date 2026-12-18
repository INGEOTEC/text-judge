import pytest

from text_judge import cli
from text_judge.data import DataError


def test_fetch_delitos_ok(monkeypatch, capsys):
    monkeypatch.setattr(cli.data, "fetch_delitos", lambda: "/cache/delitos.zip")
    monkeypatch.setattr(cli.data, "read_delitos_test", lambda path: [{}] * 360)
    assert cli.main(["fetch-delitos"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ["/cache/delitos.zip", "360 test texts"]


def test_fetch_delitos_error(monkeypatch, capsys):
    def fail():
        raise DataError("could not download x")

    monkeypatch.setattr(cli.data, "fetch_delitos", fail)
    assert cli.main(["fetch-delitos"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert "could not download x" in captured.err
    assert captured.out == ""


def test_no_subcommand_exits_non_zero(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code != 0
    assert "usage" in capsys.readouterr().err.lower()


# --- config subcommands -----------------------------------------------------

import json  # noqa: E402

from text_judge import config as cfgmod  # noqa: E402


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    d = tmp_path / "work"
    d.mkdir()
    monkeypatch.chdir(d)
    return d


def test_config_show_defaults(workdir, capsys):
    assert cli.main(["config", "show"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        'engine = "claude"   (default)', "pause = 2.0   (default)"]


def test_config_show_json(workdir, capsys):
    cli.main(["config", "set", "models.claude", "sonnet"])
    capsys.readouterr()
    assert cli.main(["config", "show", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["values"]["models"] == {"claude": "sonnet"}
    assert out["sources"]["models.claude"] == str(cfgmod.global_path())
    assert out["global_file"] == str(cfgmod.global_path())
    assert out["project_file"] is None


def test_config_show_text_names_sources(workdir, capsys):
    cli.main(["config", "set", "pause", "5"])
    cli.main(["config", "set", "--project", "models.claude", "opus"])
    capsys.readouterr()
    cli.main(["config", "show"])
    out = capsys.readouterr().out
    assert f'models.claude = "opus"   ({workdir / ".text-judge.json"})' in out
    assert f"pause = 5   ({cfgmod.global_path()})" in out


def test_config_path(workdir, capsys):
    assert cli.main(["config", "path"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"global: {cfgmod.global_path()}", "project: (none)"]
    (workdir / ".text-judge.json").write_text("{}")
    cli.main(["config", "path"])
    assert f"project: {workdir / '.text-judge.json'}" in capsys.readouterr().out


def test_config_set_and_unset(workdir, capsys):
    assert cli.main(["config", "set", "models.claude", "sonnet"]) == 0
    assert capsys.readouterr().out.strip() == (
        f'set models.claude = "sonnet" in {cfgmod.global_path()}')
    assert cli.main(["config", "set", "limits.claude.calls_per_5h", "100"]) == 0
    assert json.loads(cfgmod.global_path().read_text()) == {
        "models": {"claude": "sonnet"}, "limits": {"claude": {"calls_per_5h": 100}}}
    capsys.readouterr()
    assert cli.main(["config", "unset", "limits.claude.calls_per_5h"]) == 0
    assert capsys.readouterr().out.strip() == (
        f"unset limits.claude.calls_per_5h in {cfgmod.global_path()}")
    assert json.loads(cfgmod.global_path().read_text()) == {"models": {"claude": "sonnet"}}


def test_config_set_project(workdir, tmp_path, capsys):
    assert cli.main(["config", "set", "--project", "models.claude", "opus"]) == 0
    assert json.loads((workdir / ".text-judge.json").read_text()) == {
        "models": {"claude": "opus"}}
    assert not cfgmod.global_path().exists()
    # an existing project file in a parent directory is the one written
    sub = workdir / "a" / "b"
    sub.mkdir(parents=True)
    import os
    os.chdir(sub)
    assert cli.main(["config", "set", "--project", "pause", "1"]) == 0
    assert not (sub / ".text-judge.json").exists()
    assert json.loads((workdir / ".text-judge.json").read_text())["pause"] == 1
    assert cli.main(["config", "unset", "--project", "pause"]) == 0
    assert "pause" not in json.loads((workdir / ".text-judge.json").read_text())


@pytest.mark.parametrize("key, value", [
    ("pause", "-1"), ("limits.claude.calls_per_5h", "0"),
    ("engine", "nope"), ("models.unknown", "x"),
])
def test_config_set_invalid(workdir, capsys, key, value):
    cli.main(["config", "set", "pause", "3"])
    before = cfgmod.global_path().read_bytes()
    capsys.readouterr()
    assert cli.main(["config", "set", key, value]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and key in err
    assert cfgmod.global_path().read_bytes() == before


@pytest.mark.parametrize("argv", [
    ["config", "show"], ["config", "path"], ["config", "engines"],
    ["config", "models", "claude"], ["config", "set", "pause", "1"],
    ["config", "unset", "pause"],
])
def test_config_broken_file_fails_everywhere(workdir, capsys, argv):
    cfgmod.global_path().write_text("{broken")
    assert cli.main(argv) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and str(cfgmod.global_path()) in err


def test_config_engines(workdir, fake_cli, capsys):
    fake_cli("claude", "")
    assert cli.main(["config", "engines"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "claude  installed=yes  default_model=haiku"]
    assert cli.main(["config", "engines", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"name": "claude", "installed": True, "default_model": "haiku"}]


def test_config_engines_not_installed(workdir, tmp_path, monkeypatch, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    cli.main(["config", "engines"])
    assert "installed=no" in capsys.readouterr().out


def test_config_models(workdir, capsys):
    assert cli.main(["config", "models", "claude"]) == 0
    assert capsys.readouterr().out.split() == ["haiku", "sonnet", "opus"]
    assert cli.main(["config", "models", "claude", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == ["haiku", "sonnet", "opus"]


def test_config_models_unknown_engine(workdir, capsys):
    assert cli.main(["config", "models", "nope"]) == 2
    assert "claude" in capsys.readouterr().err


# --- usage ------------------------------------------------------------------

from text_judge import usage as usagemod  # noqa: E402
from text_judge.engines.base import Reply  # noqa: E402


def test_usage_empty_ledger(workdir, capsys):
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "no calls recorded yet" in out
    assert out.rstrip("\n").splitlines()[-1] == usagemod.NOTE


def test_usage_with_entries_and_limit(workdir, capsys):
    cfgmod.set_value(cfgmod.global_path(), "limits.claude.calls_per_5h", 100)
    for _ in range(3):
        usagemod.record("claude", "haiku", reply=Reply("t", "claude-haiku-5-5", 10, 5, 0.01))
    usagemod.record("claude", "haiku", error="rate_limited")
    assert cli.main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "claude-haiku-5-5" in out
    assert "calls_per_5h: 4 of 100 used (96 left)" in out
    assert "last 5 hours" in out and "all time" in out
    assert out.rstrip("\n").splitlines()[-1] == usagemod.NOTE


def test_usage_json(workdir, capsys):
    cfgmod.set_value(cfgmod.global_path(), "limits.claude.calls_per_day", 5)
    usagemod.record("claude", "haiku", reply=Reply("t", "claude-haiku-5-5", 10, 5, 0.01))
    assert cli.main(["usage", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["note"] == usagemod.NOTE
    assert out["ledger"] == str(usagemod.ledger_path())
    assert out["summary"]["all"][0]["calls"] == 1
    assert out["limits"] == {"claude": {"calls_per_day": {"limit": 5, "used": 1, "left": 4}}}


def test_usage_engine_filter(workdir, capsys):
    usagemod.record("claude", "haiku", reply=Reply("t", "claude-haiku-5-5"))
    assert cli.main(["usage", "--engine", "other", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["all"] == []
