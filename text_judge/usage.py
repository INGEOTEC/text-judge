"""User-wide usage ledger: what text-judge itself has spent, and call limits.

The ledger is one append-only JSON-lines file, shared by every text-judge
process on the machine (every project and session) and guarded by ``flock``.
It records calls made by text-judge only. Other sessions of the same host
spend from the same account and are not visible here, so every figure is a
lower bound, never what is left in the account.

A line holds no text, no prompt and no project path; only the kind of an
error is stored, never its message.
"""
from __future__ import annotations

import fcntl
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

NOTE = ("note: these figures count only text-judge's own calls on this machine; "
        "other sessions of the same host (interactive work, other tools, other "
        "machines) spend from the same account and are not counted, so the real "
        "consumption is higher.")

ERROR_KINDS = ("rate_limited", "engine_error")
WINDOW_5H = timedelta(hours=5)
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def state_dir() -> Path:
    """``$TEXT_JUDGE_STATE_DIR``, else the XDG state directory; created."""
    env = os.environ.get("TEXT_JUDGE_STATE_DIR")
    if env:
        base = Path(env)
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "state") / "text-judge"
    base.mkdir(parents=True, exist_ok=True)
    return base


def ledger_path() -> Path:
    """``<state directory>/usage.jsonl``."""
    return state_dir() / "usage.jsonl"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def record(engine: str, model: str, *, reply=None, error: str | None = None,
           now: datetime | None = None) -> dict:
    """Append one line for one engine call (an attempt, successful or not)."""
    if reply is None and error not in ERROR_KINDS:
        raise ValueError(f"error must be one of {ERROR_KINDS} when there is no reply")
    now = now or _now()
    entry = {
        "time": now.astimezone(timezone.utc).strftime(_TIME_FORMAT),
        "engine": engine,
        "model": model,
        "model_id": reply.model_id if reply is not None else None,
        "ok": reply is not None,
        "error": None if reply is not None else error,
        "input_tokens": reply.input_tokens if reply is not None else None,
        "output_tokens": reply.output_tokens if reply is not None else None,
        "cost_usd": reply.cost_usd if reply is not None else None,
        "credits": reply.credits if reply is not None else None,
        "pid": os.getpid(),
    }
    line = json.dumps(entry, ensure_ascii=False)
    with open(ledger_path(), "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.write(line + "\n")
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    return entry


def _parse_time(value) -> datetime | None:
    try:
        return datetime.strptime(value, _TIME_FORMAT).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def read_entries(path=None) -> list[dict]:
    """All valid entries, with ``time`` as an aware datetime; bad lines are skipped."""
    path = Path(path) if path is not None else ledger_path()
    try:
        f = open(path, encoding="utf-8")
    except FileNotFoundError:
        return []
    entries = []
    with f:
        fcntl.flock(f, fcntl.LOCK_SH)
        try:
            lines = f.read().splitlines()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    for line in lines:
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        t = _parse_time(d.get("time"))
        if t is None:
            continue
        d["time"] = t
        entries.append(d)
    return entries


# --- windows ---------------------------------------------------------------

def count_calls(entries, engine: str, since: datetime) -> int:
    """Calls of ``engine`` after ``since``. Failed calls count: a refused call
    may still have spent quota."""
    return sum(1 for e in entries if e.get("engine") == engine and e["time"] > since)


def _same_local_day(t: datetime, now: datetime) -> bool:
    return t.astimezone().date() == now.astimezone().date()


def count_today(entries, engine: str, now: datetime | None = None) -> int:
    """Calls of ``engine`` on the local calendar day of ``now``."""
    now = now or _now()
    return sum(1 for e in entries
               if e.get("engine") == engine and _same_local_day(e["time"], now))


def _next_local_midnight(now: datetime) -> datetime:
    local = now.astimezone()
    tomorrow = datetime.combine(local.date() + timedelta(days=1), datetime.min.time())
    return tomorrow.astimezone()


@dataclass(frozen=True)
class LimitHit:
    name: str            # "calls_per_5h" | "calls_per_day"
    limit: int
    used: int
    frees_at: datetime   # when one more call becomes possible
    engine: str = ""

    def message(self) -> str:
        span = "in the last 5 h" if self.name == "calls_per_5h" else "today (local day)"
        when = self.frees_at.astimezone().strftime("%Y-%m-%d %H:%M")
        return (f"limit {self.name} reached for {self.engine}: {self.used} of "
                f"{self.limit} calls {span} (all text-judge processes on this "
                f"machine); the next call is possible after {when} local time")


def check_limits(engine: str, limits: dict, *, now: datetime | None = None,
                 entries=None) -> LimitHit | None:
    """Return the first limit that is reached (``calls_per_5h`` first), or None.

    The calls of every process count. The check and the call that follows are
    not atomic across processes, so two concurrent sessions can overshoot by a
    call or two; that is accepted (holding a lock across a model call would
    serialise every session).
    """
    now = now or _now()
    if entries is None:
        entries = read_entries()

    limit = limits.get("calls_per_5h")
    if limit is not None:
        since = now - WINDOW_5H
        times = sorted(e["time"] for e in entries
                       if e.get("engine") == engine and e["time"] > since)
        used = len(times)
        if used >= limit:
            # One more call is possible once enough old calls have left the window.
            frees_at = times[used - limit] + WINDOW_5H
            return LimitHit("calls_per_5h", limit, used, frees_at, engine)

    limit = limits.get("calls_per_day")
    if limit is not None:
        used = count_today(entries, engine, now)
        if used >= limit:
            return LimitHit("calls_per_day", limit, used, _next_local_midnight(now), engine)
    return None


# --- summary ---------------------------------------------------------------

WINDOWS = ("5h", "today", "7d", "all")


def _in_window(e: dict, window: str, now: datetime) -> bool:
    t = e["time"]
    if window == "5h":
        return now - WINDOW_5H < t <= now
    if window == "today":
        return _same_local_day(t, now)
    if window == "7d":
        return now - timedelta(days=7) < t <= now
    return True


def _total(entries, field: str):
    values = [e[field] for e in entries if e.get(field) is not None]
    return sum(values) if values else None


def summary(entries, *, now: datetime | None = None, engine: str | None = None) -> dict:
    """``{window: [row, ...]}`` for the windows 5h, today, 7d and all.

    A row is one ``(engine, model_id or model)`` group with calls, ok, failed,
    the sums of the reported consumption fields (None when nothing was
    reported) and ``unreported``, the entries without token counts.
    """
    now = now or _now()
    result = {}
    for window in WINDOWS:
        groups: dict[tuple[str, str], list[dict]] = {}
        for e in entries:
            if engine is not None and e.get("engine") != engine:
                continue
            if not _in_window(e, window, now):
                continue
            key = (e.get("engine"), e.get("model_id") or e.get("model"))
            groups.setdefault(key, []).append(e)
        rows = []
        for (eng, model), items in sorted(groups.items(), key=lambda kv: tuple(map(str, kv[0]))):
            ok = sum(1 for e in items if e.get("ok"))
            rows.append({
                "engine": eng,
                "model": model,
                "calls": len(items),
                "ok": ok,
                "failed": len(items) - ok,
                "input_tokens": _total(items, "input_tokens"),
                "output_tokens": _total(items, "output_tokens"),
                "cost_usd": _total(items, "cost_usd"),
                "credits": _total(items, "credits"),
                "unreported": sum(1 for e in items if e.get("input_tokens") is None),
            })
        result[window] = rows
    return result
