import json
import multiprocessing
from datetime import datetime, timedelta, timezone

import pytest

from text_judge import usage
from text_judge.engines.base import Reply
from text_judge.usage import (check_limits, count_calls, count_today, ledger_path,
                              read_entries, record, summary)

NOW = datetime(2026, 12, 18, 15, 30, 0, tzinfo=timezone.utc)
LOCAL = datetime.now().astimezone().tzinfo


def entry(engine="claude", when=NOW, pid=1, **kw):
    d = {"time": when, "engine": engine, "model": "haiku", "model_id": "claude-haiku-5-5",
         "ok": True, "error": None, "input_tokens": 10, "output_tokens": 5,
         "cost_usd": 0.5, "credits": None, "pid": pid}
    d.update(kw)
    return d


def local_dt(*args):
    return datetime(*args, tzinfo=LOCAL)


def test_ledger_path_env(tmp_path):
    p = ledger_path()
    assert p == tmp_path / "state" / "usage.jsonl"


def test_ledger_path_xdg(tmp_path, monkeypatch):
    monkeypatch.delenv("TEXT_JUDGE_STATE_DIR")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert ledger_path() == tmp_path / "xdg" / "text-judge" / "usage.jsonl"
    assert ledger_path().parent.is_dir()


def test_record_full_reply():
    reply = Reply("Veredicto: delito", "claude-haiku-5-5", 422, 133, 0.0001087, None)
    e = record("claude", "haiku", reply=reply, now=NOW)
    assert e == {"time": "2026-12-18T15:30:00Z", "engine": "claude", "model": "haiku",
                 "model_id": "claude-haiku-5-5", "ok": True, "error": None,
                 "input_tokens": 422, "output_tokens": 133, "cost_usd": 0.0001087,
                 "credits": None, "pid": e["pid"]}
    lines = ledger_path().read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0]) == e


def test_record_unreported_fields_are_null():
    e = record("claude", "haiku", reply=Reply("t", "haiku"), now=NOW)
    assert e["ok"] is True
    for k in ("input_tokens", "output_tokens", "cost_usd", "credits"):
        assert e[k] is None


def test_record_error_has_no_message_or_text():
    e = record("claude", "haiku", error="rate_limited", now=NOW)
    assert e["ok"] is False and e["error"] == "rate_limited" and e["model_id"] is None
    assert e["input_tokens"] is None
    text = ledger_path().read_text()
    assert set(json.loads(text)) == {
        "time", "engine", "model", "model_id", "ok", "error", "input_tokens",
        "output_tokens", "cost_usd", "credits", "pid"}


def test_record_requires_reply_or_known_error():
    with pytest.raises(ValueError):
        record("claude", "haiku")
    with pytest.raises(ValueError):
        record("claude", "haiku", error="something else")


def test_record_default_now_and_non_utc_now():
    e = record("claude", "haiku", error="engine_error")
    assert e["time"].endswith("Z")
    e2 = record("claude", "haiku", error="engine_error",
                now=datetime(2026, 12, 18, 10, 0, 0, tzinfo=timezone(timedelta(hours=-6))))
    assert e2["time"] == "2026-12-18T16:00:00Z"


def test_read_entries_skips_malformed():
    record("claude", "haiku", reply=Reply("t", "m"), now=NOW)
    with open(ledger_path(), "a", encoding="utf-8") as f:
        f.write("\n")
        f.write('{"engine": "claude"}\n')                       # no time
        f.write('{"time": "yesterday", "engine": "claude"}\n')  # bad time
        f.write("[1, 2]\n")                                      # not an object
        f.write("not json\n")
        f.write('{"time": "2026-12-18T15:30:00Z", "engi')      # truncated, no newline
    entries = read_entries()
    assert len(entries) == 1
    assert entries[0]["time"] == NOW


def test_read_entries_missing_file(tmp_path):
    assert read_entries(tmp_path / "nope.jsonl") == []


def test_count_calls_5h_window():
    entries = [entry(when=NOW - timedelta(hours=4, minutes=59)),
               entry(when=NOW - timedelta(hours=5, minutes=1)),
               entry(engine="other", when=NOW - timedelta(minutes=1)),
               entry(ok=False, error="engine_error", when=NOW)]
    assert count_calls(entries, "claude", NOW - timedelta(hours=5)) == 2  # failed counts
    assert count_calls(entries, "other", NOW - timedelta(hours=5)) == 1


def test_count_today_local_day():
    now = local_dt(2026, 12, 18, 12, 0, 0)
    entries = [entry(when=local_dt(2026, 12, 17, 23, 59, 0)),
               entry(when=local_dt(2026, 12, 18, 0, 1, 0)),
               entry(when=local_dt(2026, 12, 18, 11, 0, 0)),
               entry(engine="other", when=local_dt(2026, 12, 18, 11, 0, 0))]
    assert count_today(entries, "claude", now) == 2


def test_check_limits_5h_hit_counts_all_pids():
    oldest = NOW - timedelta(hours=3)
    entries = [entry(when=oldest, pid=100), entry(when=NOW - timedelta(hours=1), pid=200),
               entry(when=NOW - timedelta(hours=6), pid=300)]
    hit = check_limits("claude", {"calls_per_5h": 2, "calls_per_day": None},
                       now=NOW, entries=entries)
    assert hit.name == "calls_per_5h" and hit.limit == 2 and hit.used == 2
    assert hit.frees_at == oldest + timedelta(hours=5)
    msg = hit.message()
    assert "calls_per_5h" in msg and "claude" in msg and "2 of 2" in msg
    assert "all text-judge processes" in msg and "local time" in msg


def test_check_limits_5h_overshoot_frees_later():
    times = [NOW - timedelta(hours=4), NOW - timedelta(hours=3), NOW - timedelta(hours=1)]
    hit = check_limits("claude", {"calls_per_5h": 2}, now=NOW,
                       entries=[entry(when=t) for t in times])
    assert hit.used == 3
    assert hit.frees_at == times[1] + timedelta(hours=5)


def test_check_limits_below_limit():
    entries = [entry(when=NOW - timedelta(hours=1))]
    assert check_limits("claude", {"calls_per_5h": 2}, now=NOW, entries=entries) is None


def test_check_limits_none_limits():
    entries = [entry() for _ in range(10)]
    assert check_limits("claude", {"calls_per_5h": None, "calls_per_day": None},
                        now=NOW, entries=entries) is None
    assert check_limits("claude", {}, now=NOW, entries=entries) is None


def test_check_limits_other_engine_not_counted():
    entries = [entry(engine="other") for _ in range(5)]
    assert check_limits("claude", {"calls_per_5h": 1}, now=NOW, entries=entries) is None


def test_check_limits_day_hit_and_midnight():
    now = local_dt(2026, 12, 18, 12, 0, 0)
    entries = [entry(when=local_dt(2026, 12, 18, 1, 0, 0))]
    hit = check_limits("claude", {"calls_per_day": 1}, now=now, entries=entries)
    assert hit.name == "calls_per_day" and hit.used == 1
    assert hit.frees_at == local_dt(2026, 12, 19, 0, 0, 0)
    assert "today" in hit.message()


def test_check_limits_5h_checked_first():
    now = local_dt(2026, 12, 18, 12, 0, 0)
    entries = [entry(when=local_dt(2026, 12, 18, 11, 0, 0))]
    hit = check_limits("claude", {"calls_per_5h": 1, "calls_per_day": 1},
                       now=now, entries=entries)
    assert hit.name == "calls_per_5h"


def test_check_limits_reads_ledger_by_default():
    record("claude", "haiku", reply=Reply("t", "m"))
    assert check_limits("claude", {"calls_per_5h": 1}) is not None


def _worker(n):
    for _ in range(n):
        record("claude", "haiku", reply=Reply("t", "m", 1, 1, 0.1))


def test_concurrent_records_are_intact():
    procs = [multiprocessing.Process(target=_worker, args=(50,)) for _ in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    lines = ledger_path().read_text().splitlines()
    assert len(lines) == 200
    assert all(isinstance(json.loads(line), dict) for line in lines)
    assert len({json.loads(line)["pid"] for line in lines}) == 4


def test_summary_sums_and_none():
    entries = [
        entry(when=NOW - timedelta(hours=1), input_tokens=10, output_tokens=5, cost_usd=0.25),
        entry(when=NOW - timedelta(hours=2), input_tokens=None, output_tokens=None,
              cost_usd=None),
        entry(when=NOW - timedelta(hours=3), ok=False, error="rate_limited", model_id=None,
              input_tokens=None, output_tokens=None, cost_usd=None),
        entry(when=NOW - timedelta(days=3), input_tokens=1, output_tokens=1, cost_usd=0.5),
        entry(engine="other", model="m2", model_id=None, when=NOW - timedelta(days=30),
              input_tokens=None, output_tokens=None, cost_usd=None),
    ]
    s = summary(entries, now=NOW)
    assert set(s) == {"5h", "today", "7d", "all"}
    by_model = {(r["engine"], r["model"]): r for r in s["5h"]}
    r = by_model[("claude", "claude-haiku-5-5")]
    assert (r["calls"], r["ok"], r["failed"]) == (2, 2, 0)
    assert r["input_tokens"] == 10 and r["output_tokens"] == 5 and r["cost_usd"] == 0.25
    assert r["unreported"] == 1 and r["credits"] is None
    failed = by_model[("claude", "haiku")]  # model_id None -> falls back to model
    assert (failed["calls"], failed["ok"], failed["failed"]) == (1, 0, 1)
    assert failed["input_tokens"] is None and failed["cost_usd"] is None
    assert failed["unreported"] == 1
    assert sum(r["calls"] for r in s["7d"]) == 4
    assert sum(r["calls"] for r in s["all"]) == 5
    only = summary(entries, now=NOW, engine="other")
    assert [r["engine"] for r in only["all"]] == ["other"] and only["5h"] == []
    assert only["all"][0]["input_tokens"] is None


def test_summary_empty():
    assert summary([], now=NOW) == {"5h": [], "today": [], "7d": [], "all": []}


def test_state_dir_env_and_xdg(tmp_path, monkeypatch):
    from text_judge.usage import state_dir
    assert state_dir() == tmp_path / "state"
    monkeypatch.delenv("TEXT_JUDGE_STATE_DIR")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert state_dir() == tmp_path / "xdg" / "text-judge"
    assert state_dir().is_dir()
    assert ledger_path() == state_dir() / "usage.jsonl"
    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert state_dir() == tmp_path / "home" / ".local" / "state" / "text-judge"
