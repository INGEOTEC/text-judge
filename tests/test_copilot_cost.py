import json
from pathlib import Path

import pytest

from text_judge import cli, runner
from text_judge.config import RunSettings
from text_judge.engines import CopilotEngine, ENGINES
from text_judge.engines.base import Reply
from text_judge.rubric import load_rubric
from tests.conftest import FakeEngine

RUBRIC = load_rubric(Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json")
SETTINGS = RunSettings("fake", "m", 0.0, {"calls_per_5h": None, "calls_per_day": None})


def snap(used, remaining=None, t="2026-12-18T22:00:00Z"):
    return {"time": t, "credits_used": float(used),
            "remaining": 1500.0 - used if remaining is None else remaining,
            "entitlement": 1500.0, "timestamp_utc": "2026-12-18T22:00:00.000Z",
            "reset": "2027-01-01T00:00:00.000Z"}


class AccountEngine(FakeEngine):
    """A fake engine whose balance goes through a list of snapshots."""

    def __init__(self, snapshots, **kw):
        super().__init__(**kw)
        self.snapshots = list(snapshots)

    def account_snapshot(self):
        return self.snapshots.pop(0)

    def judge(self, prompt):
        r = super().judge(prompt)
        return Reply(r.text, r.model_id, r.input_tokens, r.output_tokens, None, 0.13)


@pytest.fixture
def go(tmp_path, fake_clock, corpus):
    out = tmp_path / "runs" / "res.jsonl"
    out.parent.mkdir()
    logs = []

    def run(engine, records=None, **kw):
        code = runner.predict(records or corpus[:2], RUBRIC, engine, out, settings=SETTINGS,
                              sleep=fake_clock.sleep, clock=fake_clock.clock,
                              log=logs.append, **kw)
        return code

    run.out, run.logs = out, logs
    run.cost = runner.cost_path(out)
    return run


def cost_lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


def test_cost_path():
    assert str(runner.cost_path("/a/b.jsonl")) == "/a/b.jsonl.cost.jsonl"


def test_runner_writes_the_cost_file(go):
    engine = AccountEngine([snap(100), snap(106)])
    assert go(engine) == runner.EXIT_OK
    (line,) = cost_lines(go.cost)
    assert line["engine"] == "fake" and line["model"] == "m"
    assert line["calls"] == 6 and line["pairs_written"] == 6
    assert line["credits_reported"] == pytest.approx(0.78)
    assert line["delta"] == 6.0 and line["remaining_drop"] == 6.0
    assert line["start"]["credits_used"] == 100.0 and line["end"]["credits_used"] == 106.0
    assert any(m == "account: 6 used in this invocation (1400 → 1394 remaining)"
               for m in go.logs)


def test_no_snapshot_support_means_no_file(go):
    engine = FakeEngine()
    assert go(engine) == runner.EXIT_OK
    assert not go.cost.exists()
    assert not any(m.startswith("account:") for m in go.logs)


def test_end_snapshot_missing_gives_null_delta(go):
    engine = AccountEngine([snap(100), None])
    assert go(engine) == runner.EXIT_OK
    (line,) = cost_lines(go.cost)
    assert line["delta"] is None and line["end"] is None
    assert line["remaining_drop"] is None
    assert line["start"]["credits_used"] == 100.0
    assert "account: balance not available" in go.logs


def test_both_snapshots_missing_writes_nothing_and_keeps_the_exit_code(go):
    engine = AccountEngine([None, None])
    assert go(engine) == runner.EXIT_OK
    assert not go.cost.exists()
    assert "account: balance not available" in go.logs


def test_snapshot_that_raises_never_breaks_the_run(go):
    class Boom(AccountEngine):
        def account_snapshot(self):
            raise RuntimeError("endpoint down")

    assert go(Boom([])) == runner.EXIT_OK
    assert len(go.out.read_text().splitlines()) == 6
    assert not go.cost.exists()


def test_cost_is_written_whatever_the_exit_code(go):
    from text_judge.engines import RateLimited
    engine = AccountEngine([snap(100), snap(100.5)], script=[RateLimited("x")] * 5)
    assert go(engine) == runner.EXIT_RATE_LIMITED
    (line,) = cost_lines(go.cost)
    assert line["calls"] == 5 and line["pairs_written"] == 0
    assert line["delta"] == 0.5


def test_budget_exit_writes_the_cost_too(go):
    engine = AccountEngine([snap(100), snap(102)])
    assert go(engine, max_calls=2) == runner.EXIT_OK
    assert cost_lines(go.cost)[0]["calls"] == 2


def test_nothing_to_do_takes_no_snapshot(go):
    go(AccountEngine([snap(100), snap(106)]))
    engine = AccountEngine([])        # would raise if a snapshot were taken
    assert go(engine) == runner.EXIT_OK
    assert len(cost_lines(go.cost)) == 1


@pytest.fixture
def cost_file(tmp_path, monkeypatch):
    out = tmp_path / "res.jsonl"
    return out, runner.cost_path(out)


def write_cost(path, *lines):
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def test_copilot_cost_total_is_last_end_minus_first_start(cost_file, capsys):
    out, path = cost_file
    write_cost(
        path,
        {"time": "t1", "calls": 40, "delta": 4.0, "credits_reported": 5.2,
         "start": snap(100), "end": snap(104)},
        {"time": "t2", "calls": 30, "delta": 2.0, "credits_reported": 3.9,
         "start": snap(104), "end": snap(106, remaining=1393.5)})
    assert cli.main(["copilot-cost", str(out)]) == 0
    text = capsys.readouterr().out
    assert "total calls: 70" in text
    assert "last end - first start): 6" in text
    assert "remaining: 1393.5 of 1500; resets 2027-01-01T00:00:00.000Z" in text
    assert "t1" in text and "t2" in text
    assert "exact only while nothing else uses this Copilot account" in text
    assert cli.main(["copilot-cost", str(out), "--json"]) == 0
    js = json.loads(capsys.readouterr().out)
    assert js["measured_cost"] == 6.0 and js["calls"] == 70
    assert js["credits_reported"] == pytest.approx(9.1)
    assert js["remaining"] == 1393.5 and js["remaining_drop"] == pytest.approx(6.5)
    assert len(js["invocations"]) == 2


def test_copilot_cost_late_update_is_counted(cost_file, capsys):
    out, path = cost_file
    write_cost(path, {"time": "t1", "calls": 6, "delta": 0.0, "credits_reported": 0.8,
                      "start": snap(100), "end": snap(100)},
               {"refresh": snap(106)})
    cli.main(["copilot-cost", str(out), "--json"])
    js = json.loads(capsys.readouterr().out)
    assert js["measured_cost"] == 6.0          # the sum of the deltas would be 0


def test_copilot_cost_resumed_run_across_invocations(go, capsys):
    go(AccountEngine([snap(100), snap(103)]), max_calls=3)
    go(AccountEngine([snap(103), snap(109)]))
    assert cli.main(["copilot-cost", str(go.out), "--json"]) == 0
    js = json.loads(capsys.readouterr().out)
    assert js["calls"] == 6 and js["measured_cost"] == 9.0
    assert [r["delta"] for r in js["invocations"]] == [3.0, 6.0]


def test_copilot_cost_refresh(cost_file, monkeypatch, capsys):
    out, path = cost_file
    write_cost(path, {"time": "t1", "calls": 6, "delta": 0.0, "credits_reported": 0.8,
                      "start": snap(100), "end": snap(100)})
    monkeypatch.setattr(CopilotEngine, "account_snapshot", classmethod(lambda cls: snap(105)))
    assert cli.main(["copilot-cost", str(out), "--refresh", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["measured_cost"] == 5.0
    lines = cost_lines(path)
    assert lines[-1] == {"refresh": snap(105)}
    assert len(lines) == 2


def test_copilot_cost_refresh_unavailable(cost_file, monkeypatch, capsys):
    out, path = cost_file
    write_cost(path, {"time": "t1", "calls": 1, "start": snap(1), "end": snap(2)})
    monkeypatch.setattr(CopilotEngine, "account_snapshot", classmethod(lambda cls: None))
    assert cli.main(["copilot-cost", str(out), "--refresh"]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert len(cost_lines(path)) == 1


def test_copilot_cost_missing_file(tmp_path, capsys):
    assert cli.main(["copilot-cost", str(tmp_path / "nope.jsonl")]) == 2
    assert "no cost file" in capsys.readouterr().err


def test_copilot_cost_without_start(cost_file, capsys):
    out, path = cost_file
    write_cost(path, {"time": "t1", "calls": 2, "delta": None, "credits_reported": None,
                      "start": None, "end": snap(5)})
    assert cli.main(["copilot-cost", str(out)]) == 0
    assert "(credits_used, last end - first start): -" in capsys.readouterr().out
