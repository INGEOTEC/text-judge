"""Estimate how long a full run takes and what it spends, from local numbers only.

The figures come from the summary a pilot wrote (``pilot-<digest>.json``): the
seconds an engine call took and the tokens, cost and credits the host reported.
Nothing here calls an engine or reads an account balance.
"""
from __future__ import annotations

import json
from math import ceil
from pathlib import Path

from text_judge.data import DataError

DEFAULT_SECONDS_PER_CALL = 10.0   # a cautious guess, used only without a pilot

NOTE = ("note: approximate; other use of the same account is not counted, and the "
        "host may slow down or refuse calls.")

_PER_CALL = ("input_tokens", "output_tokens", "cost_usd", "credits")


def _number(pilot, key):
    value = pilot.get(key) if pilot else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def estimate(n_texts: int, k: int, done_pairs: int, *, pause: float, limits: dict,
             pilot: dict | None = None) -> dict:
    """The calls still to make, the hours they take and the reported spending."""
    calls = max(n_texts * k - done_pairs, 0)
    measured_s = _number(pilot, "seconds_per_call")
    measured = measured_s is not None
    seconds_per_call = measured_s if measured else DEFAULT_SECONDS_PER_CALL
    hours_at_pace = calls * (seconds_per_call + pause) / 3600

    def by_limit(limit, window):
        if not limit:
            return None
        return (ceil(calls / limit) - 1) * window if calls > 0 else 0

    hours_by_5h = by_limit(limits.get("calls_per_5h"), 5)
    hours_by_day = by_limit(limits.get("calls_per_day"), 24)
    hours, limited_by = hours_at_pace, "pace"
    for name, value in (("calls_per_5h", hours_by_5h), ("calls_per_day", hours_by_day)):
        if value is not None and value > hours:
            hours, limited_by = value, name
    result = {
        "n_texts": n_texts, "k": k, "done_pairs": done_pairs, "pause": pause,
        "calls": calls, "seconds_per_call": seconds_per_call, "measured": measured,
        "hours_at_pace": hours_at_pace, "hours_by_5h": hours_by_5h,
        "hours_by_day": hours_by_day, "hours": hours, "limited_by": limited_by,
        "limits": {name: limits.get(name) for name in ("calls_per_5h", "calls_per_day")},
    }
    for key in _PER_CALL:
        per_call = _number(pilot, f"{key}_per_call")
        result[key] = None if per_call is None else calls * per_call
    return result


def human_duration(hours: float) -> str:
    if hours < 1:
        minutes = max(1, round(hours * 60))
        return f"about {minutes} minute{'' if minutes == 1 else 's'}"
    if hours < 48:
        return f"about {hours:.1f} hours"
    return f"about {hours / 24:.1f} days"


def _amount(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.2f}".rstrip("0").rstrip(".")


def pilot_warnings(pilot: dict | None, engine: str, model: str) -> list[str]:
    """A warning when the pilot measured another engine or model than the run uses."""
    if pilot and (pilot.get("engine"), pilot.get("model")) != (engine, model):
        return [f"warning: the pilot measured {pilot.get('engine')}/{pilot.get('model')}, "
                f"the run will use {engine}/{model}"]
    return []


def format_estimate(e: dict, *, engine: str, model: str, pilot: dict | None = None) -> str:
    """Plain language, one fact per line."""
    lines = [f"texts to label: {e['n_texts']:,} ({e['k']} formulations each)"]
    if e["done_pairs"]:
        lines.append(f"already done: {e['done_pairs']:,} pairs")
    lines.append(f"calls still to make: {e['calls']:,}")
    pause = f"{e['pause']:g} s pause"
    if e["measured"]:
        how = f"{e['seconds_per_call']:.1f} s per call measured in the pilot, plus a {pause}"
    else:
        how = (f"a rough guess of {e['seconds_per_call']:g} s per call; run a pilot to "
               "measure it")
    lines.append(f"time: {human_duration(e['hours_at_pace'])} ({how})")
    if e["limited_by"] != "pace":
        limit = e["limits"][e["limited_by"]]
        window = "every 5 hours" if e["limited_by"] == "calls_per_5h" else "per day"
        lines.append(f"your call limit of {limit:,} calls {window} makes it at least "
                     f"{human_duration(e['hours']).removeprefix('about ')}")
    if pilot is None:
        lines.append("tokens and cost: unknown until a pilot runs")
    else:
        if e["input_tokens"] is None and e["output_tokens"] is None:
            lines.append("tokens: not reported by the host")
        else:
            parts = []
            if e["input_tokens"] is not None:
                parts.append(f"{round(e['input_tokens']):,} input")
            if e["output_tokens"] is not None:
                parts.append(f"{round(e['output_tokens']):,} output")
            lines.append(f"tokens: about {' and '.join(parts)} (from the pilot)")
        if e["cost_usd"] is not None:
            lines.append(f"cost reported by the host: about {e['cost_usd']:,.2f} USD")
        if e["credits"] is not None:
            lines.append(f"Copilot credits: about {_amount(e['credits'])}")
    lines.extend(pilot_warnings(pilot, engine, model))
    lines.append(NOTE)
    return "\n".join(lines)


def read_pilot(path) -> dict:
    """The summary JSON a pilot wrote."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DataError(f"cannot read the pilot summary {path}: {exc}") from None
    if not isinstance(data, dict):
        raise DataError(f"{path} is not a pilot summary (expected a JSON object)")
    return data
