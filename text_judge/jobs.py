"""Background runs: a detached process that loops ``predict`` until it is complete.

``start`` creates a job directory in the state directory and launches
``python -m text_judge _job-run <dir>`` in its own session. The job process
calls ``predict`` again and again: ``predict`` is resumable, so after a rate
limit or a call limit the job waits and continues by itself. ``status`` and
``stop`` read and signal the job from any project. POSIX only.

A job directory ``<state dir>/jobs/<id>/`` holds ``job.json`` (what was asked),
``state.json`` (where it is) and ``log.txt``. None of them holds a text or a
model reply.
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import config, data, runner, table, usage
from .data import DataError
from .rubric import load_rubric

WAIT = {3: 600, 4: 600, 5: 1800}   # seconds to wait after each resumable exit code
MAX_NO_PROGRESS = 6                # resumable exits in a row without new results
ACTIVE = ("starting", "running", "waiting")

_REFUSED_FLAGS = ("max_calls", "max_seconds", "keep_responses")
_REFUSED_NAMES = {"max_calls": "--max-calls", "max_seconds": "--max-seconds",
                  "keep_responses": "--keep-responses"}


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jobs_dir() -> Path:
    d = usage.state_dir() / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_json(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def write_state(job_dir, **fields) -> dict:
    """Merge ``fields`` into ``state.json`` atomically and stamp ``updated``."""
    job_dir = Path(job_dir)
    path = job_dir / "state.json"
    state = _read_json(path)
    state.update(fields)
    state["updated"] = _utc()
    tmp = job_dir / f".state.json.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return state


def _new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def _parse_predict(predict_argv):
    from . import cli
    try:
        return cli.build_parser().parse_args(["predict", *predict_argv])
    except SystemExit:
        raise DataError("not valid predict arguments: "
                        f"{' '.join(predict_argv) or '(none)'}") from None


def create_job(predict_argv, cwd) -> Path:
    """Validate the ``predict`` arguments and write a new job directory."""
    predict_argv = list(predict_argv)
    if predict_argv and predict_argv[0] == "--":
        predict_argv = predict_argv[1:]
    args = _parse_predict(predict_argv)
    for name in _REFUSED_FLAGS:
        if getattr(args, name) is not None:
            raise DataError(f"{_REFUSED_NAMES[name]} cannot be used in a background "
                            "job: a job runs to the end and raw replies are not kept "
                            "unattended")
    settings = config.resolve_run(config.load(Path(cwd)), args.engine, args.model,
                                  args.pause)
    out = str(Path(cwd, args.out).resolve())
    for other in list_jobs(light=True):
        if other["status"] not in ACTIVE:
            continue
        if other["out"] == out:
            raise DataError(f"job {other['id']} is already running with the same "
                            f"--out ({out})")
        if other["engine"] == settings.engine:
            raise DataError(f"job {other['id']} is already running on engine "
                            f"{settings.engine}; wait for it or stop it first")
    job_id = _new_id()
    job_dir = jobs_dir() / job_id
    job_dir.mkdir(parents=True)
    # Relative paths in argv hold because the job runs in cwd.
    job = {"id": job_id, "argv": predict_argv,
           "cwd": str(Path(cwd).resolve()), "out": out,
           "engine": settings.engine, "model": settings.model, "created": _utc()}
    (job_dir / "job.json").write_text(
        json.dumps(job, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_state(job_dir, status="starting", pid=None, attempts=0, last_exit=None,
                message=None, next_attempt_at=None)
    return job_dir


def spawn(job_dir) -> int:
    """Launch the detached job process and record its pid."""
    job_dir = Path(job_dir)
    job = _read_json(job_dir / "job.json")
    import text_judge
    root = str(Path(text_judge.__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = root + (os.pathsep + env["PYTHONPATH"]
                                if env.get("PYTHONPATH") else "")
    try:
        with open(job_dir / "log.txt", "a", encoding="utf-8") as log:
            proc = subprocess.Popen(
                [sys.executable, "-m", "text_judge", "_job-run", str(job_dir)],
                cwd=job["cwd"], stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, start_new_session=True, env=env)
    except OSError as exc:
        write_state(job_dir, status="failed", message=f"could not start: {exc}")
        raise DataError(f"could not start the job: {exc}") from None
    write_state(job_dir, pid=proc.pid)
    return proc.pid


def _say(message: str) -> None:
    print(f"{_utc()} {message}", flush=True)


def run_job(job_dir, *, predict_main=None, sleep=time.sleep, now=time.time) -> int:
    """The job loop: run ``predict`` until complete, waiting after resumable exits."""
    job_dir = Path(job_dir)
    job = _read_json(job_dir / "job.json")
    if predict_main is None:
        from . import cli
        predict_main = cli.main
    out = job["out"]
    argv = job["argv"]

    def on_term(signum, frame):
        raise SystemExit(143)

    try:
        signal.signal(signal.SIGTERM, on_term)
    except ValueError:      # not the main thread (tests)
        pass
    try:
        state = write_state(job_dir, status="running", pid=os.getpid(),
                            next_attempt_at=None)
        attempts = state.get("attempts") or 0
        _say("running")
        no_progress = 0
        while True:
            before = len(runner.load_done(out))
            code = predict_main(["predict", *argv])
            attempts += 1
            progressed = len(runner.load_done(out)) > before
            if code == 0:
                write_state(job_dir, status="complete", attempts=attempts,
                            last_exit=0, message=None, next_attempt_at=None)
                _say("complete")
                return 0
            if code in WAIT:
                no_progress = 0 if progressed else no_progress + 1
                if no_progress >= MAX_NO_PROGRESS:
                    message = (f"gave up: no progress after {MAX_NO_PROGRESS} "
                               "attempts")
                    write_state(job_dir, status="failed", attempts=attempts,
                                last_exit=code, message=message,
                                next_attempt_at=None)
                    _say(f"failed: {message}")
                    return code
                wait = WAIT[code]
                at = datetime.fromtimestamp(now() + wait, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
                write_state(job_dir, status="waiting", attempts=attempts,
                            last_exit=code, message=f"exit {code}",
                            next_attempt_at=at)
                _say(f"waiting {wait} s after exit {code}")
                sleep(wait)
                write_state(job_dir, status="running", next_attempt_at=None)
                continue
            message = f"predict exited with {code}"
            write_state(job_dir, status="failed", attempts=attempts, last_exit=code,
                        message=message, next_attempt_at=None)
            _say(f"failed: {message}")
            return code
    finally:
        if _read_json(job_dir / "state.json").get("status") in ACTIVE + ("stopping",):
            write_state(job_dir, status="stopped", next_attempt_at=None)
            _say("stopped")


# --- reading and stopping ----------------------------------------------------

def _alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _pairs_total(job) -> int | None:
    try:
        args = _parse_predict(job["argv"])
        rubric = load_rubric(Path(job["cwd"], args.rubric))
        if args.dataset:
            path = data.cache_dir() / "delitos.zip"
            if not path.is_file():      # never download from a status check
                return None
            records = data.read_delitos_test(path)
        else:
            records = table.read_records(
                str(Path(job["cwd"], args.input)), args.text_column, args.id_column,
                args.gold_column, args.sheet)
        if args.limit is not None:
            records = records[:args.limit]
        return len(records) * rubric.k
    except Exception:       # a status check must not fail on a moved file
        return None


def _parse_time(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _seconds_per_pair(out) -> float | None:
    """From the ``time`` of the last 50 result lines: (last - first) / (n - 1)."""
    try:
        with open(out, encoding="utf-8") as f:
            lines = f.readlines()[-50:]
    except OSError:
        return None
    times = []
    for line in lines:
        try:
            t = _parse_time(json.loads(line).get("time"))
        except (ValueError, AttributeError):
            continue
        if t is not None:
            times.append(t)
    if len(times) < 2:
        return None
    return (times[-1] - times[0]) / (len(times) - 1)


def _log_tail(job_dir: Path, n: int = 10) -> list[str]:
    try:
        with open(job_dir / "log.txt", encoding="utf-8", errors="replace") as f:
            return [line.rstrip("\n") for line in f.readlines()[-n:]]
    except OSError:
        return []


def job_status(job_dir, *, light: bool = False) -> dict:
    """Everything known about one job, including whether its process is alive."""
    job_dir = Path(job_dir)
    status = {**_read_json(job_dir / "job.json"), **_read_json(job_dir / "state.json")}
    status.setdefault("id", job_dir.name)
    status.setdefault("status", "unknown")
    status.setdefault("out", None)
    status.setdefault("engine", None)
    alive = _alive(status.get("pid"))
    status["alive"] = alive
    if status["status"] in ACTIVE and not alive and (
            status.get("pid") is not None or status["status"] != "starting"):
        # (a job that is "starting" and has no pid yet is between create and spawn)
        status["status"] = "died"
    elif status["status"] == "stopping" and not alive:
        status["status"] = "stopped"
    if light:
        return status
    out = status["out"]
    status["pairs_done"] = len(runner.load_done(out)) if out else 0
    total = _pairs_total(status) if status.get("argv") else None
    status["pairs_total"] = total
    status["eta_hours"] = None
    if out and total is not None:
        per_pair = _seconds_per_pair(out)
        if per_pair is not None:
            status["eta_hours"] = max(total - status["pairs_done"], 0) * per_pair / 3600
    status["log_tail"] = _log_tail(job_dir)
    return status


def list_jobs(*, light: bool = False) -> list[dict]:
    """Every job's status, newest first (``light``: without progress and log)."""
    dirs = [d for d in jobs_dir().iterdir() if d.is_dir()]
    dirs.sort(key=lambda d: d.name, reverse=True)
    return [job_status(d, light=light) for d in dirs]


def find_job(job_id: str) -> Path:
    d = jobs_dir() / job_id
    if not job_id or "/" in job_id or not (d / "job.json").is_file():
        raise DataError(f"unknown job: {job_id}")
    return d


def stop_job(job_dir) -> dict:
    """SIGTERM the job's whole process group (the host CLI child included)."""
    job_dir = Path(job_dir)
    state = _read_json(job_dir / "state.json")
    pid = state.get("pid")
    if state.get("status") in ACTIVE:
        if _alive(pid):
            try:
                os.killpg(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            write_state(job_dir, status="stopping")
        else:
            write_state(job_dir, status="stopped")
    return job_status(job_dir)
