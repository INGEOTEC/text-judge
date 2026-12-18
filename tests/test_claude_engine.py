import json
import os

import pytest

from text_judge.engines import ClaudeEngine
from text_judge.engines.base import EngineError, EngineMissing, RateLimited, Reply

SUCCESS = {
    "type": "result", "subtype": "success", "is_error": False,
    "result": "Veredicto: delito",
    "total_cost_usd": 0.0001087,
    "usage": {"input_tokens": 422, "cache_creation_input_tokens": 0,
              "cache_read_input_tokens": 0, "output_tokens": 133},
    "modelUsage": {"claude-haiku-5-5": {"inputTokens": 422, "outputTokens": 133,
                                         "costUSD": 0.0001087}},
    "api_error_status": None,
}


def script(payload: str, code: int = 0, stderr: str = "") -> str:
    return ("import json, os, sys\n"
            "open(LOG, 'a').write(json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd()}) + '\\n')\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.stdout.write({payload!r})\n"
            f"sys.exit({code})\n")


def test_build_argv():
    assert ClaudeEngine().build_argv("P") == [
        "claude", "-p", "P", "--model", "haiku", "--output-format", "json",
        "--tools", "", "--no-session-persistence", "--strict-mcp-config",
        "--setting-sources", "", "--system-prompt", ""]
    assert ClaudeEngine(model="sonnet").build_argv("P")[4] == "sonnet"


def test_judge_success(fake_cli):
    log = fake_cli("claude", script(json.dumps(SUCCESS)))
    reply = ClaudeEngine().judge("el prompt")
    assert reply.text == "Veredicto: delito"
    assert reply.model_id == "claude-haiku-5-5"
    assert reply.input_tokens == 422
    assert reply.output_tokens == 133
    assert reply.cost_usd == pytest.approx(0.0001087)
    assert reply.credits is None
    rec = json.loads(log.read_text().splitlines()[0])
    assert rec["argv"] == ClaudeEngine().build_argv("el prompt")[1:]
    assert rec["cwd"] != os.getcwd()


def test_judge_sums_cache_tokens(fake_cli):
    data = dict(SUCCESS, usage={"input_tokens": 10, "cache_creation_input_tokens": 5,
                                "cache_read_input_tokens": 7, "output_tokens": 2})
    fake_cli("claude", script(json.dumps(data)))
    assert ClaudeEngine().judge("p").input_tokens == 22


def test_judge_missing_fields_are_none(fake_cli):
    data = {k: v for k, v in SUCCESS.items()
            if k not in ("usage", "modelUsage", "total_cost_usd")}
    fake_cli("claude", script(json.dumps(data)))
    reply = ClaudeEngine().judge("p")
    assert reply == Reply(text="Veredicto: delito", model_id="haiku")
    assert reply.input_tokens is None and reply.output_tokens is None
    assert reply.cost_usd is None


def test_judge_usage_limit_is_rate_limited(fake_cli):
    data = dict(SUCCESS, is_error=True, result="You've hit your usage limit")
    fake_cli("claude", script(json.dumps(data)))
    with pytest.raises(RateLimited):
        ClaudeEngine().judge("p")


def test_judge_nonzero_exit_rate_limit_in_stderr(fake_cli):
    fake_cli("claude", script("", code=1, stderr="Error: rate limit reached"))
    with pytest.raises(RateLimited):
        ClaudeEngine().judge("p")


def test_judge_nonzero_exit_is_engine_error(fake_cli):
    fake_cli("claude", script("", code=1, stderr="boom"))
    with pytest.raises(EngineError) as exc:
        ClaudeEngine().judge("p")
    assert not isinstance(exc.value, RateLimited)


def test_judge_nonzero_exit_with_json(fake_cli):
    fake_cli("claude", script(json.dumps(SUCCESS), code=1, stderr="boom"))
    with pytest.raises(EngineError):
        ClaudeEngine().judge("p")


def test_judge_bad_json(fake_cli):
    fake_cli("claude", script("not json"))
    with pytest.raises(EngineError):
        ClaudeEngine().judge("p")


def test_judge_subtype_not_success(fake_cli):
    data = dict(SUCCESS, subtype="error_max_turns")
    fake_cli("claude", script(json.dumps(data)))
    with pytest.raises(EngineError):
        ClaudeEngine().judge("p")


def test_judge_timeout(fake_cli):
    fake_cli("claude", "import time\ntime.sleep(5)\n")
    with pytest.raises(EngineError, match="timeout"):
        ClaudeEngine(timeout=0.5).judge("p")


def test_judge_missing_binary(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(EngineMissing):
        ClaudeEngine().judge("p")


def test_installed(fake_cli, tmp_path, monkeypatch):
    fake_cli("claude", "")
    assert ClaudeEngine.installed() is True
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert ClaudeEngine.installed() is False


def test_models():
    assert ClaudeEngine.models() == ["haiku", "sonnet", "opus"]
