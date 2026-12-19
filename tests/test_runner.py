import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from text_judge import runner, usage
from text_judge.config import RunSettings
from text_judge.engines import EngineError, EngineMissing, RateLimited
from text_judge.rubric import load_rubric
from text_judge.runner import (EXIT_ENGINE_FAILING, EXIT_ERROR, EXIT_LIMIT, EXIT_OK,
                               EXIT_RATE_LIMITED, load_done, predict)
from tests.conftest import FakeEngine

RUBRIC = load_rubric(Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json")
SETTINGS = RunSettings("fake", "m", 2.0, {"calls_per_5h": None, "calls_per_day": None})


@pytest.fixture
def run(tmp_path, fake_clock, corpus):
    logs = []

    def go(script=None, engine=None, records=None, **kw):
        engine = engine or FakeEngine(script=script)
        kw.setdefault("settings", SETTINGS)
        code = predict(records if records is not None else corpus, RUBRIC, engine,
                       tmp_path / "out" / "results.jsonl",
                       sleep=fake_clock.sleep, clock=fake_clock.clock,
                       log=logs.append, **kw)
        return code, engine

    go.logs = logs
    go.out = tmp_path / "out" / "results.jsonl"
    go.lines = lambda: ([json.loads(x) for x in go.out.read_text().splitlines()]
                        if go.out.exists() else [])
    (tmp_path / "out").mkdir()
    return go


def test_one_text_per_call_formulation_major(run, corpus):
    code, engine = run()
    assert code == EXIT_OK
    assert len(engine.prompts) == 12
    for prompt in engine.prompts:
        assert sum(r["text"] in prompt for r in corpus) == 1
    expected = [(rec["text"], k) for k in (1, 2, 3) for rec in corpus]
    for prompt, (text, k) in zip(engine.prompts, expected):
        assert text in prompt
        assert prompt == RUBRIC.formulations[k - 1].replace("{text}", text)
    assert [(d["id"], d["formulation"]) for d in run.lines()] == [
        (i, k) for k in (1, 2, 3) for i in range(4)]
    assert run.logs[-2] == "complete: 12/12 pairs"


def test_pause_between_calls(run, fake_clock):
    run()
    assert fake_clock.sleeps == [2.0] * 11


def test_results_have_no_text_or_response(run):
    run(["Veredicto: no_delito"])
    first = run.lines()[0]
    assert set(first) == {"id", "formulation", "label", "engine", "model",
                          "model_id", "rubric", "time"}
    assert first["label"] == "no_delito" and first["model_id"] == "fake-1"
    assert first["engine"] == "fake" and first["rubric"] == "delitos"
    text = run.out.read_text()
    assert "MARKER" not in text and "Veredicto" not in text
    datetime.strptime(first["time"], "%Y-%m-%dT%H:%M:%SZ")


def test_unk_is_recorded_and_counted(run):
    run(["no verdict here"])
    assert run.lines()[0]["label"] == "unk"
    assert any("1 unk so far" in m for m in run.logs)


def test_privacy_note_once(run):
    run(max_calls=2)
    notes = [m for m in run.logs if m.startswith("note: each text is sent")]
    assert notes == ["note: each text is sent to the model provider behind fake (m); "
                     "run `privacy` for what is stored and where."]
    run.logs.clear()
    run(max_calls=2)
    assert not [m for m in run.logs if m.startswith("note:")]


def test_resume_after_max_calls(run, fake_clock):
    code, first = run(max_calls=5)
    assert code == EXIT_OK and len(first.prompts) == 5
    assert any(m.startswith("incomplete: 7 pairs left") for m in run.logs)
    assert len(run.lines()) == 5
    code, second = run()
    assert code == EXIT_OK and len(second.prompts) == 7
    assert len(run.lines()) == 12
    assert {(d["id"], d["formulation"]) for d in run.lines()} == {
        (i, k) for i in range(4) for k in (1, 2, 3)}


def test_everything_done_makes_no_calls(run):
    run()
    run.logs.clear()
    code, engine = run()
    assert code == EXIT_OK and engine.prompts == []
    assert run.logs == ["complete: 12/12 pairs"]


def test_truncated_last_line_is_redone(run):
    run(max_calls=3)
    with open(run.out, "a", encoding="utf-8") as f:
        f.write('{"id": 3, "formulation": 1, "lab')
    assert load_done(run.out) == {(0, 1), (1, 1), (2, 1)}
    code, engine = run()
    assert code == EXIT_OK and len(engine.prompts) == 9
    assert load_done(run.out) == {(i, k) for i in range(4) for k in (1, 2, 3)}
    # the pair redone is a whole line, not glued to the truncated one
    good = []
    for line in run.out.read_text().splitlines():
        try:
            good.append(json.loads(line))
        except ValueError:
            pass
    assert len(good) == 12


def test_load_done_keeps_id_types(tmp_path):
    p = tmp_path / "r.jsonl"
    p.write_text('{"id": 1, "formulation": 1}\n{"id": "1", "formulation": 1}\n\n')
    assert load_done(p) == {(1, 1), ("1", 1)}
    assert load_done(tmp_path / "missing") == set()


def test_ledger_one_line_per_attempt(run):
    run()
    entries = usage.read_entries()
    assert len(entries) == 12 and all(e["ok"] for e in entries)
    assert entries[0]["engine"] == "fake" and entries[0]["model_id"] == "fake-1"


def test_ledger_records_failed_attempt(run):
    run([EngineError("boom")])
    entries = usage.read_entries()
    assert len(entries) == 13
    failed = [e for e in entries if not e["ok"]]
    assert len(failed) == 1 and failed[0]["error"] == "engine_error"
    assert len(run.lines()) == 12


def test_ledger_records_rate_limited(run):
    run([RateLimited("limit")])
    failed = [e for e in usage.read_entries() if not e["ok"]]
    assert [e["error"] for e in failed] == ["rate_limited"]


def test_rate_limited_backoff_then_success(run, fake_clock):
    code, engine = run([RateLimited("x"), RateLimited("x")])
    assert code == EXIT_OK
    assert fake_clock.sleeps[:2] == [30, 60]
    assert len(run.lines()) == 12
    # the same first pair was retried each time
    assert engine.prompts[0] == engine.prompts[1] == engine.prompts[2]


def test_rate_limited_five_times_stops(run, fake_clock):
    code, engine = run([RateLimited("x")] * 5)
    assert code == EXIT_RATE_LIMITED
    assert fake_clock.sleeps == [30, 60, 120, 240]
    assert len(engine.prompts) == 5 and run.lines() == []
    assert any("rate limited 5 times in a row" in m for m in run.logs)
    assert any(m.startswith("incomplete: 12 pairs left") for m in run.logs)


def test_rate_limited_counter_resets_after_success(run):
    script = [RateLimited("x")] * 3 + ["Veredicto: delito"] + [RateLimited("x")] * 3
    code, _ = run(script)
    assert code == EXIT_OK


def test_rate_limited_backoff_never_crosses_max_seconds(run, fake_clock):
    code, engine = run([RateLimited("x")] * 3, max_seconds=80)
    assert code == EXIT_RATE_LIMITED
    assert fake_clock.sleeps == [30]      # the 60 s backoff would pass 80 s
    assert len(engine.prompts) == 2


def test_engine_error_retried_then_ok(run):
    code, engine = run([EngineError("a"), EngineError("b")])
    assert code == EXIT_OK and len(run.lines()) == 12
    assert len(engine.prompts) == 14


def test_engine_error_three_times_skips_pair(run):
    code, engine = run([EngineError("a")] * 3)
    assert code == EXIT_OK
    assert len(engine.prompts) == 3 + 11
    assert len(run.lines()) == 11
    assert (0, 1) not in {(d["id"], d["formulation"]) for d in run.lines()}
    assert any(m.startswith("incomplete: 1 pairs left") for m in run.logs)
    # resuming retries only the skipped pair
    code, again = run()
    assert len(again.prompts) == 1 and len(run.lines()) == 12


def test_engine_failing_stops_after_five_skipped_pairs(run):
    code, engine = run([EngineError("a")] * 15)
    assert code == EXIT_ENGINE_FAILING
    assert len(engine.prompts) == 15 and run.lines() == []


def test_failed_pairs_counter_resets_on_success(run):
    script = ([EngineError("a")] * 12 + ["Veredicto: delito"]
              + [EngineError("a")] * 12)
    code, _ = run(script)
    assert code == EXIT_OK


def test_engine_missing_stops_at_once(run):
    code, engine = run([EngineMissing("claude: command not found")])
    assert code == EXIT_ERROR
    assert len(engine.prompts) == 1
    assert any("command not found" in m for m in run.logs)
    assert usage.read_entries() == []


def test_call_limit_stops_before_the_call(run, monkeypatch):
    checks = []

    def fake_check(engine, limits, **kw):
        checks.append(engine)
        if len(checks) == 3:
            return usage.LimitHit("calls_per_5h", 2, 2,
                                  datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc), engine)
        return None

    monkeypatch.setattr(usage, "check_limits", fake_check)
    code, engine = run()
    assert code == EXIT_LIMIT
    assert len(engine.prompts) == 2
    assert any("limit calls_per_5h reached for fake" in m for m in run.logs)
    assert any(m.startswith("incomplete: 10 pairs left") for m in run.logs)


def test_real_limit_from_the_ledger(run):
    settings = RunSettings("fake", "m", 2.0, {"calls_per_5h": 3, "calls_per_day": None})
    code, engine = run(settings=settings)
    assert code == EXIT_LIMIT and len(engine.prompts) == 3
    # a second invocation is refused at once: the ledger already holds 3 calls
    code, engine = run(settings=settings)
    assert code == EXIT_LIMIT and engine.prompts == []


def test_max_seconds_budget(run, fake_clock):
    code, engine = run(max_seconds=10)
    assert code == EXIT_OK
    # calls at t = 0, 2, 4, 6, 8, 10 (the budget is checked before the pause)
    assert len(engine.prompts) == 6
    assert any(m.startswith("incomplete: 6 pairs left") for m in run.logs)


def test_keep_responses(run, tmp_path):
    kept = tmp_path / "kept" / "responses.jsonl"
    kept.parent.mkdir()
    run(["Veredicto: no_delito\nExplicación breve: por qué"], keep_responses=kept)
    lines = [json.loads(x) for x in kept.read_text().splitlines()]
    assert len(lines) == 12
    assert lines[0] == {"id": 0, "formulation": 1,
                        "response": "Veredicto: no_delito\nExplicación breve: por qué"}
    assert "Explicación" not in run.out.read_text()


def test_progress_and_summary_lines(run):
    run()
    assert any("12/12 pairs, 0 unk so far, 12 calls" in m and "calls/min" in m
               for m in run.logs)
    assert run.logs[-1] == "this run: 12 calls, 120 input tokens, 24 output tokens, - USD reported"


def test_progress_every_20_calls(run, corpus):
    records = [{"id": i, "text": f"t{i}"} for i in range(10)]
    run(records=records)   # 30 calls
    progress = [m for m in run.logs if "calls/min" in m]
    assert len(progress) == 2   # at call 20 and at the end


# --- three labels (multi-class) ---------------------------------------------------

def test_predict_three_label_rubric(tmp_path, fake_clock, corpus):
    from text_judge.rubric import Rubric
    rubric = Rubric(
        name="three", labels=("alpha", "beta", "gamma"), negative="gamma",
        verdict_key="Verdict", explanation_key="Why",
        formulations=("{text} [alpha, beta or gamma]", "{text} [gamma, beta or alpha]"))
    engine = FakeEngine(script=[
        "Verdict: [alpha, beta or gamma]\nVerdict: beta\nWhy: x",
        "Verdict: gamma", "Verdict: alpha", "no verdict here",
        "Verdict: [gamma, beta or alpha]\nVerdict: beta", "Verdict: gamma",
        "Verdict: alpha", "Verdict: alpha",
    ])
    out = tmp_path / "results.jsonl"
    code = predict(corpus, rubric, engine, out, settings=SETTINGS,
                   sleep=fake_clock.sleep, clock=fake_clock.clock, log=lambda m: None)
    assert code == EXIT_OK
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert [(d["id"], d["formulation"], d["label"]) for d in lines] == [
        (0, 1, "beta"), (1, 1, "gamma"), (2, 1, "alpha"), (3, 1, "unk"),
        (0, 2, "beta"), (1, 2, "gamma"), (2, 2, "alpha"), (3, 2, "alpha")]
    assert all("Verdict" not in json.dumps(d) for d in lines)


# --- explain and stats ------------------------------------------------------------


def explained_rubric():
    from dataclasses import replace
    return replace(RUBRIC, explanation_key="Explicación breve")


def test_explain_stores_the_sentence_and_never_the_reply(tmp_path, fake_clock, corpus):
    reply = "Veredicto: delito\nExplicación breve: Describe un robo. SECRETO-LARGO"
    engine = FakeEngine(script=[reply] * 12)
    out = tmp_path / "r.jsonl"
    code = predict(corpus, explained_rubric(), engine, out, settings=SETTINGS,
                   sleep=fake_clock.sleep, clock=fake_clock.clock, log=lambda m: None,
                   explain=True)
    assert code == EXIT_OK
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert {d["explanation"] for d in lines} == {"Describe un robo. SECRETO-LARGO"}
    assert "Veredicto" not in out.read_text()


def test_explain_key_is_null_when_there_is_no_explanation(tmp_path, fake_clock, corpus):
    out = tmp_path / "r.jsonl"
    predict(corpus[:1], explained_rubric(), FakeEngine(), out, settings=SETTINGS,
            sleep=fake_clock.sleep, clock=fake_clock.clock, log=lambda m: None,
            explain=True)
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    assert lines and all("explanation" in d and d["explanation"] is None for d in lines)


def test_without_explain_the_lines_are_as_before(run):
    run()
    assert all("explanation" not in d for d in run.lines())


class SlowEngine(FakeEngine):
    """Each call takes 3 fake seconds."""

    def __init__(self, clock, **kw):
        super().__init__(**kw)
        self.clock = clock

    def judge(self, prompt):
        self.clock.now += 3
        return super().judge(prompt)


def test_stats_on_completion(tmp_path, fake_clock, corpus):
    engine = SlowEngine(fake_clock)
    stats = {}
    predict(corpus, RUBRIC, engine, tmp_path / "r.jsonl", settings=SETTINGS,
            sleep=fake_clock.sleep, clock=fake_clock.clock, log=lambda m: None,
            stats=stats)
    assert stats["calls"] == 12 and stats["written"] == 12
    assert stats["call_seconds"] == pytest.approx(36)        # the pauses are excluded
    assert stats["elapsed_seconds"] == pytest.approx(36 + 11 * 2.0)
    assert stats["input_tokens"] == 120 and stats["output_tokens"] == 24
    assert stats["cost_usd"] is None and stats["credits"] is None


def test_stats_on_a_budget_stop(tmp_path, fake_clock, corpus):
    stats = {}
    predict(corpus, RUBRIC, SlowEngine(fake_clock), tmp_path / "r.jsonl", settings=SETTINGS,
            sleep=fake_clock.sleep, clock=fake_clock.clock, log=lambda m: None,
            max_calls=5, stats=stats)
    assert stats["calls"] == 5 and stats["written"] == 5
    assert stats["call_seconds"] == pytest.approx(15)


def test_stats_with_an_empty_work_list(tmp_path, fake_clock, corpus):
    out = tmp_path / "r.jsonl"
    kw = dict(settings=SETTINGS, sleep=fake_clock.sleep, clock=fake_clock.clock,
              log=lambda m: None)
    predict(corpus, RUBRIC, FakeEngine(), out, **kw)
    stats = {"stale": 1}
    predict(corpus, RUBRIC, FakeEngine(), out, stats=stats, **kw)
    assert stats["calls"] == 0 and stats["written"] == 0
    assert stats["input_tokens"] is None and stats["call_seconds"] == 0


def test_stats_count_failed_calls(tmp_path, fake_clock, corpus):
    class Failing(SlowEngine):
        def judge(self, prompt):
            self.clock.now += 3
            raise EngineError("boom")

    stats = {}
    code = predict(corpus[:1], RUBRIC, Failing(fake_clock), tmp_path / "r.jsonl",
                   settings=SETTINGS, sleep=fake_clock.sleep, clock=fake_clock.clock,
                   log=lambda m: None, stats=stats)
    assert code == EXIT_OK
    assert stats["written"] == 0 and stats["calls"] == 9     # 3 pairs x 3 attempts
    assert stats["call_seconds"] == pytest.approx(27)
