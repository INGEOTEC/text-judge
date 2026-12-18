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
