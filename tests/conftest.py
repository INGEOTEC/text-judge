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
