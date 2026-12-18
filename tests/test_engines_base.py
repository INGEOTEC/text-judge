import json
import os

import pytest

from text_judge.engines import ENGINES, ClaudeEngine, get_engine
from text_judge.engines.base import (Engine, EngineError, EngineMissing,
                                     RateLimited, Reply, error_for, run_isolated)

LOG_SCRIPT = ("import json, os, sys\n"
              "open(LOG, 'a').write(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(),"
              " 'ls': os.listdir('.')}) + '\\n')\n")


@pytest.mark.parametrize("msg", [
    "Rate limit exceeded", "HTTP 429", "You've hit your usage limit",
    "Overloaded", "quota exceeded",
])
def test_error_for_rate_limited(msg):
    assert isinstance(error_for(msg), RateLimited)


def test_error_for_other():
    err = error_for("boom")
    assert isinstance(err, EngineError)
    assert not isinstance(err, RateLimited)


def test_run_isolated_uses_fresh_empty_cwd(fake_cli):
    log = fake_cli("pwdcli", LOG_SCRIPT + "print(os.getcwd())\n")
    cp = run_isolated(["pwdcli", "a b"], 10)
    assert cp.returncode == 0
    rec = json.loads(log.read_text().splitlines()[0])
    assert rec["argv"] == ["a b"]
    assert rec["cwd"] != os.getcwd()
    assert rec["ls"] == []
    assert cp.stdout.strip() == os.path.realpath(rec["cwd"]) or cp.stdout.strip() == rec["cwd"]
    assert not os.path.exists(rec["cwd"])  # removed afterwards


def test_run_isolated_does_not_interpret_exit_status(fake_cli):
    fake_cli("failcli", "import sys\nsys.exit(3)\n")
    assert run_isolated(["failcli"], 10).returncode == 3


def test_run_isolated_missing():
    with pytest.raises(EngineMissing):
        run_isolated(["definitely-not-installed-xyz"], 5)


def test_run_isolated_timeout(fake_cli):
    fake_cli("slowcli", "import time\ntime.sleep(5)\n")
    with pytest.raises(EngineError, match="timeout"):
        run_isolated(["slowcli"], 0.5)


def test_engine_missing_is_engine_error():
    assert issubclass(EngineMissing, EngineError)
    assert issubclass(RateLimited, EngineError)


class NoDefault(Engine):
    name = "nodefault"
    default_model = None

    @classmethod
    def installed(cls):
        return True

    @classmethod
    def models(cls):
        return []

    def judge(self, prompt):
        return Reply("x", self.model)


def test_engine_requires_a_model():
    with pytest.raises(ValueError, match="nodefault"):
        NoDefault()
    assert NoDefault(model="m", timeout=7).timeout == 7


def test_reply_defaults():
    r = Reply("t", "m")
    assert r.input_tokens is None and r.output_tokens is None
    assert r.cost_usd is None and r.credits is None


def test_get_engine():
    assert get_engine("claude") is ClaudeEngine
    assert ENGINES["claude"] is ClaudeEngine
    with pytest.raises(ValueError, match="claude"):
        get_engine("nope")
