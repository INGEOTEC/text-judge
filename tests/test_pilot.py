from types import SimpleNamespace

import pytest

from text_judge import pilot
from text_judge.rubric import Rubric, rubric_digest

RUBRIC = Rubric("r", ("a", "b"), "b", "V", ("{text} 1", "{text} 2", "{text} 3"),
                explanation_key="Why")


def records(n):
    return [{"id": i, "text": f"text {i}"} for i in range(1, n + 1)]


def test_pick_is_deterministic_and_keeps_input_order():
    recs = records(100)
    a = pilot.pick(recs, 25)
    assert a == pilot.pick(recs, 25)
    assert len(a) == 25
    assert [r["id"] for r in a] == sorted(r["id"] for r in a)
    assert a != recs[:25]
    assert pilot.pick(recs, 25, seed=1) != a


def test_pick_returns_everything_when_small():
    recs = records(10)
    assert pilot.pick(recs, 25) == recs
    assert pilot.pick(recs, 10) == recs
    assert pilot.pick(recs, 25) is not recs


def test_paths_are_named_after_the_digest(tmp_path):
    p = pilot.paths(tmp_path / "out", RUBRIC)
    digest = rubric_digest(RUBRIC)
    assert p == {"results": tmp_path / "out" / f"pilot-{digest}.jsonl",
                 "table": tmp_path / "out" / f"pilot-{digest}.csv",
                 "summary": tmp_path / "out" / f"pilot-{digest}.json"}
    edited = Rubric("r", ("a", "b"), "b", "V", ("{text} 1", "{text} 2", "{text} X"),
                    explanation_key="Why")
    assert pilot.paths(tmp_path / "out", edited)["results"] != p["results"]


SETTINGS = SimpleNamespace(pause=2.0)
ENGINE = SimpleNamespace(name="claude", model="haiku")


def test_summary_per_call_figures():
    stats = {"calls": 10, "written": 8, "call_seconds": 25.0, "elapsed_seconds": 50.0,
             "input_tokens": 800, "output_tokens": 160, "cost_usd": 0.4, "credits": None}
    s = pilot.summary(stats, SETTINGS, ENGINE, RUBRIC, 5)
    assert s["engine"] == "claude" and s["model"] == "haiku" and s["rubric"] == "r"
    assert s["digest"] == rubric_digest(RUBRIC)
    assert s["n_texts"] == 5 and s["k"] == 3 and s["pause"] == 2.0
    assert s["calls"] == 10 and s["written"] == 8
    assert s["seconds_per_call"] == pytest.approx(2.5)
    assert s["input_tokens_per_call"] == 100 and s["output_tokens_per_call"] == 20
    assert s["cost_usd_per_call"] == pytest.approx(0.05)
    assert s["credits_per_call"] is None
    assert s["time"].endswith("Z")
    assert set(s) == {"engine", "model", "rubric", "digest", "n_texts", "k", "pause",
                      "calls", "written", "seconds_per_call", "input_tokens_per_call",
                      "output_tokens_per_call", "cost_usd_per_call", "credits_per_call",
                      "time"}


def test_summary_without_reported_figures_or_pairs():
    stats = {"calls": 3, "written": 0, "call_seconds": 6.0, "elapsed_seconds": 6.0,
             "input_tokens": None, "output_tokens": None, "cost_usd": None,
             "credits": None}
    s = pilot.summary(stats, SETTINGS, ENGINE, RUBRIC, 5)
    assert s["seconds_per_call"] == 2.0
    assert s["input_tokens_per_call"] is None and s["cost_usd_per_call"] is None


def rows_for(recs, labels, expl):
    return pilot.pilot_rows(recs, labels, expl, RUBRIC)


def test_pilot_rows_and_columns():
    recs = [{"id": 7, "text": "hello"}, {"id": 8, "text": "bye"}]
    labels = {7: {1: "a", 2: "a", 3: "b"}, 8: {1: "b", 2: "b", 3: "b"}}
    expl = {7: {1: "one", 2: None, 3: "three"}}
    rows = rows_for(recs, labels, expl)
    assert list(rows[0]) == pilot.columns(RUBRIC) == [
        "tj_id", "text", "tj_label", "tj_agree", "tj_votes", "tj_label_1", "tj_label_2",
        "tj_label_3", "tj_explanation_1", "tj_explanation_2", "tj_explanation_3"]
    assert rows[0]["tj_label"] == "a" and rows[0]["tj_agree"] == "0"
    assert rows[0]["tj_votes"] == "a:2|b:1"
    assert rows[0]["tj_explanation_2"] == "" and rows[0]["tj_explanation_3"] == "three"
    assert rows[1]["tj_agree"] == "1" and rows[1]["tj_explanation_1"] == ""


def test_format_pilot_blocks_and_totals():
    recs = [{"id": 17, "text": "x" * 300}, {"id": 18, "text": "line one\nline two"},
            {"id": 19, "text": "third"}]
    labels = {17: {1: "a", 2: "a", 3: "b"}, 18: {1: "b", 2: "b", 3: "b"},
              19: {1: "unk", 2: "b", 3: "b"}}
    expl = {17: {1: "because", 2: "also", 3: "but"}, 18: {1: "e1"}}
    text = pilot.format_pilot(rows_for(recs, labels, expl), RUBRIC)
    lines = text.splitlines()
    assert lines[0] == "[id 17] a   votes a:2|b:1   formulations disagree"
    assert lines[1] == "  text: " + "x" * 200 + "…"
    assert lines[2:5] == ["  1 a: because", "  2 a: also", "  3 b: but"]
    assert "[id 18] b   votes b:3" in lines            # no disagreement flag
    assert "  text: line one line two" in lines
    assert "  1 b: e1" in lines and "  2 b: (no explanation)" in lines
    assert lines[-4:] == ["texts: 3", "final labels: a 1, b 2",
                          "formulations disagree: 2 of 3 texts", "unk labels: 1 of 9"]


def test_format_pilot_short_text_has_no_ellipsis():
    text = pilot.format_pilot(
        rows_for([{"id": 1, "text": "short"}], {1: {1: "a", 2: "a", 3: "a"}}, {}), RUBRIC)
    assert "  text: short\n" in text
