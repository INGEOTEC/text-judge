import json

import pytest

from text_judge import estimate as est
from text_judge.data import DataError
from text_judge.estimate import (DEFAULT_SECONDS_PER_CALL, estimate, format_estimate,
                                 human_duration, pilot_warnings, read_pilot)

NO_LIMITS = {"calls_per_5h": None, "calls_per_day": None}
PILOT = {"engine": "claude", "model": "haiku", "seconds_per_call": 10.0,
         "input_tokens_per_call": 600.0, "output_tokens_per_call": 40.0,
         "cost_usd_per_call": 0.00082, "credits_per_call": None}


def run(**kw):
    kw.setdefault("pause", 2.0)
    kw.setdefault("limits", NO_LIMITS)
    kw.setdefault("pilot", PILOT)
    return estimate(5000, 3, kw.pop("done", 0), **kw)


def test_no_limits():
    e = run()
    assert e["calls"] == 15000 and e["measured"] is True
    assert e["hours_at_pace"] == pytest.approx(50.0)
    assert e["hours"] == pytest.approx(50.0) and e["limited_by"] == "pace"
    assert e["hours_by_5h"] is None and e["hours_by_day"] is None
    assert human_duration(e["hours"]) == "about 2.1 days"
    assert e["input_tokens"] == pytest.approx(9_000_000)
    assert e["output_tokens"] == pytest.approx(600_000)
    assert e["cost_usd"] == pytest.approx(12.3)
    assert e["credits"] is None


def test_the_5h_limit():
    e = run(limits={"calls_per_5h": 100, "calls_per_day": None})
    assert e["hours_by_5h"] == 745 and e["hours"] == 745
    assert e["limited_by"] == "calls_per_5h"


def test_the_daily_limit():
    e = run(limits={"calls_per_5h": None, "calls_per_day": 1000})
    assert e["hours_by_day"] == 14 * 24 and e["limited_by"] == "calls_per_day"


def test_both_limits_the_larger_wins():
    e = run(limits={"calls_per_5h": 100, "calls_per_day": 400})
    assert e["hours_by_5h"] == 745 and e["hours_by_day"] == 37 * 24
    assert e["limited_by"] == "calls_per_day" and e["hours"] == 888


def test_a_limit_that_is_not_binding():
    e = run(limits={"calls_per_5h": 100000, "calls_per_day": None})
    assert e["hours_by_5h"] == 0 and e["limited_by"] == "pace"


def test_zero_calls():
    e = estimate(10, 3, 30, pause=2.0, limits={"calls_per_5h": 5, "calls_per_day": 5},
                 pilot=PILOT)
    assert e["calls"] == 0 and e["hours"] == 0 and e["limited_by"] == "pace"
    assert e["input_tokens"] == 0
    assert estimate(10, 3, 99, pause=2.0, limits=NO_LIMITS)["calls"] == 0


def test_partial_progress():
    e = run(done=5000)
    assert e["calls"] == 10000 and e["done_pairs"] == 5000


def test_without_a_pilot():
    e = run(pilot=None)
    assert e["measured"] is False and e["seconds_per_call"] == DEFAULT_SECONDS_PER_CALL
    assert e["input_tokens"] is None and e["output_tokens"] is None
    assert e["cost_usd"] is None and e["credits"] is None
    assert e["hours"] == pytest.approx(50.0)


def test_a_pilot_without_seconds_is_a_guess():
    e = run(pilot={"seconds_per_call": None})
    assert e["measured"] is False


@pytest.mark.parametrize("hours, expected", [
    (0, "about 1 minute"), (0.001, "about 1 minute"), (59 / 60, "about 59 minutes"),
    (1, "about 1.0 hours"), (47.9, "about 47.9 hours"), (48, "about 2.0 days"),
    (50, "about 2.1 days"), (0.5, "about 30 minutes"),
])
def test_human_duration(hours, expected):
    assert human_duration(hours) == expected


def test_format_with_a_pilot():
    e = run(pilot={**PILOT, "credits_per_call": 0.01})
    lines = format_estimate(e, engine="claude", model="haiku", pilot=PILOT).splitlines()
    assert lines[0] == "texts to label: 5,000 (3 formulations each)"
    assert lines[1] == "calls still to make: 15,000"
    assert lines[2] == ("time: about 2.1 days (10.0 s per call measured in the pilot, "
                        "plus a 2 s pause)")
    assert lines[3] == "tokens: about 9,000,000 input and 600,000 output (from the pilot)"
    assert lines[4] == "cost reported by the host: about 12.30 USD"
    assert lines[5] == "Copilot credits: about 150"
    assert lines[-1].startswith("note: approximate;")
    assert len(lines) == 7


def test_format_with_a_limit():
    e = run(limits={"calls_per_5h": 100, "calls_per_day": None})
    text = format_estimate(e, engine="claude", model="haiku", pilot=PILOT)
    assert ("your call limit of 100 calls every 5 hours makes it at least "
            "31.0 days") in text
    daily = run(limits={"calls_per_5h": None, "calls_per_day": 1000})
    assert "your call limit of 1,000 calls per day makes it at least 14.0 days" in \
        format_estimate(daily, engine="claude", model="haiku", pilot=PILOT)


def test_format_without_a_pilot():
    e = run(pilot=None)
    text = format_estimate(e, engine="claude", model="haiku")
    assert ("time: about 2.1 days (a rough guess of 10 s per call; run a pilot to "
            "measure it)") in text
    assert "tokens and cost: unknown until a pilot runs" in text
    assert "USD" not in text and "credits" not in text


def test_format_with_missing_figures():
    pilot = {"engine": "claude", "model": "haiku", "seconds_per_call": 3.0}
    e = run(pilot=pilot)
    text = format_estimate(e, engine="claude", model="haiku", pilot=pilot)
    assert "tokens: not reported by the host" in text
    assert "USD" not in text and "credits" not in text
    only_in = {**pilot, "input_tokens_per_call": 100}
    text = format_estimate(run(pilot=only_in), engine="claude", model="haiku",
                           pilot=only_in)
    assert "tokens: about 1,500,000 input (from the pilot)" in text


def test_the_engine_and_model_warning():
    assert pilot_warnings(PILOT, "claude", "haiku") == []
    assert pilot_warnings(None, "claude", "haiku") == []
    text = format_estimate(run(), engine="copilot", model="gpt", pilot=PILOT)
    assert "warning: the pilot measured claude/haiku, the run will use copilot/gpt" in text
    text = format_estimate(run(), engine="claude", model="sonnet", pilot=PILOT)
    assert "the run will use claude/sonnet" in text


def test_read_pilot(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps(PILOT))
    assert read_pilot(path) == PILOT
    with pytest.raises(DataError, match="cannot read the pilot summary"):
        read_pilot(tmp_path / "missing.json")
    path.write_text("[1]")
    with pytest.raises(DataError, match="not a pilot summary"):
        read_pilot(path)
    path.write_text("{")
    with pytest.raises(DataError, match="cannot read"):
        read_pilot(path)


def test_module_never_imports_an_engine():
    assert not hasattr(est, "get_engine")
