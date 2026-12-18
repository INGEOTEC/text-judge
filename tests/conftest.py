import pytest


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Keep every test away from the user's real cache, config and ledger."""
    for var, sub in (("TEXT_JUDGE_CACHE", "cache"),
                     ("TEXT_JUDGE_CONFIG_DIR", "config"),
                     ("TEXT_JUDGE_STATE_DIR", "state")):
        d = tmp_path / sub
        d.mkdir()
        monkeypatch.setenv(var, str(d))


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    """Build fake host CLIs: ``make(name, script)`` returns the path of a log file.

    The script body is Python (with ``LOG`` predefined as the log file path);
    it is written as an executable into a directory that is put first on
    ``PATH``.
    """
    import os
    import stat
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))

    def make(name, script):
        log = tmp_path / f"{name}.log"
        path = bindir / name
        # The script can append to the log through the predefined LOG variable.
        path.write_text(f"#!{sys.executable}\nLOG = {str(log)!r}\n{script}",
                        encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return log

    return make


# --- shared by the runner and CLI tests --------------------------------------

from text_judge.engines.base import Engine, Reply  # noqa: E402


class FakeEngine(Engine):
    """An engine that follows a script: str = reply text, exception = raise it.

    When the script runs out it answers ``"Veredicto: delito"``.
    """
    name = "fake"
    default_model = "m"

    def __init__(self, model="m", timeout=120, script=None):
        super().__init__(model, timeout)
        self.script = list(script or [])
        self.prompts = []

    @classmethod
    def installed(cls):
        return True

    @classmethod
    def models(cls):
        return ["m"]

    def judge(self, prompt):
        self.prompts.append(prompt)
        item = self.script.pop(0) if self.script else "Veredicto: delito"
        if isinstance(item, BaseException):
            raise item
        return Reply(text=item, model_id="fake-1", input_tokens=10,
                     output_tokens=2, cost_usd=None)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self):
        return self.now


@pytest.fixture
def fake_clock():
    return FakeClock()


@pytest.fixture
def corpus():
    """Four records with unique marker texts."""
    return [
        {"id": 0, "text": "MARKER-ZERO robo", "gold": "delito"},
        {"id": 1, "text": "MARKER-ONE paseo", "gold": "no_delito"},
        {"id": 2, "text": "MARKER-TWO asalto", "gold": "delito"},
        {"id": 3, "text": "MARKER-THREE opinion", "gold": "no_delito"},
    ]
