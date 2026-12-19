"""The runner: one text and one formulation per call, sequential, slow on purpose.

Changing only the order of the items in a prompt changes what a model
understands, so several texts are never sent in one call; and parallel calls
would raise the risk of the host account being throttled. A run waits between
calls, backs off when refused, stops at the user's call limits, and can always
be resumed by running the same command again.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from text_judge import usage
from text_judge.engines import Engine, EngineError, EngineMissing, RateLimited
from text_judge.parse import extract_explanation, extract_label
from text_judge.rubric import UNK, render

EXIT_OK = 0              # complete, or a budget (--max-calls/--max-seconds) was used up
EXIT_ERROR = 2           # bad input, configuration, or engine not installed
EXIT_RATE_LIMITED = 3    # the host kept refusing; resumable
EXIT_ENGINE_FAILING = 4  # too many consecutive failed pairs; resumable
EXIT_LIMIT = 5           # a configured call limit was reached; resumable

BACKOFF = (30, 60, 120, 240)   # seconds, after the 1st..4th consecutive refusal
MAX_ATTEMPTS = 3               # per pair, for engine errors other than rate limits
MAX_FAILED_PAIRS = 5           # consecutive skipped pairs before stopping
PROGRESS_EVERY = 20            # calls


def load_done(path) -> set[tuple]:
    """The ``(id, formulation)`` pairs already finished in a results file.

    Lines that do not parse (for example a run killed mid-write) are skipped.
    """
    done = set()
    try:
        f = open(path, encoding="utf-8")
    except FileNotFoundError:
        return done
    with f:
        for line in f:
            try:
                d = json.loads(line)
                done.add((d["id"], d["formulation"]))
            except (ValueError, KeyError, TypeError):
                continue
    return done


def _append(path, obj: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") if value else "0"
    return str(value)


def _supports_snapshot(engine) -> bool:
    """Whether the engine overrides ``Engine.account_snapshot``."""
    snap = getattr(engine, "account_snapshot", None)
    return callable(snap) and getattr(snap, "__func__", None) is not Engine.account_snapshot.__func__


def _snapshot(engine):
    """An account snapshot, or None; reading a balance never breaks a run."""
    try:
        return engine.account_snapshot()
    except Exception:  # noqa: BLE001 - the endpoint is undocumented
        return None


def cost_path(out) -> Path:
    """Where the account cost of the invocations that wrote ``out`` is saved."""
    return Path(str(out) + ".cost.jsonl")


def predict(records, rubric, engine, out, *, settings, max_calls=None,
            max_seconds=None, keep_responses=None, sleep=None, clock=None,
            log=None, explain=False, stats=None) -> int:
    """Label every (record, formulation) pair not yet in ``out``; return an exit code.

    ``sleep``, ``clock`` and ``log`` default to ``time.sleep``,
    ``time.monotonic`` and ``print``; they are parameters so tests run instantly.

    For engines that can read the account balance (``account_snapshot``), the
    balance before and after the invocation is saved in ``<out>.cost.jsonl``,
    whatever the exit code. Other engines are unaffected.

    With ``explain`` each result line also holds the one-sentence explanation
    read from the reply (never the reply itself). When ``stats`` is a dict it is
    filled with the calls made, the pairs written, the seconds spent inside
    ``engine.judge`` and the token, cost and credit sums.
    """
    log = log or print
    done = load_done(out)
    pending = any((rec["id"], k) not in done
                  for k in range(1, rubric.k + 1) for rec in records)
    if not (pending and _supports_snapshot(engine)):
        return _predict(records, rubric, engine, out, settings=settings,
                        max_calls=max_calls, max_seconds=max_seconds,
                        keep_responses=keep_responses, sleep=sleep, clock=clock,
                        log=log, tally={}, explain=explain, stats=stats)
    tally: dict = {}
    start = _snapshot(engine)
    try:
        return _predict(records, rubric, engine, out, settings=settings,
                        max_calls=max_calls, max_seconds=max_seconds,
                        keep_responses=keep_responses, sleep=sleep, clock=clock,
                        log=log, tally=tally, explain=explain, stats=stats)
    finally:
        end = _snapshot(engine)
        _save_cost(engine, out, start, end, tally, log)


def _save_cost(engine, out, start, end, tally, log) -> None:
    if start is None and end is None:
        log("account: balance not available")
        return
    delta = remaining_drop = None
    if start is not None and end is not None:
        delta = end["credits_used"] - start["credits_used"]
        # credits_used only moves by whole credits; quota_remaining is finer.
        remaining_drop = round(start["remaining"] - end["remaining"], 6)
    sums = tally.get("sums") or {}
    line = {
        "time": _now_utc(),
        "engine": engine.name,
        "model": engine.model,
        "start": start,
        "end": end,
        "calls": tally.get("calls", 0),
        "pairs_written": tally.get("written", 0),
        "credits_reported": sums.get("credits"),
        "delta": delta,
        "remaining_drop": remaining_drop,
    }
    try:
        _append(cost_path(out), line)
    except OSError as exc:
        log(f"account: could not save {cost_path(out)}: {exc}")
    if delta is None:
        log("account: balance not available")
    else:
        log(f"account: {_fmt(delta)} used in this invocation "
            f"({_fmt(start['remaining'])} → {_fmt(end['remaining'])} remaining)")


def _empty_stats() -> dict:
    return {"calls": 0, "written": 0, "call_seconds": 0.0, "elapsed_seconds": 0.0,
            "input_tokens": None, "output_tokens": None, "cost_usd": None,
            "credits": None}


def _predict(records, rubric, engine, out, *, settings, max_calls, max_seconds,
             keep_responses, sleep, clock, log, tally, explain=False,
             stats=None) -> int:
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    log = log or print
    out = Path(out)

    total = len(records) * rubric.k
    done = load_done(out)
    work = [(rec, k) for k in range(1, rubric.k + 1) for rec in records
            if (rec["id"], k) not in done]
    if not work:
        if stats is not None:
            stats.update(_empty_stats())
        log(f"complete: {total}/{total} pairs")
        return EXIT_OK

    if not out.exists() or out.stat().st_size == 0:
        log(f"note: each text is sent to the model provider behind "
            f"{engine.name} ({engine.model}); run `privacy` for what is stored "
            "and where.")

    # A run killed mid-write leaves a last line without a newline; end it, so the
    # next result is not glued to the garbage and lost.
    if out.exists() and out.stat().st_size > 0:
        with open(out, "rb") as f:
            f.seek(-1, 2)
            ends_with_newline = f.read(1) == b"\n"
        if not ends_with_newline:
            with open(out, "a", encoding="utf-8") as f:
                f.write("\n")

    start = clock()
    calls = unk = written = 0
    sums = {"input_tokens": None, "output_tokens": None, "cost_usd": None,
            "credits": None}
    tally["sums"] = sums
    rl = 0               # consecutive refusals
    failed_pairs = 0     # consecutive skipped pairs
    code = EXIT_OK

    def progress():
        elapsed = clock() - start
        rate = f"{calls / (elapsed / 60):.1f}" if elapsed > 0 else "-"
        log(f"{total - len(work) + written}/{total} pairs, {unk} unk so far, "
            f"{calls} calls, {rate} calls/min")

    def over_budget() -> bool:
        return ((max_calls is not None and calls >= max_calls)
                or (max_seconds is not None and clock() - start >= max_seconds))

    call_seconds = 0.0

    def timed_judge(prompt):
        # The time inside the engine only: the pause between calls is not counted,
        # and a failed call is.
        nonlocal call_seconds
        t0 = clock()
        try:
            return engine.judge(prompt)
        finally:
            call_seconds += clock() - t0

    try:
        stop = False
        backed_off = False   # the previous step was a backoff, which is its own wait
        for rec, k in work:
            attempts = 0
            while True:
                # (a) budgets
                if over_budget():
                    stop, code = True, EXIT_OK
                    break
                # (b) limits
                hit = usage.check_limits(settings.engine, settings.limits)
                if hit is not None:
                    log(hit.message())
                    stop, code = True, EXIT_LIMIT
                    break
                # (c) the call, after the pause
                if calls > 0 and not backed_off:
                    sleep(settings.pause)
                backed_off = False
                calls += 1
                tally["calls"] = calls
                attempts += 1
                try:
                    reply = timed_judge(render(rubric, k, rec["text"]))
                except EngineMissing as exc:
                    log(f"error: {exc}")
                    return EXIT_ERROR
                except RateLimited:
                    usage.record(engine.name, engine.model, error="rate_limited")
                    rl += 1
                    if rl > len(BACKOFF):
                        log(f"rate limited {len(BACKOFF) + 1} times in a row; stopping. "
                            "Re-run the same command to resume.")
                        stop, code = True, EXIT_RATE_LIMITED
                        break
                    wait = BACKOFF[rl - 1]
                    if max_seconds is not None and clock() - start + wait >= max_seconds:
                        log(f"rate limited; the {wait} s backoff would pass --max-seconds; "
                            "stopping. Re-run the same command to resume.")
                        stop, code = True, EXIT_RATE_LIMITED
                        break
                    log(f"rate limited; waiting {wait} s")
                    sleep(wait)
                    backed_off = True
                    attempts -= 1   # a refusal is not a failed attempt of the pair
                    continue
                except EngineError as exc:
                    usage.record(engine.name, engine.model, error="engine_error")
                    if attempts < MAX_ATTEMPTS:
                        log(f"engine error (attempt {attempts} of {MAX_ATTEMPTS}): {exc}")
                        continue
                    failed_pairs += 1
                    log(f"engine error; skipping id {rec['id']} formulation {k} "
                        f"(it is retried on the next run): {exc}")
                    if failed_pairs >= MAX_FAILED_PAIRS:
                        log(f"{MAX_FAILED_PAIRS} pairs failed in a row; stopping. "
                            "Re-run the same command to resume.")
                        stop, code = True, EXIT_ENGINE_FAILING
                    break

                # (d) the ledger, (e) the result
                usage.record(engine.name, engine.model, reply=reply)
                label = extract_label(reply.text, rubric)
                line = {
                    "id": rec["id"], "formulation": k, "label": label,
                    "engine": engine.name, "model": engine.model,
                    "model_id": reply.model_id, "rubric": rubric.name,
                    "time": _now_utc(),
                }
                if explain:
                    # Only the sentence is kept, never the reply.
                    line["explanation"] = extract_explanation(reply.text, rubric)
                _append(out, line)
                if keep_responses:
                    _append(keep_responses, {"id": rec["id"], "formulation": k,
                                             "response": reply.text})
                for field in sums:
                    value = getattr(reply, field)
                    if value is not None:
                        sums[field] = (sums[field] or 0) + value
                written += 1
                tally["written"] = written
                unk += label == UNK
                rl = failed_pairs = 0
                break
            if calls and calls % PROGRESS_EVERY == 0 and not stop:
                progress()
            if stop:
                break

        # The end, always
        if calls % PROGRESS_EVERY != 0 or stop:
            progress()
        left = len(work) - written
        if left == 0:
            log(f"complete: {total}/{total} pairs")
        else:
            log(f"incomplete: {left} pairs left; re-run the same command to resume")
        log(f"this run: {calls} calls, {_fmt(sums['input_tokens'])} input tokens, "
            f"{_fmt(sums['output_tokens'])} output tokens, "
            f"{_fmt(sums['cost_usd'])} USD reported")
        return code
    finally:
        if stats is not None:
            stats.update({
                "calls": calls, "written": written,
                "call_seconds": call_seconds,
                "elapsed_seconds": clock() - start,
                **sums,
            })
