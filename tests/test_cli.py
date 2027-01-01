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
    fake_cli("codex", "")
    assert cli.main(["config", "engines"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "claude  installed=yes  default_model=haiku",
        "copilot  installed=yes  default_model=claude-haiku-5.5",
        "opencode  installed=yes  default_model=-",
        "codex  installed=yes  default_model=-"]
    assert cli.main(["config", "engines", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"name": "claude", "installed": True, "default_model": "haiku"},
        {"name": "copilot", "installed": True, "default_model": "claude-haiku-5.5"},
        {"name": "opencode", "installed": True, "default_model": None},
        {"name": "codex", "installed": True, "default_model": None}]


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


# --- CSV input, columns, export ---------------------------------------------

import csv as _csv  # noqa: E402


def write_survey(path, encoding="utf-8"):
    path.write_bytes(
        ("folio,respuesta,codigo,edad\n"
         "007,SECRETO uno robo,delito,30\n"
         "008,,no_delito,41\n"
         "009,\"SECRETO dos\nlinea\",no_delito,52\n"
         "010,SECRETO tres paseo,delito,\n").encode(encoding))
    return path


def test_predict_from_csv(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = tmp_path / "o.jsonl"
    argv = ["predict", "--input", str(write_survey(tmp_path / "d.csv")),
            "--text-column", "respuesta", "--rubric", str(RUBRIC_FILE), "--out", str(out)]
    assert cli.main(argv) == 0
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert len(lines) == 9    # three non-empty texts x 3 formulations
    assert {d["id"] for d in lines} == {1, 3, 4}   # row numbers, the empty row 2 not renumbered
    assert "SECRETO" not in out.read_text()
    assert "complete: 9/9 pairs" in capsys.readouterr().out


def test_predict_from_csv_id_column(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = tmp_path / "o.jsonl"
    assert cli.main(["predict", "--input", str(write_survey(tmp_path / "d.csv")),
                     "--text-column", "respuesta", "--id-column", "folio",
                     "--rubric", str(RUBRIC_FILE), "--out", str(out)]) == 0
    assert {json.loads(x)["id"] for x in out.read_text().splitlines()} == {"007", "009", "010"}


def test_predict_from_csv_errors(workdir, tmp_path, capsys):
    base = ["predict", "--input", str(write_survey(tmp_path / "d.csv")),
            "--rubric", str(RUBRIC_FILE), "--out", str(tmp_path / "o.jsonl")]
    assert cli.main(base + ["--text-column", "nada"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "folio, respuesta, codigo, edad" in err
    assert cli.main(base) == 2
    assert "--text-column" in capsys.readouterr().err
    dup = tmp_path / "dup.csv"
    dup.write_text("folio,respuesta\na,x\na,y\n")
    assert cli.main(["predict", "--input", str(dup), "--text-column", "respuesta",
                     "--id-column", "folio", "--rubric", str(RUBRIC_FILE),
                     "--out", str(tmp_path / "o.jsonl")]) == 2
    assert "row 2" in capsys.readouterr().err
    assert cli.main(["predict", "--dataset", "delitos", "--text-column", "x",
                     "--rubric", str(RUBRIC_FILE), "--out", str(tmp_path / "o.jsonl")]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl")),
                     "--text-column", "x", "--rubric", str(RUBRIC_FILE),
                     "--out", str(tmp_path / "o.jsonl")]) == 2
    assert "CSV and Excel files only" in capsys.readouterr().err


def test_columns(workdir, tmp_path, capsys):
    path = write_survey(tmp_path / "d.csv")
    assert cli.main(["columns", str(path)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "rows: 4"
    assert "respuesta  non-empty 3" in out and "suggested text column: respuesta" in out
    assert "SECRETO" not in out and "robo" not in out
    assert cli.main(["columns", str(path), "--json"]) == 0
    raw = capsys.readouterr().out
    d = json.loads(raw)
    assert d["rows"] == 4 and d["suggested_text_column"] == "respuesta"
    assert [c["name"] for c in d["columns"]] == ["folio", "respuesta", "codigo", "edad"]
    assert "SECRETO" not in raw


def test_columns_errors(workdir, tmp_path, capsys):
    assert cli.main(["columns", str(tmp_path / "nope.csv")]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert cli.main(["columns", str(tmp_path / "x.xls")]) == 2
    assert "save it as .xlsx or CSV" in capsys.readouterr().err
    assert cli.main(["columns", str(write_survey(tmp_path / "d.csv")),
                     "--sheet", "Hoja1"]) == 2
    assert "--sheet applies to Excel files only" in capsys.readouterr().err


def write_survey_results(path, ids, model_id="claude-haiku-5-5", labels=None):
    labels = labels or {}
    rows = [{"id": i, "formulation": f, "label": labels.get((i, f), "delito"),
             "engine": "claude", "model": "haiku", "model_id": model_id,
             "rubric": "delitos", "time": "t"} for i in ids for f in (1, 2, 3)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def export_argv(tmp_path, *extra, results=None):
    return ["export", str(results or tmp_path / "r.jsonl"),
            "--input", str(tmp_path / "d.csv"), "--rubric", str(RUBRIC_FILE),
            "--out", str(tmp_path / "o.csv"), *extra]


def test_export_end_to_end(workdir, tmp_path, capsys):
    write_survey(tmp_path / "d.csv")
    write_survey_results(tmp_path / "r.jsonl", ["007", "010"],
                         labels={("010", 3): "no_delito"})
    assert cli.main(export_argv(tmp_path, "--id-column", "folio")) == 0
    assert capsys.readouterr().out.strip() == (
        f"wrote 4 rows (2 labelled, 1 where the formulations disagree) to {tmp_path / 'o.csv'}")
    raw = (tmp_path / "o.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    with open(tmp_path / "o.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(_csv.DictReader(fh))
    assert list(rows[0]) == ["folio", "respuesta", "codigo", "edad", "tj_id", "tj_label",
                             "tj_agree", "tj_votes", "tj_label_1", "tj_label_2", "tj_label_3"]
    assert [r["folio"] for r in rows] == ["007", "008", "009", "010"]
    assert rows[2]["respuesta"] == "SECRETO dos\nlinea"
    assert rows[0]["tj_id"] == "007" and rows[0]["tj_label"] == "delito"
    assert rows[0]["tj_agree"] == "1" and rows[0]["tj_votes"] == "delito:3"
    assert rows[1]["tj_id"] == "008" and rows[1]["tj_label"] == ""
    assert rows[3]["tj_agree"] == "0" and rows[3]["tj_votes"] == "delito:2|no_delito:1"
    assert rows[3]["tj_label_3"] == "no_delito"


def test_export_row_number_ids_and_no_bom(workdir, tmp_path):
    write_survey(tmp_path / "d.csv")
    write_survey_results(tmp_path / "r.jsonl", [1, 3, 4])
    assert cli.main(export_argv(tmp_path, "--no-bom")) == 0
    assert not (tmp_path / "o.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    with open(tmp_path / "o.csv", encoding="utf-8", newline="") as fh:
        rows = list(_csv.DictReader(fh))
    assert [r["tj_label"] for r in rows] == ["delito", "", "delito", "delito"]


def test_export_refusals(workdir, tmp_path, capsys):
    write_survey(tmp_path / "d.csv")
    write_survey_results(tmp_path / "r.jsonl", [1])
    # the input itself
    argv = export_argv(tmp_path)
    argv[argv.index("--out") + 1] = str(tmp_path / "d.csv")
    assert cli.main(argv) == 2
    assert "same file" in capsys.readouterr().err
    assert (tmp_path / "d.csv").read_text().startswith("folio,")
    # an existing output
    (tmp_path / "o.csv").write_text("keep")
    assert cli.main(export_argv(tmp_path)) == 2
    assert "--force" in capsys.readouterr().err
    assert (tmp_path / "o.csv").read_text() == "keep"
    assert cli.main(export_argv(tmp_path, "--force")) == 0
    # the input is not a table
    argv = export_argv(tmp_path, "--force")
    argv[argv.index("--input") + 1] = str(write_input(tmp_path / "in.jsonl"))
    assert cli.main(argv) == 2
    assert "needs the CSV/Excel file" in capsys.readouterr().err


def test_export_several_models(workdir, tmp_path, capsys):
    write_survey(tmp_path / "d.csv")
    a = write_survey_results(tmp_path / "a.jsonl", [1], model_id="m-one")
    b = write_survey_results(tmp_path / "b.jsonl", [1], model_id="m-two",
                             labels={(1, 1): "no_delito", (1, 2): "no_delito"})
    (tmp_path / "r.jsonl").write_text(a.read_text() + b.read_text())
    assert cli.main(export_argv(tmp_path)) == 2
    err = capsys.readouterr().err
    assert "m-one" in err and "m-two" in err and "--model-id" in err
    assert cli.main(export_argv(tmp_path, "--model-id", "m-two")) == 0
    with open(tmp_path / "o.csv", encoding="utf-8-sig", newline="") as fh:
        assert list(_csv.DictReader(fh))[0]["tj_label"] == "no_delito"


def test_export_three_label_rubric(workdir, tmp_path):
    write_survey(tmp_path / "d.csv")
    rubric = json.loads(RUBRIC_FILE.read_text(encoding="utf-8"))
    rubric["labels"] = ["delito", "no_delito", "otro"]
    (tmp_path / "rubric3.json").write_text(json.dumps(rubric), encoding="utf-8")
    write_survey_results(tmp_path / "r.jsonl", [1], labels={
        (1, 1): "otro", (1, 2): "no_delito", (1, 3): "no_delito"})
    argv = export_argv(tmp_path)
    argv[argv.index("--rubric") + 1] = str(tmp_path / "rubric3.json")
    assert cli.main(argv) == 0
    with open(tmp_path / "o.csv", encoding="utf-8-sig", newline="") as fh:
        row = list(_csv.DictReader(fh))[0]
    assert row["tj_label"] == "no_delito" and row["tj_votes"] == "no_delito:2|otro:1"
    assert row["tj_agree"] == "0"


def test_report_gold_from_csv(workdir, tmp_path, capsys):
    write_survey(tmp_path / "d.csv")
    # row-number ids 1, 3, 4 (the codes of rows 1, 3, 4 are delito, no_delito, delito)
    write_survey_results(tmp_path / "r.jsonl", [1, 3, 4],
                         labels={(3, 1): "no_delito", (3, 2): "no_delito",
                                 (3, 3): "no_delito"})
    base = ["report", str(tmp_path / "r.jsonl"), "--rubric", str(RUBRIC_FILE),
            "--gold", str(tmp_path / "d.csv")]
    assert cli.main(base + ["--gold-column", "codigo"]) == 0
    out = capsys.readouterr().out
    assert "macro-recall 1.0000" in out and "(n=3)" in out
    assert cli.main(base) == 2
    assert "--gold-column" in capsys.readouterr().err
    assert cli.main(base + ["--gold-column", "nada"]) == 2
    assert "folio, respuesta, codigo, edad" in capsys.readouterr().err


# --- Excel input ------------------------------------------------------------

def write_workbook(path):
    from tests.test_xlsx import make_xlsx
    return make_xlsx(path, {
        "Hoja1": [["folio", "respuesta", "codigo"],
                  [7, "SECRETO uno robo", "delito"],
                  [8, None, "no_delito"],
                  [9, "SECRETO dos paseo", "no_delito"]],
        "Hoja2": [["id", "texto"], ["a", "SECRETO otra hoja"]],
    })


def test_predict_from_xlsx(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", FakeClaude)
    monkeypatch.setattr("time.sleep", lambda s: None)
    path = write_workbook(tmp_path / "d.xlsx")
    out = tmp_path / "o.jsonl"
    argv = ["predict", "--input", str(path), "--text-column", "respuesta",
            "--id-column", "folio", "--rubric", str(RUBRIC_FILE), "--out", str(out)]
    assert cli.main(argv) == 0
    assert {json.loads(x)["id"] for x in out.read_text().splitlines()} == {"7", "9"}
    out2 = tmp_path / "o2.jsonl"
    assert cli.main(["predict", "--input", str(path), "--sheet", "Hoja2",
                     "--text-column", "texto", "--rubric", str(RUBRIC_FILE),
                     "--out", str(out2)]) == 0
    assert {json.loads(x)["id"] for x in out2.read_text().splitlines()} == {1}
    capsys.readouterr()
    assert cli.main(argv[:-2] + ["--sheet", "Nada", "--out", str(tmp_path / "o3.jsonl")]) == 2
    assert "sheets: Hoja1, Hoja2" in capsys.readouterr().err


def test_columns_xlsx(workdir, tmp_path, capsys):
    path = write_workbook(tmp_path / "d.xlsx")
    assert cli.main(["columns", str(path)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "sheets: Hoja1, Hoja2 (reading Hoja1)"
    assert "rows: 3" in out and "suggested text column: respuesta" in out
    assert "SECRETO" not in out
    assert cli.main(["columns", str(path), "--sheet", "Hoja2", "--json"]) == 0
    raw = capsys.readouterr().out
    d = json.loads(raw)
    assert d["sheets"] == ["Hoja1", "Hoja2"] and d["sheet"] == "Hoja2" and d["rows"] == 1
    assert "SECRETO" not in raw


def test_xlsx_bad_files_exit_2(workdir, tmp_path, capsys):
    (tmp_path / "bad.xlsx").write_text("not a zip")
    assert cli.main(["columns", str(tmp_path / "bad.xlsx")]) == 2
    assert "not a valid .xlsx file" in capsys.readouterr().err
    (tmp_path / "old.xls").write_bytes(b"\xd0\xcf\x11\xe0")
    assert cli.main(["columns", str(tmp_path / "old.xls")]) == 2
    assert "save it as .xlsx or CSV" in capsys.readouterr().err


def test_export_from_xlsx(workdir, tmp_path, capsys):
    path = write_workbook(tmp_path / "d.xlsx")
    write_survey_results(tmp_path / "r.jsonl", ["7", "9"])
    assert cli.main(["export", str(tmp_path / "r.jsonl"), "--input", str(path),
                     "--id-column", "folio", "--rubric", str(RUBRIC_FILE),
                     "--out", str(tmp_path / "o.csv")]) == 0
    with open(tmp_path / "o.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(_csv.DictReader(fh))
    assert list(rows[0])[:3] == ["folio", "respuesta", "codigo"]
    assert [r["tj_label"] for r in rows] == ["delito", "", "delito"]
    assert [r["folio"] for r in rows] == ["7", "8", "9"]


def test_report_gold_from_xlsx_sheet(workdir, tmp_path, capsys):
    path = write_workbook(tmp_path / "d.xlsx")
    write_survey_results(tmp_path / "r.jsonl", ["7", "9"],
                         labels={("9", f): "no_delito" for f in (1, 2, 3)})
    assert cli.main(["report", str(tmp_path / "r.jsonl"), "--rubric", str(RUBRIC_FILE),
                     "--gold", str(path), "--gold-column", "codigo",
                     "--id-column", "folio"]) == 0
    assert "(n=2)" in capsys.readouterr().out


# --- define and show-rubric -------------------------------------------------------

def write_spec(path, **changes):
    spec = {
        "name": "tone",
        "language": "en",
        "task": "decide the tone of the message.",
        "categories": [
            {"label": "angry", "definition": "The author is angry."},
            {"label": "happy", "definition": "The author is happy."},
            {"label": "sad", "definition": "The author is sad."},
            {"label": "other", "definition": "None of the above."},
        ],
        "fallback": "other",
    }
    spec.update(changes)
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def test_define_writes_a_valid_rubric(workdir, tmp_path, capsys):
    from text_judge.rubric import load_rubric
    spec = write_spec(tmp_path / "spec.json")
    out = tmp_path / "sub" / "rubric.json"
    assert cli.main(["define", str(spec), "--out", str(out), "--k", "3"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == (f"wrote {out}: 3 formulations; labels angry, happy, sad, other; "
                        "fallback other")
    assert lines[1] == ("formulation 1: criteria order angry, happy, sad, other; "
                        "options order angry, happy, sad, other")
    assert lines[2].startswith("formulation 2: criteria order ")
    assert lines[3].startswith("formulation 3: criteria order ")
    assert "formulation 1:" in lines[4:]
    assert "Verdict: [angry, happy, sad or other]" in lines
    rubric = load_rubric(out)
    assert rubric.k == 3 and rubric.explanation_key == "Brief explanation"
    assert out.read_text(encoding="utf-8").endswith("}\n")


def test_define_is_deterministic(workdir, tmp_path):
    spec = write_spec(tmp_path / "spec.json")
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert cli.main(["define", str(spec), "--out", str(a)]) == 0
    assert cli.main(["define", str(spec), "--out", str(b)]) == 0
    assert a.read_bytes() == b.read_bytes()


def test_define_refuses_to_overwrite(workdir, tmp_path, capsys):
    spec = write_spec(tmp_path / "spec.json")
    out = tmp_path / "rubric.json"
    out.write_text("keep me")
    assert cli.main(["define", str(spec), "--out", str(out)]) == 2
    assert "already exists" in capsys.readouterr().err
    assert out.read_text() == "keep me"
    assert cli.main(["define", str(spec), "--out", str(out), "--force"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["name"] == "tone"


def test_define_bad_k(workdir, tmp_path, capsys):
    spec = write_spec(tmp_path / "spec.json", categories=[
        {"label": "yes", "definition": "Yes."}, {"label": "no", "definition": "No."}],
        fallback="no")
    out = tmp_path / "rubric.json"
    assert cli.main(["define", str(spec), "--out", str(out), "--k", "5"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "between 1 and 4" in err
    assert not out.exists()
    assert cli.main(["define", str(spec), "--out", str(out), "--k", "4"]) == 0
    assert cli.main(["define", str(spec), "--out", str(out), "--k", "0",
                     "--force"]) == 2


def test_define_invalid_spec(workdir, tmp_path, capsys):
    spec = write_spec(tmp_path / "spec.json", fallback="nothing")
    assert cli.main(["define", str(spec), "--out", str(tmp_path / "r.json")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "fallback" in err
    spec = write_spec(tmp_path / "spec2.json", colour="red")
    assert cli.main(["define", str(spec), "--out", str(tmp_path / "r.json")]) == 2
    assert "unexpected keys: colour" in capsys.readouterr().err
    assert cli.main(["define", str(tmp_path / "missing.json"),
                     "--out", str(tmp_path / "r.json")]) == 2
    assert "cannot be read" in capsys.readouterr().err


def test_define_then_predict_and_report_with_four_labels(workdir, tmp_path, monkeypatch,
                                                         capsys):
    class Tone(FakeEngine):
        name = "claude"
        default_model = "haiku"

    monkeypatch.setitem(ENGINES, "claude", Tone)
    monkeypatch.setattr("time.sleep", lambda s: None)
    spec = write_spec(tmp_path / "spec.json")
    rubric = tmp_path / "rubric.json"
    assert cli.main(["define", str(spec), "--out", str(rubric)]) == 0
    out = tmp_path / "out.jsonl"
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl", 2)),
                     "--rubric", str(rubric), "--out", str(out)]) == 0
    capsys.readouterr()
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert len(lines) == 6
    assert {d["label"] for d in lines} == {"unk"}     # the fake says "Veredicto: delito"
    assert cli.main(["report", str(out), "--rubric", str(rubric)]) == 0
    text = capsys.readouterr().out
    assert "formulation 1: angry 0.0000  happy 0.0000  sad 0.0000  other 0.0000" in text


def test_show_rubric(workdir, tmp_path, capsys):
    assert cli.main(["show-rubric", str(RUBRIC_FILE)]) == 0
    first = capsys.readouterr().out
    assert first.rstrip("\n").startswith("Eres un evaluador.")
    assert "{text}" in first and "Veredicto: [delito o no_delito]" in first
    assert cli.main(["show-rubric", str(RUBRIC_FILE), "--formulation", "3"]) == 0
    assert "Veredicto: [no_delito o delito]" in capsys.readouterr().out
    assert cli.main(["show-rubric", str(RUBRIC_FILE), "--formulation", "4"]) == 2
    assert "1..3" in capsys.readouterr().err
    assert cli.main(["show-rubric", str(tmp_path / "nope.json")]) == 2
    assert capsys.readouterr().err.startswith("error: ")


# --- predict --explain and pilot ----------------------------------------------------

import hashlib  # noqa: E402,F401


class Explaining(FakeClaude):
    """Always answers delito with a one-sentence reason."""

    def judge(self, prompt):
        self.prompts.append(prompt)
        return Reply(text="Veredicto: delito\nExplicación breve: Describe un robo.",
                     model_id="fake-1", input_tokens=10, output_tokens=2, cost_usd=None)


def survey_of(path, n):
    lines = ["folio,respuesta"] + [f"{i},MENSAJE numero {i}" for i in range(1, n + 1)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_predict_explain(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = tmp_path / "o.jsonl"
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl", 2)),
                     "--rubric", str(RUBRIC_FILE), "--out", str(out), "--explain"]) == 0
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert len(lines) == 6
    assert {d["explanation"] for d in lines} == {"Describe un robo."}
    assert "Veredicto" not in out.read_text()


def test_predict_without_explain_has_no_explanation_key(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = tmp_path / "o.jsonl"
    cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl", 1)),
              "--rubric", str(RUBRIC_FILE), "--out", str(out)])
    assert all("explanation" not in json.loads(x) for x in out.read_text().splitlines())


def rubric_without_explanation(tmp_path):
    data = json.loads(RUBRIC_FILE.read_text(encoding="utf-8"))
    del data["explanation_key"]
    path = tmp_path / "plain.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_explain_needs_an_explanation_key(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    rubric = rubric_without_explanation(tmp_path)
    out = tmp_path / "o.jsonl"
    assert cli.main(["predict", "--input", str(write_input(tmp_path / "in.jsonl", 1)),
                     "--rubric", str(rubric), "--out", str(out), "--explain"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "has no explanation_key" in err
    assert not out.exists()
    assert cli.main(["pilot", "--input", str(survey_of(tmp_path / "d.csv", 3)),
                     "--text-column", "respuesta", "--rubric", str(rubric),
                     "--out-dir", str(tmp_path / "p")]) == 2
    assert "has no explanation_key" in capsys.readouterr().err
    assert not (tmp_path / "p").exists()


def test_export_with_explanations(workdir, tmp_path, monkeypatch):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    monkeypatch.setattr("time.sleep", lambda s: None)
    survey_of(tmp_path / "d.csv", 2)
    res = tmp_path / "r.jsonl"
    assert cli.main(["predict", "--input", str(tmp_path / "d.csv"), "--text-column",
                     "respuesta", "--rubric", str(RUBRIC_FILE), "--out", str(res),
                     "--explain"]) == 0
    assert cli.main(["export", str(res), "--input", str(tmp_path / "d.csv"),
                     "--rubric", str(RUBRIC_FILE), "--out", str(tmp_path / "o.csv")]) == 0
    with open(tmp_path / "o.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(_csv.DictReader(fh))
    assert list(rows[0])[-3:] == ["tj_explanation_1", "tj_explanation_2", "tj_explanation_3"]
    assert rows[0]["tj_explanation_2"] == "Describe un robo."


def pilot_argv(tmp_path, *extra):
    return ["pilot", "--input", str(tmp_path / "d.csv"), "--text-column", "respuesta",
            "--id-column", "folio", "--rubric", str(RUBRIC_FILE),
            "--out-dir", str(tmp_path / "pilot"), *extra]


def test_pilot_end_to_end_and_resume(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    monkeypatch.setattr("time.sleep", lambda s: None)
    survey_of(tmp_path / "d.csv", 40)
    assert cli.main(pilot_argv(tmp_path, "--n", "5")) == 0
    out = capsys.readouterr().out
    from text_judge.rubric import load_rubric, rubric_digest
    digest = rubric_digest(load_rubric(RUBRIC_FILE))
    base = tmp_path / "pilot" / f"pilot-{digest}"
    for suffix in (".jsonl", ".csv", ".json"):
        assert base.with_suffix(suffix).is_file()
    assert out.count("[id ") == 5
    assert "  1 delito: Describe un robo." in out
    assert "final labels: delito 5, no_delito 0" in out
    assert f"table: {base.with_suffix('.csv')}" in out
    assert f"summary: {base.with_suffix('.json')}" in out
    assert len(base.with_suffix(".jsonl").read_text().splitlines()) == 15
    summary = json.loads(base.with_suffix(".json").read_text())
    assert summary["calls"] == 15 and summary["n_texts"] == 5 and summary["k"] == 3
    assert summary["input_tokens_per_call"] == 10 and summary["seconds_per_call"] >= 0
    with open(base.with_suffix(".csv"), "rb") as fh:
        assert fh.read(3) == b"\xef\xbb\xbf"
    first_ids = sorted({json.loads(x)["id"] for x in base.with_suffix(".jsonl")
                        .read_text().splitlines()})
    before = base.with_suffix(".json").read_text()

    # the same command again: same texts, no new calls, the measurement is kept
    assert cli.main(pilot_argv(tmp_path, "--n", "5")) == 0
    assert capsys.readouterr().out.count("[id ") == 5
    assert len(base.with_suffix(".jsonl").read_text().splitlines()) == 15
    assert base.with_suffix(".json").read_text() == before
    assert first_ids == sorted({json.loads(x)["id"] for x in base.with_suffix(".jsonl")
                                .read_text().splitlines()})


def test_pilot_incomplete_then_complete(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    monkeypatch.setattr("time.sleep", lambda s: None)
    survey_of(tmp_path / "d.csv", 4)
    assert cli.main(pilot_argv(tmp_path, "--n", "2", "--max-seconds", "0")) == 0
    out = capsys.readouterr().out
    assert "pilot incomplete; run the same command again" in out and "[id " not in out
    assert not list((tmp_path / "pilot").glob("*.csv"))
    assert cli.main(pilot_argv(tmp_path, "--n", "2")) == 0
    out = capsys.readouterr().out
    assert "pilot incomplete" not in out and out.count("[id ") == 2


def test_editing_the_rubric_starts_a_new_pilot(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    monkeypatch.setattr("time.sleep", lambda s: None)
    survey_of(tmp_path / "d.csv", 3)
    cli.main(pilot_argv(tmp_path, "--n", "2"))
    data = json.loads(RUBRIC_FILE.read_text(encoding="utf-8"))
    data["formulations"][0] += " "
    edited = tmp_path / "edited.json"
    edited.write_text(json.dumps(data), encoding="utf-8")
    argv = pilot_argv(tmp_path, "--n", "2")
    argv[argv.index(str(RUBRIC_FILE))] = str(edited)
    assert cli.main(argv) == 0
    assert len(list((tmp_path / "pilot").glob("*.jsonl"))) == 2
    assert len(list((tmp_path / "pilot").glob("*.json"))) == 2


def test_pilot_bad_input(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(ENGINES, "claude", Explaining)
    survey_of(tmp_path / "d.csv", 3)
    argv = pilot_argv(tmp_path)
    argv[argv.index("respuesta")] = "nope"
    assert cli.main(argv) == 2
    assert "no column 'nope'" in capsys.readouterr().err
    assert cli.main(pilot_argv(tmp_path, "--n", "0")) == 2
    assert "--n" in capsys.readouterr().err


# --- estimate and the simpler init ---------------------------------------------------

def no_engine(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("estimate must not use an engine")

    monkeypatch.setattr(cli, "get_engine", boom)
    monkeypatch.setattr(FakeEngine, "judge", boom)


def write_pilot_summary(tmp_path, rubric_file=RUBRIC_FILE, **changes):
    from text_judge.rubric import load_rubric, rubric_digest
    summary = {"engine": "claude", "model": "haiku",
               "digest": rubric_digest(load_rubric(rubric_file)), "seconds_per_call": 10.0,
               "input_tokens_per_call": 600, "output_tokens_per_call": 40,
               "cost_usd_per_call": None, "credits_per_call": None}
    summary.update(changes)
    d = tmp_path / "pilot"
    d.mkdir(exist_ok=True)
    path = d / f"pilot-{summary['digest']}.json"
    path.write_text(json.dumps(summary), encoding="utf-8")
    return d, path


def estimate_argv(tmp_path, *extra):
    return ["estimate", "--input", str(tmp_path / "d.csv"), "--text-column", "respuesta",
            "--id-column", "folio", "--rubric", str(RUBRIC_FILE),
            "--engine", "claude", "--model", "haiku", *extra]


def test_estimate_with_pilot_dir(workdir, tmp_path, monkeypatch, capsys):
    no_engine(monkeypatch)
    survey_of(tmp_path / "d.csv", 50)
    d, _ = write_pilot_summary(tmp_path)
    assert cli.main(estimate_argv(tmp_path, "--pilot-dir", str(d))) == 0
    out = capsys.readouterr().out
    assert "texts to label: 50 (3 formulations each)" in out
    assert "calls still to make: 150" in out
    assert "10.0 s per call measured in the pilot, plus a 2 s pause" in out
    assert "tokens: about 90,000 input and 6,000 output (from the pilot)" in out
    assert "warning" not in out


def test_estimate_json_with_limits_and_out(workdir, tmp_path, monkeypatch, capsys):
    no_engine(monkeypatch)
    survey_of(tmp_path / "d.csv", 50)
    _, path = write_pilot_summary(tmp_path)
    cfgmod.set_value(cfgmod.global_path(), "limits.claude.calls_per_5h", 10)
    results = tmp_path / "r.jsonl"
    results.write_text("".join(
        json.dumps({"id": str(i), "formulation": 1}) + "\n" for i in (1, 2, 3)) +
        json.dumps({"id": "999", "formulation": 1}) + "\n")      # not in the input
    assert cli.main(estimate_argv(tmp_path, "--pilot", str(path), "--out", str(results),
                                  "--json")) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["calls"] == 147 and data["done_pairs"] == 3
    assert data["hours"] == (15 - 1) * 5 and data["limited_by"] == "calls_per_5h"
    assert data["engine"] == "claude" and data["model"] == "haiku"
    assert data["warnings"] == []


def test_estimate_without_a_pilot(workdir, tmp_path, monkeypatch, capsys):
    no_engine(monkeypatch)
    survey_of(tmp_path / "d.csv", 5)
    assert cli.main(estimate_argv(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "a rough guess of 10 s per call" in out
    assert "tokens and cost: unknown until a pilot runs" in out
    d = tmp_path / "empty"
    d.mkdir()
    assert cli.main(estimate_argv(tmp_path, "--pilot-dir", str(d))) == 0
    out = capsys.readouterr().out
    assert f"no pilot for this rubric in {d}" in out and "rough guess" in out


def test_estimate_warnings(workdir, tmp_path, monkeypatch, capsys):
    no_engine(monkeypatch)
    survey_of(tmp_path / "d.csv", 5)
    _, path = write_pilot_summary(tmp_path, engine="copilot", model="gpt")
    assert cli.main(estimate_argv(tmp_path, "--pilot", str(path))) == 0
    assert ("warning: the pilot measured copilot/gpt, the run will use claude/haiku"
            in capsys.readouterr().out)
    _, path = write_pilot_summary(tmp_path, digest="0123456789ab")
    assert cli.main(estimate_argv(tmp_path, "--pilot", str(path), "--json")) == 0
    assert json.loads(capsys.readouterr().out)["warnings"] == [
        "warning: the pilot used a different version of the rubric"]
    assert cli.main(estimate_argv(tmp_path, "--pilot", str(path))) == 0
    assert "warning: the pilot used a different version of the rubric" in \
        capsys.readouterr().out


def test_estimate_errors(workdir, tmp_path, monkeypatch, capsys):
    no_engine(monkeypatch)
    survey_of(tmp_path / "d.csv", 5)
    assert cli.main(estimate_argv(tmp_path, "--pilot", str(tmp_path / "no.json"))) == 2
    assert capsys.readouterr().err.startswith("error: cannot read the pilot summary")
    with pytest.raises(SystemExit):
        cli.main(estimate_argv(tmp_path, "--pilot", "a", "--pilot-dir", "b"))


def test_init_command_hides_pause_and_limits_behind_advanced():
    text = (Path(__file__).resolve().parent.parent / "commands" / "init.md").read_text(
        encoding="utf-8")
    front = text.split("---")[1]
    assert 'argument-hint: "[--project] [--advanced]"' in front
    body = text.split("---", 2)[2]
    assert "only with `--advanced`: `pause <seconds>`" in body
    assert "CLI config set" in body
    assert "/text-judge:init --advanced" in body


# --- sample and agreement -------------------------------------------------------------

AG_LABELS = ["economia", "salud", "otro"]
AG_CODES = {"economia": "1", "salud": "2", "otro": "3"}


def ag_rubric(tmp_path):
    path = tmp_path / "ag_rubric.json"
    path.write_text(json.dumps({
        "name": "tema", "labels": AG_LABELS, "negative": "otro", "verdict_key": "V",
        "formulations": ["{text} 1", "{text} 2", "{text} 3"]}), encoding="utf-8")
    return path


def model_label(i):
    return AG_LABELS[i % 3]


def ag_setup(tmp_path, n=60, id_prefix=None):
    """A survey CSV, its results (ids = row numbers or folios) and the rubric."""
    ids = [f"{id_prefix}{i}" if id_prefix else i for i in range(1, n + 1)]
    lines = ["folio,respuesta,codigo,otro_codigo"]
    for i in range(1, n + 1):
        human = model_label(i) if i % 5 else AG_LABELS[(i + 1) % 3]
        second = model_label(i) if i % 4 else AG_LABELS[(i + 2) % 3]
        lines.append(f"F{i},MENSAJE numero {i},{AG_CODES[human]},{second}")
    (tmp_path / "d.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = []
    for ident, i in zip(ids, range(1, n + 1)):
        for f in (1, 2, 3):
            label = model_label(i)
            if i % 10 == 0 and f == 3:
                label = "otro" if label != "otro" else "salud"
            rows.append({"id": ident, "formulation": f, "label": label, "engine": "claude",
                         "model": "haiku", "model_id": "m-1", "rubric": "tema"})
    results = tmp_path / "r.jsonl"
    results.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return ag_rubric(tmp_path), results


def read_csv_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(_csv.DictReader(fh))


def sample_argv(tmp_path, rubric, results, *extra):
    return ["sample", str(results), "--input", str(tmp_path / "d.csv"),
            "--text-column", "respuesta", "--rubric", str(rubric),
            "--out", str(tmp_path / "validation.csv"), *extra]


def test_sample_end_to_end(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    assert cli.main(sample_argv(tmp_path, rubric, results, "--n", "30",
                                "--minimum", "5")) == 0
    out = capsys.readouterr().out
    rows = read_csv_rows(tmp_path / "validation.csv")
    assert list(rows[0]) == ["tj_id", "text", "human_label"]
    assert len(rows) == 30 and len({r["tj_id"] for r in rows}) == 30
    assert all(r["human_label"] == "" for r in rows)
    assert all(r["text"] == f"MENSAJE numero {r['tj_id']}" for r in rows)
    raw = (tmp_path / "validation.csv").read_text(encoding="utf-8-sig")
    assert "tj_label" not in raw and "votes" not in raw
    assert "fill human_label with one of: economia, salud, otro (leave it empty to skip a text)" in out
    assert "the model's labels are not in this file, so the coding is blind" in out
    assert "  economia: " in out and "wrote 30 texts" in out
    # the same seed gives the same file; another seed another sample
    first = (tmp_path / "validation.csv").read_bytes()
    assert cli.main(sample_argv(tmp_path, rubric, results, "--n", "30", "--minimum", "5",
                                "--force")) == 0
    assert (tmp_path / "validation.csv").read_bytes() == first
    cli.main(sample_argv(tmp_path, rubric, results, "--n", "30", "--minimum", "5",
                         "--force", "--seed", "3"))
    assert (tmp_path / "validation.csv").read_bytes() != first


def test_sample_refuses_to_overwrite(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    (tmp_path / "validation.csv").write_text("coded by hand")
    assert cli.main(sample_argv(tmp_path, rubric, results)) == 2
    assert "already exists" in capsys.readouterr().err
    assert (tmp_path / "validation.csv").read_text() == "coded by hand"


def test_sample_takes_n_up_to_the_available_texts(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=12)
    assert cli.main(sample_argv(tmp_path, rubric, results)) == 0
    assert len(read_csv_rows(tmp_path / "validation.csv")) == 12


def pilot_dir_with(tmp_path, ids_by_file):
    d = tmp_path / "pilots"
    d.mkdir(exist_ok=True)
    for name, ids in ids_by_file.items():
        (d / name).write_text("".join(
            json.dumps({"id": i, "formulation": 1, "label": "otro"}) + "\n" for i in ids))
    return d


def test_sample_excludes_pilot_texts_of_every_version(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=30)
    d = pilot_dir_with(tmp_path, {"pilot-aaa.jsonl": range(1, 11),
                                  "pilot-bbb.jsonl": range(11, 16)})
    assert cli.main(sample_argv(tmp_path, rubric, results, "--n", "30",
                                "--exclude-pilot", str(d))) == 0
    out = capsys.readouterr().out
    assert "excluded 15 pilot texts" in out
    picked = {int(r["tj_id"]) for r in read_csv_rows(tmp_path / "validation.csv")}
    assert picked == set(range(16, 31))


def test_sample_pilot_directory_problems(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=12)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cli.main(sample_argv(tmp_path, rubric, results, "--exclude-pilot", str(empty))) == 0
    assert f"note: no pilot files in {empty}" in capsys.readouterr().out
    assert cli.main(sample_argv(tmp_path, rubric, results, "--force", "--exclude-pilot",
                                str(tmp_path / "none"))) == 2
    assert "does not exist" in capsys.readouterr().err


def test_sample_counts_incomplete_texts(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=12)
    with open(results, "a") as fh:
        fh.write(json.dumps({"id": 99, "formulation": 1, "label": "otro", "engine": "claude",
                             "model": "haiku", "model_id": "m-1"}) + "\n")
    assert cli.main(sample_argv(tmp_path, rubric, results)) == 0
    assert "1 texts do not have all 3 labels yet" in capsys.readouterr().out


def agreement_argv(tmp_path, rubric, results, *extra):
    return ["agreement", str(results), "--rubric", str(rubric), *extra]


def test_agreement_with_a_filled_sample(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    cli.main(sample_argv(tmp_path, rubric, results, "--n", "40", "--minimum", "5"))
    capsys.readouterr()
    rows = read_csv_rows(tmp_path / "validation.csv")
    for r in rows:
        i = int(r["tj_id"])
        r["human_label"] = model_label(i) if i % 5 else AG_LABELS[(i + 1) % 3]
    rows[0]["human_label"] = ""                         # skipped
    export_module = cli.export
    export_module.write_csv(tmp_path / "filled.csv", ["tj_id", "text", "human_label"], rows)
    assert cli.main(agreement_argv(tmp_path, rubric, results, "--human",
                                   str(tmp_path / "filled.csv"))) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "ids from column tj_id"
    assert "texts compared: 39" in out and "column human_label: 1 empty cells skipped" in out
    assert "human_label: n = 39" in out
    for head in ("raw agreement  ", "Cohen's kappa  ", "Krippendorff's alpha (model and 1 "
                 "human column, n = 39)  ", "consistency of the formulations (n = 39)  "):
        assert head in out
    assert "In plain words:" in out and "of the instruction gave the same label" in out
    assert "Landis & Koch" in out and "conventions, not statistical tests" in out
    import re
    assert re.search(r"\d\.\d{4} \[-?\d\.\d{4}, -?\d\.\d{4}\]", out)


def run_agreement_json(tmp_path, capsys, *argv):
    assert cli.main(list(argv)) == 0
    captured = capsys.readouterr()
    return json.loads(captured.out), captured.out + captured.err


def test_agreement_on_the_original_file_matches_the_sample_file(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    maps = ["--map", "1=economia", "--map", "2=salud", "--map", "3=otro"]
    original, out = run_agreement_json(
        tmp_path, capsys, *agreement_argv(
            tmp_path, rubric, results, "--human", str(tmp_path / "d.csv"),
            "--human-column", "codigo", *maps, "--json"))
    assert ("ids are row numbers\nids are row numbers: this must be the same "
            "file, unedited, that predict read\n") in out
    assert original["id_source"] == "ids are row numbers" and original["texts"] == 60
    # the same labels as a sample file with tj_id
    rows = [{"tj_id": str(i), "text": "x",
             "human_label": model_label(i) if i % 5 else AG_LABELS[(i + 1) % 3]}
            for i in range(1, 61)]
    cli.export.write_csv(tmp_path / "filled.csv", ["tj_id", "text", "human_label"], rows)
    sample_based, _ = run_agreement_json(
        tmp_path, capsys, *agreement_argv(tmp_path, rubric, results, "--human",
                                          str(tmp_path / "filled.csv"), "--json"))
    assert original["columns"]["codigo"] == sample_based["columns"]["human_label"]
    assert original["alpha"] == sample_based["alpha"]
    assert original["consistency"] == sample_based["consistency"]
    assert original["consistency"]["value"] == pytest.approx(54 / 60)
    assert original["columns"]["codigo"]["raw_agreement"]["value"] == pytest.approx(48 / 60)


def test_agreement_with_an_id_column(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, id_prefix="F")
    data, out = run_agreement_json(
        tmp_path, capsys, *agreement_argv(
            tmp_path, rubric, results, "--human", str(tmp_path / "d.csv"),
            "--human-column", "codigo", "--id-column", "folio", "--map", "1=economia",
            "--map", "2=salud", "--map", "3=otro", "--json"))
    assert data["id_source"] == "ids from column folio" and data["texts"] == 60
    assert "ids are row numbers" not in out


def test_agreement_two_human_columns_and_pilot_exclusion(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    d = pilot_dir_with(tmp_path, {"pilot-aaa.jsonl": range(1, 11)})
    maps = ["--map", "1=economia", "--map", "2=salud", "--map", "3=otro"]
    argv = agreement_argv(tmp_path, rubric, results, "--human", str(tmp_path / "d.csv"),
                          "--human-column", "codigo", "--human-column", "otro_codigo",
                          *maps, "--exclude-pilot", str(d))
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    assert "excluded 10 pilot texts" in out and "texts compared: 50" in out
    assert "codigo: n = 50" in out and "otro_codigo: n = 50" in out
    assert "Krippendorff's alpha (humans only, n = 50)" in out
    assert out.count("Cohen's kappa  ") == 2
    data, _ = run_agreement_json(tmp_path, capsys, *argv, "--json")
    assert data["excluded_pilot"] == 10 and data["texts"] == 50
    assert data["alpha_humans"]["n"] == 50 and set(data["columns"]) == {"codigo", "otro_codigo"}
    assert data["skipped_empty"] == {"codigo": 0, "otro_codigo": 0}
    assert data["without_model_vote"] == {"codigo": 0, "otro_codigo": 0}


def test_agreement_without_model_vote_and_empty_cells(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=10)
    text = (tmp_path / "d.csv").read_text(encoding="utf-8")
    text += "F11,extra,2,1\nF12,otro texto,,3\n"
    (tmp_path / "d.csv").write_text(text, encoding="utf-8")
    data, _ = run_agreement_json(
        tmp_path, capsys, *agreement_argv(
            tmp_path, rubric, results, "--human", str(tmp_path / "d.csv"),
            "--human-column", "codigo", "--map", "1=economia", "--map", "2=salud",
            "--map", "3=otro", "--json"))
    assert data["texts"] == 10
    assert data["without_model_vote"] == {"codigo": 1}    # row 11 has a code but no votes
    assert data["skipped_empty"] == {"codigo": 1}


def test_agreement_labels_are_case_insensitive(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=9)
    lines = ["tj_id,human_label"] + [f"{i},{model_label(i).capitalize()}" for i in range(1, 10)]
    (tmp_path / "h.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    data, _ = run_agreement_json(tmp_path, capsys, *agreement_argv(
        tmp_path, rubric, results, "--human", str(tmp_path / "h.csv"), "--json"))
    assert data["columns"]["human_label"]["raw_agreement"]["value"] == 1.0


def test_agreement_unknown_values_are_listed_when_few(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    assert cli.main(agreement_argv(tmp_path, rubric, results, "--human",
                                   str(tmp_path / "d.csv"), "--human-column", "codigo")) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "column codigo has values that are not labels" in err
    assert "'1' (" in err and "'3' (" in err
    assert "economia, salud, otro" in err and "--map 1=economia" in err


def test_agreement_does_not_list_free_text(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path)
    assert cli.main(agreement_argv(tmp_path, rubric, results, "--human",
                                   str(tmp_path / "d.csv"),
                                   "--human-column", "respuesta")) == 2
    err = capsys.readouterr().err
    assert "MENSAJE" not in err
    assert ("column respuesta has 60 distinct values that are not labels; it looks like "
            "free text — check --human-column") in err


def test_agreement_errors(workdir, tmp_path, capsys):
    rubric, results = ag_setup(tmp_path, n=9)
    human = str(tmp_path / "d.csv")
    cases = [
        (["--human", human], "no column 'human_label'"),
        (["--human", human, "--human-column", "codigo", "--map", "1"], "CODE=label"),
        (["--human", human, "--human-column", "codigo", "--map", "1=nada"], "not a label"),
        (["--human", human, "--human-column", "codigo", "--map", "1=otro",
          "--map", "1=salud"], "twice"),
        (["--human", str(results)], "CSV/TSV/Excel"),
    ]
    for extra, match in cases:
        assert cli.main(agreement_argv(tmp_path, rubric, results, *extra)) == 2
        err = capsys.readouterr().err
        assert err.startswith("error: ") and match in err, (extra, err)
    assert "folio, respuesta, codigo, otro_codigo" in (
        cli.main(agreement_argv(tmp_path, rubric, results, "--human", human)) and
        capsys.readouterr().err)


# --- review ---------------------------------------------------------------------------

def write_review_inputs(tmp_path, explain=False):
    lines = ["folio,respuesta"] + [f"{i},MENSAJE {i}" for i in range(1, 7)]
    (tmp_path / "d.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    votes = {1: "aaa", 2: "aab", 3: "abc", 4: "aab", 5: "a"}   # 5 is incomplete, 6 has none
    names = {"a": "delito", "b": "no_delito", "c": "unk"}
    rows = []
    for i, v in votes.items():
        for f, ch in enumerate(v, start=1):
            row = {"id": i, "formulation": f, "label": names[ch], "engine": "claude",
                   "model": "haiku", "model_id": "m-1"}
            if explain:
                row["explanation"] = f"razon {i}.{f}"
            rows.append(row)
    path = tmp_path / "r.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def review_argv(tmp_path, *extra):
    return ["review", str(tmp_path / "r.jsonl"), "--input", str(tmp_path / "d.csv"),
            "--text-column", "respuesta", "--rubric", str(RUBRIC_FILE),
            "--out", str(tmp_path / "review.csv"), *extra]


def test_review_end_to_end(workdir, tmp_path, capsys):
    write_review_inputs(tmp_path)
    assert cli.main(review_argv(tmp_path)) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == (f"3 of 4 complete texts have formulations that disagree (75%); "
                      f"wrote {tmp_path / 'review.csv'}, most split first")
    assert out[1] == "1 incomplete texts were left out"
    assert (tmp_path / "review.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    rows = read_csv_rows(tmp_path / "review.csv")
    assert [r["tj_id"] for r in rows] == ["3", "2", "4"]
    assert list(rows[0]) == ["tj_id", "text", "tj_votes", "tj_label", "tj_label_1",
                             "tj_label_2", "tj_label_3", "reviewer_label", "reviewer_note"]
    assert rows[0]["text"] == "MENSAJE 3" and rows[0]["tj_votes"] == "delito:1|no_delito:1|unk:1"
    assert rows[0]["reviewer_label"] == rows[0]["reviewer_note"] == ""


def test_review_includes_explanations_when_present(workdir, tmp_path):
    write_review_inputs(tmp_path, explain=True)
    assert cli.main(review_argv(tmp_path, "--no-bom")) == 0
    raw = (tmp_path / "review.csv").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    rows = read_csv_rows(tmp_path / "review.csv")
    assert rows[0]["tj_explanation_2"] == "razon 3.2"


def test_review_refuses_to_overwrite(workdir, tmp_path, capsys):
    write_review_inputs(tmp_path)
    (tmp_path / "review.csv").write_text("reviewed by hand")
    assert cli.main(review_argv(tmp_path)) == 2
    assert "already exists" in capsys.readouterr().err
    assert (tmp_path / "review.csv").read_text() == "reviewed by hand"
    assert cli.main(review_argv(tmp_path, "--force")) == 0
    assert len(read_csv_rows(tmp_path / "review.csv")) == 3


def test_review_with_no_disagreements(workdir, tmp_path, capsys):
    write_review_inputs(tmp_path)
    rows = [json.loads(x) for x in (tmp_path / "r.jsonl").read_text().splitlines()]
    kept = [r for r in rows if r["id"] in (1, 5)]
    (tmp_path / "r.jsonl").write_text("".join(json.dumps(r) + "\n" for r in kept))
    assert cli.main(review_argv(tmp_path)) == 0
    out = capsys.readouterr().out
    assert out.startswith("0 of 1 complete texts have formulations that disagree (0%)")
    text = (tmp_path / "review.csv").read_text(encoding="utf-8-sig").splitlines()
    assert text == ["tj_id,text,tj_votes,tj_label,tj_label_1,tj_label_2,tj_label_3,"
                    "reviewer_label,reviewer_note"]


# --- background jobs: start, status, stop, _job-run ---------------------------

from text_judge import jobs as jobsmod  # noqa: E402


def predict_args(tmp_path, *extra):
    return ["--input", str(write_input(tmp_path / "in.jsonl")),
            "--rubric", str(RUBRIC_FILE), "--out", str(tmp_path / "res.jsonl"), *extra]


def test_start_creates_and_spawns(workdir, tmp_path, monkeypatch, capsys):
    spawned = []
    monkeypatch.setattr(jobsmod, "spawn", lambda job_dir: spawned.append(job_dir) or 77)
    assert cli.main(["start", *predict_args(tmp_path)]) == 0
    (job_dir,) = spawned
    out = capsys.readouterr().out
    assert f"job: {job_dir.name}" in out
    assert str(job_dir / "log.txt") in out
    assert f"check progress with: status {job_dir.name}" in out
    assert f"stop it with: stop {job_dir.name}" in out
    assert "if it sleeps, the job pauses" in out
    assert json.loads((job_dir / "job.json").read_text())["argv"][0] == "--input"


def test_start_errors_start_nothing(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(jobsmod, "spawn",
                        lambda job_dir: pytest.fail("must not start anything"))
    assert cli.main(["start", *predict_args(tmp_path, "--max-calls", "3")]) == 2
    assert "error:" in capsys.readouterr().err
    assert cli.main(["start", "--bogus"]) == 2
    assert "error: not valid predict arguments" in capsys.readouterr().err


def test_status_lists_and_shows_jobs(workdir, tmp_path, monkeypatch, capsys):
    assert cli.main(["status"]) == 0
    assert "no jobs" in capsys.readouterr().out
    monkeypatch.setattr(jobsmod, "spawn", lambda job_dir: 77)
    cli.main(["start", *predict_args(tmp_path)])
    job_id = capsys.readouterr().out.split()[1]
    (tmp_path / "res.jsonl").write_text(
        "".join(json.dumps({"id": i, "formulation": 0, "label": "delito",
                            "time": f"2027-01-15T08:00:0{i}Z"}) + "\n"
                for i in range(3)))
    assert cli.main(["status"]) == 0
    line = capsys.readouterr().out.strip()
    assert line.startswith(f"{job_id}  ")
    assert "3/12 pairs" in line and line.endswith(str(tmp_path / "res.jsonl"))
    assert cli.main(["status", job_id]) == 0
    detail = capsys.readouterr().out
    assert "estimated time left:" in detail and "engine:" in detail
    assert cli.main(["status", job_id, "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["id"] == job_id and d["pairs_done"] == 3 and d["pairs_total"] == 12
    assert d["eta_hours"] is not None
    assert cli.main(["status", "--json"]) == 0
    assert [j["id"] for j in json.loads(capsys.readouterr().out)] == [job_id]


def test_status_shows_died_and_waiting(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(jobsmod, "spawn", lambda job_dir: 77)
    cli.main(["start", *predict_args(tmp_path)])
    job_id = capsys.readouterr().out.split()[1]
    job_dir = jobsmod.find_job(job_id)
    monkeypatch.setattr(jobsmod.os, "kill", lambda pid, sig: None)
    jobsmod.write_state(job_dir, status="waiting", pid=77,
                        next_attempt_at="2027-01-15T08:10:00Z")
    cli.main(["status", job_id])
    assert "next attempt at: 2027-01-15T08:10:00Z" in capsys.readouterr().out

    def gone(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(jobsmod.os, "kill", gone)
    cli.main(["status", job_id])
    assert f"{job_id}  died" in capsys.readouterr().out


def test_status_unknown_job(workdir, capsys):
    assert cli.main(["status", "nope"]) == 2
    assert "error: unknown job: nope" in capsys.readouterr().err
    assert cli.main(["stop", "nope"]) == 2
    assert "error: unknown job: nope" in capsys.readouterr().err


def test_stop_signals_the_group(workdir, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(jobsmod, "spawn", lambda job_dir: 77)
    cli.main(["start", *predict_args(tmp_path)])
    job_id = capsys.readouterr().out.split()[1]
    jobsmod.write_state(jobsmod.find_job(job_id), status="running", pid=77)
    killed = []
    monkeypatch.setattr(jobsmod.os, "kill", lambda pid, sig: None)
    monkeypatch.setattr(jobsmod.os, "killpg", lambda pg, sig: killed.append((pg, sig)))
    assert cli.main(["stop", job_id]) == 0
    assert killed == [(77, jobsmod.signal.SIGTERM)]
    assert "stopping" in capsys.readouterr().out


def test_job_run_calls_run_job(workdir, monkeypatch):
    seen = []
    monkeypatch.setattr(jobsmod, "run_job", lambda job_dir: seen.append(job_dir) or 5)
    assert cli.main(["_job-run", "/some/dir"]) == 5
    assert seen == ["/some/dir"]


def test_job_run_is_hidden_from_help(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert not [x for x in out.splitlines() if x.strip().startswith("_job-run")]
    assert "start" in out and "status" in out


def test_codex_prediction_and_usage(workdir, fake_codex, tmp_path, capsys):
    assert cli.main(["config", "models", "codex", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == ["best", "other"]
    out = tmp_path / "result.jsonl"
    args = ["predict", "--engine", "codex", "--pause", "0",
            "--input", str(write_input(tmp_path / "in.jsonl", 1)),
            "--rubric", str(RUBRIC_FILE), "--out", str(out)]
    assert cli.main(args) == 2
    assert "models.codex" in capsys.readouterr().err
    assert cli.main(args + ["--model", "manual"]) == 0
    assert "PRIVATE" not in str(capsys.readouterr())
    assert "PRIVATE" not in out.read_text()
    assert cli.main(["usage", "--engine", "codex", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    row, = report["summary"]["all"]
    assert row["model"] == "manual" and row["ok"] == 3 and row["input_tokens"] == 36
    ledger = Path(report["ledger"]).read_text()
    assert "PRIVATE" not in ledger and "texto 0" not in ledger
