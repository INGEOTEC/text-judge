import json
import os
import signal
from datetime import datetime, timezone
from pathlib import Path

import pytest

from text_judge import jobs
from text_judge.data import DataError

RUBRIC_FILE = Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json"


@pytest.fixture
def work(tmp_path, monkeypatch):
    d = tmp_path / "work"
    d.mkdir()
    monkeypatch.chdir(d)
    (d / "in.jsonl").write_text(
        "".join(json.dumps({"id": i, "text": f"texto {i}"}) + "\n" for i in range(4)),
        encoding="utf-8")
    return d


def predict_argv(out="res.jsonl", *extra):
    return ["--input", "in.jsonl", "--rubric", str(RUBRIC_FILE), "--out", out, *extra]


def make_job(work, out="res.jsonl", **kw):
    return jobs.create_job(predict_argv(out, *kw.get("extra", [])), work)


def read(job_dir, name):
    return json.loads((Path(job_dir) / name).read_text())


# --- create_job --------------------------------------------------------------

def test_create_job_writes_job_and_state(work):
    job_dir = make_job(work)
    job = read(job_dir, "job.json")
    assert job["id"] == job_dir.name
    assert job["argv"] == predict_argv()
    assert job["cwd"] == str(work.resolve())
    assert job["out"] == str((work / "res.jsonl").resolve())
    assert job["engine"] and job["model"]
    state = read(job_dir, "state.json")
    assert state["status"] == "starting"
    assert state["updated"]
    assert job_dir.parent == jobs.jobs_dir()
    # <timestamp>-<4 hex>
    stamp, suffix = job_dir.name.rsplit("-", 1)
    assert len(suffix) == 4 and int(suffix, 16) >= 0
    assert len(stamp) == len("20261218-100000")


def test_create_job_tolerates_a_leading_double_dash(work):
    job_dir = jobs.create_job(["--", *predict_argv()], work)
    assert read(job_dir, "job.json")["argv"] == predict_argv()


def test_create_job_rejects_invalid_arguments(work):
    with pytest.raises(DataError, match="not valid predict arguments"):
        jobs.create_job(["--nope"], work)
    with pytest.raises(DataError, match="not valid predict arguments"):
        jobs.create_job([], work)


@pytest.mark.parametrize("flag,value", [("--max-calls", "5"), ("--max-seconds", "60"),
                                        ("--keep-responses", "raw.jsonl")])
def test_create_job_refuses_budgets_and_raw_replies(work, flag, value):
    with pytest.raises(DataError, match=flag):
        jobs.create_job(predict_argv("res.jsonl", flag, value), work)
    assert list(jobs.jobs_dir().iterdir()) == []


def test_create_job_reports_configuration_errors_now(work):
    from text_judge.config import ConfigError
    with pytest.raises(ConfigError):
        jobs.create_job(predict_argv("res.jsonl", "--engine", "nope"), work)
    assert list(jobs.jobs_dir().iterdir()) == []


def test_create_job_refuses_same_out_and_same_engine(work):
    first = make_job(work)
    with pytest.raises(DataError, match=first.name):
        jobs.create_job(predict_argv("res.jsonl", "--engine", "copilot",
                                     "--model", "m"), work)
    with pytest.raises(DataError, match=first.name):
        make_job(work, out="other.jsonl")        # same (default) engine
    # a finished job does not block
    jobs.write_state(first, status="complete")
    assert make_job(work, out="other.jsonl").name != first.name


def test_a_job_that_died_does_not_block(work):
    first = make_job(work)
    jobs.write_state(first, status="running", pid=2 ** 22 + 12345)   # no such process
    assert make_job(work).name != first.name


# --- spawn -------------------------------------------------------------------

def test_spawn_launches_a_detached_job_process(work, monkeypatch):
    import subprocess
    import sys
    calls = []

    class FakePopen:
        def __init__(self, cmd, **kw):
            calls.append((cmd, kw))
            self.pid = 4242

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    job_dir = make_job(work)
    assert jobs.spawn(job_dir) == 4242
    (cmd, kw), = calls
    assert cmd == [sys.executable, "-m", "text_judge", "_job-run", str(job_dir)]
    assert kw["start_new_session"] is True
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["stderr"] == subprocess.STDOUT
    assert kw["cwd"] == str(work.resolve())
    assert kw["stdout"].name == str(job_dir / "log.txt")
    pkg_parent = str(Path(jobs.__file__).resolve().parents[1])
    assert kw["env"]["PYTHONPATH"] == pkg_parent + os.pathsep + "/somewhere"
    assert read(job_dir, "state.json")["pid"] == 4242


# --- run_job -----------------------------------------------------------------

def result_line(i, formulation=0, seconds=0):
    t = datetime.fromtimestamp(1_800_000_000 + seconds, timezone.utc)
    return json.dumps({"id": i, "formulation": formulation, "label": "delito",
                       "time": t.strftime("%Y-%m-%dT%H:%M:%SZ")}) + "\n"


class Script:
    """A scripted ``predict_main``: each item is (exit code, new result ids)."""

    def __init__(self, out, items):
        self.out, self.items, self.calls = out, list(items), []

    def __call__(self, argv):
        self.calls.append(argv)
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        code, new = item
        with open(self.out, "a") as f:
            for i in new:
                f.write(result_line(i))
        return code


class Sleeps(list):
    def __call__(self, seconds):
        self.append(seconds)


@pytest.fixture
def no_signals(monkeypatch):
    monkeypatch.setattr(jobs.signal, "signal", lambda *a: None)


def run(job_dir, items, **kw):
    job = read(job_dir, "job.json")
    script = Script(job["out"], items)
    sleeps = Sleeps()
    code = jobs.run_job(job_dir, predict_main=script, sleep=sleeps,
                        now=lambda: 1_800_000_000, **kw)
    return code, script, sleeps


def test_run_job_complete(work, no_signals):
    job_dir = make_job(work)
    code, script, sleeps = run(job_dir, [(0, [0, 1])])
    assert code == 0
    assert script.calls == [["predict", *predict_argv()]]
    state = read(job_dir, "state.json")
    assert state["status"] == "complete"
    assert state["attempts"] == 1 and state["last_exit"] == 0
    assert sleeps == []


def test_run_job_error_fails(work, no_signals):
    job_dir = make_job(work)
    code, _, sleeps = run(job_dir, [(2, [])])
    assert code == 2
    state = read(job_dir, "state.json")
    assert state["status"] == "failed"
    assert state["message"] == "predict exited with 2"
    assert sleeps == []


def test_run_job_waits_after_resumable_exits(work, no_signals, capsys):
    job_dir = make_job(work)
    code, script, sleeps = run(job_dir, [(3, [0]), (4, [1]), (5, [2]), (0, [3])])
    assert code == 0
    assert sleeps == [600, 600, 1800]
    assert len(script.calls) == 4
    assert read(job_dir, "state.json")["status"] == "complete"
    out = capsys.readouterr().out
    assert "waiting 600 s after exit 3" in out
    assert "waiting 1800 s after exit 5" in out
    assert "complete" in out


def test_run_job_records_waiting_state(work, no_signals):
    job_dir = make_job(work)
    seen = []

    def sleep(seconds):
        seen.append(read(job_dir, "state.json"))

    job = read(job_dir, "job.json")
    script = Script(job["out"], [(3, [0]), (0, [1])])
    jobs.run_job(job_dir, predict_main=script, sleep=sleep, now=lambda: 1_800_000_000)
    (state,) = seen
    assert state["status"] == "waiting"
    assert state["last_exit"] == 3
    assert state["next_attempt_at"] == "2027-01-15T08:10:00Z"


def test_run_job_gives_up_without_progress(work, no_signals):
    job_dir = make_job(work)
    code, script, sleeps = run(job_dir, [(3, [])] * 6)
    assert code == 3
    assert len(script.calls) == 6
    assert len(sleeps) == 5
    state = read(job_dir, "state.json")
    assert state["status"] == "failed"
    assert "gave up: no progress after 6 attempts" in state["message"]


def test_run_job_progress_resets_the_count(work, no_signals):
    job_dir = make_job(work)
    items = [(3, [])] * 5 + [(3, [0])] + [(3, [])] * 5 + [(0, [1])]
    code, script, _ = run(job_dir, items)
    assert code == 0
    assert len(script.calls) == 12


def test_run_job_sigterm_leaves_stopped(work, no_signals):
    job_dir = make_job(work)
    with pytest.raises(SystemExit) as exc:
        run(job_dir, [(3, [0]), SystemExit(143)])
    assert exc.value.code == 143
    assert read(job_dir, "state.json")["status"] == "stopped"


def test_run_job_sigterm_while_stopping(work, no_signals):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="stopping")
    job = read(job_dir, "job.json")
    # run_job marks itself running first, so simulate the signal arriving later
    script = Script(job["out"], [SystemExit(143)])
    with pytest.raises(SystemExit):
        jobs.run_job(job_dir, predict_main=script, sleep=Sleeps())
    assert read(job_dir, "state.json")["status"] == "stopped"


def test_run_job_installs_a_sigterm_handler(work, monkeypatch):
    handlers = {}
    monkeypatch.setattr(jobs.signal, "signal",
                        lambda sig, handler: handlers.setdefault(sig, handler))
    job_dir = make_job(work)
    run(job_dir, [(0, [])])
    with pytest.raises(SystemExit) as exc:
        handlers[signal.SIGTERM](signal.SIGTERM, None)
    assert exc.value.code == 143


# --- job_status --------------------------------------------------------------

def test_job_status_alive(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="running", pid=111)
    killed = []
    monkeypatch.setattr(jobs.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    st = jobs.job_status(job_dir)
    assert st["alive"] is True and st["status"] == "running"
    assert killed == [(111, 0)]


def test_job_status_permission_error_means_alive(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="running", pid=111)

    def kill(pid, sig):
        raise PermissionError

    monkeypatch.setattr(jobs.os, "kill", kill)
    assert jobs.job_status(job_dir)["alive"] is True


def test_job_status_died(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="waiting", pid=111)

    def kill(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(jobs.os, "kill", kill)
    st = jobs.job_status(job_dir)
    assert st["alive"] is False and st["status"] == "died"
    # a finished job is not "died" just because its process is gone
    jobs.write_state(job_dir, status="complete")
    assert jobs.job_status(job_dir)["status"] == "complete"


def test_job_status_total_done_and_eta(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="complete", pid=None)
    out = Path(read(job_dir, "job.json")["out"])
    # 11 lines, one every 10 seconds
    out.write_text("".join(result_line(i, seconds=10 * i) for i in range(11)))
    st = jobs.job_status(job_dir)
    assert st["pairs_total"] == 4 * 3            # 4 texts x 3 formulations
    assert st["pairs_done"] == 11
    assert st["eta_hours"] == pytest.approx(1 * 10 / 3600)
    (job_dir / "log.txt").write_text("".join(f"line {i}\n" for i in range(15)))
    assert jobs.job_status(job_dir)["log_tail"] == [f"line {i}" for i in range(5, 15)]


def test_job_status_eta_unknown_with_one_line(work):
    job_dir = make_job(work)
    out = Path(read(job_dir, "job.json")["out"])
    out.write_text(result_line(0))
    st = jobs.job_status(job_dir)
    assert st["eta_hours"] is None
    assert st["pairs_done"] == 1


def test_job_status_total_is_none_when_the_input_is_gone(work):
    job_dir = make_job(work)
    (work / "in.jsonl").unlink()
    assert jobs.job_status(job_dir)["pairs_total"] is None


def test_job_status_does_not_download_the_dataset(work, monkeypatch):
    import text_judge.data as data

    def boom(*a, **k):
        raise AssertionError("must not download")

    monkeypatch.setattr(data, "fetch_delitos", boom)
    monkeypatch.setattr(data, "download", boom)
    job_dir = jobs.create_job(["--dataset", "delitos", "--rubric", str(RUBRIC_FILE),
                               "--out", "res.jsonl"], work)
    assert jobs.job_status(job_dir)["pairs_total"] is None


# --- list_jobs ---------------------------------------------------------------

def test_list_jobs_newest_first(work):
    a = make_job(work, out="a.jsonl")
    jobs.write_state(a, status="complete")
    # make the next id sort later
    b = jobs.jobs_dir() / "99990101-000000-abcd"
    b.mkdir()
    (b / "job.json").write_text(json.dumps(
        {"id": b.name, "argv": [], "cwd": str(work), "out": str(work / "b.jsonl"),
         "engine": "claude", "model": "m"}))
    (b / "state.json").write_text(json.dumps({"status": "complete"}))
    assert [j["id"] for j in jobs.list_jobs()] == [b.name, a.name]


def test_list_jobs_empty():
    assert jobs.list_jobs() == []


def test_find_job_unknown_id(work):
    make_job(work)
    with pytest.raises(DataError, match="unknown job"):
        jobs.find_job("nope")
    with pytest.raises(DataError, match="unknown job"):
        jobs.find_job("../x")


# --- stop_job ----------------------------------------------------------------

def test_stop_job_signals_the_process_group(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="running", pid=555)
    killed = []
    monkeypatch.setattr(jobs.os, "kill", lambda pid, sig: None)      # alive
    monkeypatch.setattr(jobs.os, "killpg", lambda pgid, sig: killed.append((pgid, sig)))
    jobs.stop_job(job_dir)
    assert killed == [(555, signal.SIGTERM)]
    assert read(job_dir, "state.json")["status"] == "stopping"


def test_stop_job_that_died_marks_it_stopped(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="running", pid=555)

    def kill(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(jobs.os, "kill", kill)
    monkeypatch.setattr(jobs.os, "killpg",
                        lambda *a: pytest.fail("nothing to signal"))
    assert jobs.stop_job(job_dir)["status"] == "stopped"


def test_stop_job_leaves_a_finished_job_alone(work, monkeypatch):
    job_dir = make_job(work)
    jobs.write_state(job_dir, status="complete", pid=555)
    monkeypatch.setattr(jobs.os, "killpg", lambda *a: pytest.fail("not active"))
    assert jobs.stop_job(job_dir)["status"] == "complete"


def test_spawn_failure_is_recorded_once(work, monkeypatch):
    from unittest.mock import Mock
    launch = Mock(side_effect=OSError("offline"))
    monkeypatch.setattr("subprocess.Popen", launch)
    job = make_job(work, extra=["--engine", "codex", "--model", "manual"])
    with pytest.raises(DataError, match="offline"):
        jobs.spawn(job)
    launch.assert_called_once()
    assert read(job, "state.json")["status"] == "failed"


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX process groups")
@pytest.mark.parametrize("stop", [False, True])
def test_codex_detached_job(work, fake_codex, monkeypatch, stop):
    import subprocess
    import sys
    import time

    gate = work / "release"
    monkeypatch.setenv("TEST_CODEX_GATE", str(gate))
    monkeypatch.setenv("PATH", str(fake_codex.parent / "bin"))  # no setsid
    monkeypatch.setenv("PYTHONPATH", str(RUBRIC_FILE.parents[2]))
    (work / "in.jsonl").write_text('{"id":0,"text":"PRIVATE-TEXT"}\n')
    args = predict_argv("out.jsonl", "--engine", "codex", "--model", "manual",
                        "--pause", "0")
    launcher = """import signal, sys
from text_judge.cli import main
if main(["start", *sys.argv[1:]]) == 0:
    signal.pause()
"""
    # Start before the fake can begin its 15-second wait. Natural expiry
    # must never count as successful cancellation.
    stop_deadline = time.monotonic() + 10
    child_pid = None
    caller = subprocess.Popen([sys.executable, "-c", launcher, *args],
                              start_new_session=True)

    def wait_for(condition, check, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if check() and time.monotonic() < deadline:
                return
            time.sleep(.03)
        states = [{key: state.get(key) for key in ("pid", "alive", "status", "pairs_done")}
                  for state in jobs.list_jobs()]
        pytest.fail(f"timed out waiting for {condition}: launcher={caller.pid}, "
                    f"child={child_pid} alive={jobs._alive(child_pid)}, jobs={states}")

    try:
        wait_for("second call", lambda: fake_codex.exists()
                 and fake_codex.read_text().count("\n") == 2)
        job, = jobs.jobs_dir().iterdir()
        status = jobs.job_status(job)
        pid = status["pid"]
        assert os.getsid(pid) == pid != caller.pid
        child_pid = json.loads(fake_codex.read_text().splitlines()[1])["pid"]
        assert os.getpgid(caller.pid) == caller.pid
        caller.terminate()
        assert caller.wait(timeout=3) == -signal.SIGTERM
        assert jobs.job_status(job)["pairs_done"] == 1
        assert jobs._alive(pid) and jobs._alive(child_pid)
        assert os.getpgid(child_pid) == pid
        if stop:
            jobs.stop_job(job)
            wait_for("child exit", lambda: not jobs._alive(child_pid), stop_deadline)
            wait_for("worker exit", lambda: not jobs._alive(pid), stop_deadline)
            wait_for("stopped state", lambda: jobs.job_status(job)["status"] == "stopped",
                     stop_deadline)
            assert jobs.job_status(job)["pairs_done"] == 1
            assert len((work / "out.jsonl").read_text().splitlines()) == 1
            gate.touch()
            resumed = jobs.create_job(args, work)
            resumed_pid = jobs.spawn(resumed)
            wait_for("resume", lambda: jobs.job_status(resumed)["status"] == "complete")
            wait_for("resume exit", lambda: os.waitpid(resumed_pid, os.WNOHANG)[0] == resumed_pid)
            # One completed, one cancelled, two remaining after resume.
            assert len(fake_codex.read_text().splitlines()) == 4
            assert "PRIVATE" not in (resumed / "log.txt").read_text()
        else:
            gate.touch()
            wait_for("completion", lambda: jobs.job_status(job)["status"] == "complete")
            status = jobs.job_status(job)
            assert status["attempts"] == 1
            assert status["pairs_done"] == status["pairs_total"] == 3
            assert len(fake_codex.read_text().splitlines()) == 3
        rows = list(map(json.loads, (work / "out.jsonl").read_text().splitlines()))
        assert len(rows) == len({(r["id"], r["formulation"]) for r in rows}) == 3
        assert all(r["model_id"] == "manual" and r["label"] == "delito" for r in rows)
        for path in [work / "out.jsonl", *jobs.jobs_dir().glob("*/*")]:
            if path.is_file():
                assert "PRIVATE" not in path.read_text()
    finally:
        if caller.poll() is None:
            caller.kill()
            caller.wait(timeout=3)
        for state in jobs.list_jobs(light=True):
            pid = state.get("pid")
            # A stopped leader can still have a live child in its group.
            if pid and pid > 1 and pid not in (os.getpgrp(), caller.pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
