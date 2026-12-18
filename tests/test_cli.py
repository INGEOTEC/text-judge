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
    fake_cli("copilot", "")
    fake_cli("opencode", "")
    assert cli.main(["config", "engines"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "claude  installed=yes  default_model=haiku",
        "copilot  installed=yes  default_model=claude-haiku-5.5",
        "opencode  installed=yes  default_model=-"]
    assert cli.main(["config", "engines", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"name": "claude", "installed": True, "default_model": "haiku"},
        {"name": "copilot", "installed": True, "default_model": "claude-haiku-5.5"},
        {"name": "opencode", "installed": True, "default_model": None}]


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


# --- predict ----------------------------------------------------------------

from pathlib import Path  # noqa: E402

from text_judge.engines import ENGINES, ClaudeEngine  # noqa: E402
from tests.conftest import FakeEngine  # noqa: E402

RUBRIC_FILE = Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json"


class FakeClaude(FakeEngine):
    name = "claude"
    default_model = "haiku"


def write_input(path, n=4):
    path.write_text("".join(json.dumps({"id": i, "text": f"texto {i}"}) + "\n"
                            for i in range(n)), encoding="utf-8")
    return path


def test_predict_input(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = tmp_path / "res" / "out.jsonl"
    argv = ["predict", "--input", str(write_input(tmp_path / "in.jsonl")),
            "--rubric", str(RUBRIC_FILE), "--out", str(out)]
    assert cli.main(argv) == 0
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert len(lines) == 12
    assert {d["model"] for d in lines} == {"haiku"}   # the engine default
    assert "complete: 12/12 pairs" in capsys.readouterr().out
    # resuming makes no calls
    assert cli.main(argv) == 0
    assert len(out.read_text().splitlines()) == 12


def test_predict_flags_and_limit(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = tmp_path / "out.jsonl"
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl")),
                     "--rubric", str(RUBRIC_FILE), "--out", str(out),
                     "--model", "sonnet", "--limit", "2", "--max-calls", "4"]) == 0
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert len(lines) == 4 and {d["model"] for d in lines} == {"sonnet"}
    assert {d["id"] for d in lines} == {0, 1}


def test_predict_uses_configured_model(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    cfgmod.set_value(cfgmod.global_path(), "models.claude", "opus")
    out = tmp_path / "out.jsonl"
    cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl", 1)),
              "--rubric", str(RUBRIC_FILE), "--out", str(out)])
    assert json.loads(out.read_text().splitlines()[0])["model"] == "opus"


def test_predict_no_model_mentions_init(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ClaudeEngine, "default_model", None)
    out = tmp_path / "out.jsonl"
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl")),
                     "--rubric", str(RUBRIC_FILE), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "/text-judge:init" in err
    assert not out.exists()


def test_predict_bad_rubric_and_input(workdir, tmp_path, capsys):
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl")),
                     "--rubric", str(tmp_path / "nope.json"),
                     "--out", str(tmp_path / "o.jsonl")]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    bad = tmp_path / "bad.jsonl"
    bad.write_text("not json\n")
    assert cli.main(["predict", "--input", str(bad), "--rubric", str(RUBRIC_FILE),
                     "--out", str(tmp_path / "o.jsonl")]) == 2
    assert "line 1" in capsys.readouterr().err


def test_predict_needs_exactly_one_source(workdir, tmp_path):
    base = ["--rubric", str(RUBRIC_FILE), "--out", str(tmp_path / "o.jsonl")]
    with pytest.raises(SystemExit):
        cli.main(["predict"] + base)
    with pytest.raises(SystemExit):
        cli.main(["predict", "--dataset", "delitos", "--input", "x"] + base)


def test_predict_dataset_delitos(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(cli.data, "fetch_delitos", lambda: "zip")
    monkeypatch.setattr(cli.data, "read_delitos_test", lambda p: [
        {"id": i, "text": f"t{i}", "gold": "delito"} for i in range(360)])
    out = tmp_path / "o.jsonl"
    assert cli.main(["predict", "--dataset", "delitos", "--rubric", str(RUBRIC_FILE),
                     "--out", str(out), "--limit", "2"]) == 0
    assert len(out.read_text().splitlines()) == 6


# --- report -----------------------------------------------------------------

def write_results_file(path, n=4):
    rows = [{"id": i, "formulation": f, "label": "delito" if i % 2 == 0 else "no_delito",
             "engine": "claude", "model": "haiku", "model_id": "claude-haiku-5-5",
             "rubric": "delitos", "time": "t"} for i in range(n) for f in (1, 2, 3)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def write_gold(path, n=4):
    path.write_text("".join(
        json.dumps({"id": i, "text": "x", "gold": "delito" if i % 2 == 0 else "no_delito"}) + "\n"
        for i in range(n)), encoding="utf-8")
    return path


def test_report_with_gold(workdir, tmp_path, capsys):
    res = write_results_file(tmp_path / "r.jsonl")
    gold = write_gold(tmp_path / "g.jsonl")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE),
                     "--gold", str(gold)]) == 0
    out = capsys.readouterr().out
    assert "claude / claude-haiku-5-5   pairs 12/12   texts complete 4" in out
    assert "consistency 1.0000" in out
    assert "macro-recall 1.0000" in out and "(n=4)" in out


def test_report_without_gold(workdir, tmp_path, capsys):
    res = write_results_file(tmp_path / "r.jsonl")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE)]) == 0
    out = capsys.readouterr().out
    assert "consistency" in out and "macro-recall" not in out


def test_report_json(workdir, tmp_path, capsys):
    res = write_results_file(tmp_path / "r.jsonl")
    gold = write_gold(tmp_path / "g.jsonl")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE),
                     "--gold", str(gold), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    e = out["results"][0]
    assert (e["engine"], e["model_id"]) == ("claude", "claude-haiku-5-5")
    assert e["consistency"] == 1.0 and e["macro_recall"] == 1.0 and e["pairs_done"] == 12
    assert out["reference"] == []


def test_report_dataset_and_reference(workdir, tmp_path, monkeypatch, capsys):
    import gzip as gz
    import csv as csvmod
    ref = tmp_path / "ref.csv.gz"
    with gz.open(ref, "wt", encoding="utf-8", newline="") as f:
        w = csvmod.writer(f)
        w.writerow(["particion", "indice", "modelo", "prompt", "etiqueta"])
        for i in range(4):
            for p in (1, 2, 3):
                w.writerow(["prueba", i, "qwen3.5-2b", p, "delito" if i % 2 == 0 else "no_delito"])
    monkeypatch.setattr(cli.data, "fetch_delitos", lambda: "zip")
    monkeypatch.setattr(cli.data, "read_delitos_test", lambda p: [
        {"id": i, "text": "x", "gold": "delito" if i % 2 == 0 else "no_delito"}
        for i in range(4)])
    monkeypatch.setattr(cli.report, "fetch_reference", lambda: ref)
    res = write_results_file(tmp_path / "r.jsonl")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE),
                     "--dataset", "delitos", "--reference-delitos"]) == 0
    out = capsys.readouterr().out
    assert "reference (Qwen3.5, GPU, published)" in out
    assert "reference / qwen3.5-2b" in out


def test_report_reference_requires_dataset(workdir, tmp_path, capsys):
    res = write_results_file(tmp_path / "r.jsonl")
    gold = write_gold(tmp_path / "g.jsonl")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE),
                     "--reference-delitos"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "--dataset delitos" in err
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE),
                     "--gold", str(gold), "--reference-delitos"]) == 2


def test_report_empty_results(workdir, tmp_path, capsys):
    res = tmp_path / "empty.jsonl"
    res.write_text("")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE)]) == 2
    assert f"error: no results in {res}" in capsys.readouterr().err


def test_report_missing_results_file(workdir, tmp_path, capsys):
    assert cli.main(["report", str(tmp_path / "nope.jsonl"),
                     "--rubric", str(RUBRIC_FILE)]) == 2
    assert capsys.readouterr().err.startswith("error: ")


def test_report_gold_file_without_gold(workdir, tmp_path, capsys):
    res = write_results_file(tmp_path / "r.jsonl")
    nogold = write_input(tmp_path / "in.jsonl")
    assert cli.main(["report", str(res), "--rubric", str(RUBRIC_FILE),
                     "--gold", str(nogold)]) == 2
    assert "no gold labels" in capsys.readouterr().err


def test_predict_opencode_without_a_model(workdir, tmp_path, capsys):
    out = tmp_path / "out.jsonl"
    assert cli.main(["predict", "--engine", "opencode",
                     "--input", str(write_input(tmp_path / "in.jsonl")),
                     "--rubric", str(RUBRIC_FILE), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ")
    assert "/text-judge:init" in err and "opencode models" in err
    assert not out.exists()


def test_predict_opencode_unlisted_model_is_refused_before_any_call(
        workdir, tmp_path, fake_cli, capsys):
    log = fake_cli("opencode", "import json, sys\n"
                               "open(LOG, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                               "print('ollama/qwen3:4b-instruct')\n")
    out = tmp_path / "out.jsonl"
    assert cli.main(["predict", "--engine", "opencode", "--model", "nope/x",
                     "--input", str(write_input(tmp_path / "in.jsonl")),
                     "--rubric", str(RUBRIC_FILE), "--out", str(out)]) == 2
    assert "nope/x" in capsys.readouterr().err
    assert [json.loads(x) for x in log.read_text().splitlines()] == [["models"]]
    assert not out.exists()
