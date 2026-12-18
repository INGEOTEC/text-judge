import json
import os
import stat
import sys

import pytest

from text_judge.engines import ENGINES, OpencodeEngine, get_engine
from text_judge.engines.base import EngineError, EngineMissing, RateLimited, Reply
from text_judge.engines.opencode import JUDGE_CONFIG

MODEL = "ollama/qwen3:4b-instruct"
MODELS = f"claude-agent/haiku\n{MODEL}\nopencode/big-pickle\n"

EVENTS = [
    {"type": "step_start", "part": {"type": "step-start"}},
    {"type": "text", "part": {"type": "text", "text": "Veredicto: delito"}},
    {"type": "step_finish", "part": {"type": "step-finish", "reason": "stop", "cost": 0,
                                     "tokens": {"input": 172, "output": 8, "reasoning": 0,
                                                "cache": {"read": 4, "write": 0}}}},
]


def script(events, code=0, stderr="", models=MODELS):
    return ("import json, os, sys\n"
            "argv = sys.argv[1:]\n"
            "if argv[:1] == ['models']:\n"
            f"    sys.stdout.write({models!r})\n"
            "    sys.exit(0)\n"
            "open(LOG, 'a').write(json.dumps({'argv': argv, 'cwd': os.getcwd(),"
            " 'ls': os.listdir('.'),"
            " 'config': os.environ.get('OPENCODE_CONFIG_CONTENT')}) + '\\n')\n"
            f"sys.stderr.write({stderr!r})\n"
            f"for e in {events!r}:\n"
            "    print(json.dumps(e))\n"
            "print('not json')\n"
            f"sys.exit({code})\n")


def test_registered():
    assert get_engine("opencode") is OpencodeEngine
    assert ENGINES["opencode"] is OpencodeEngine
    assert OpencodeEngine.default_model is None


def test_judge_success(fake_cli):
    log = fake_cli("opencode", script(EVENTS))
    engine = OpencodeEngine(MODEL)
    reply = engine.judge("el prompt")
    assert isinstance(reply, Reply)
    assert reply.text == "Veredicto: delito"
    assert reply.model_id == MODEL
    assert reply.input_tokens == 176 and reply.output_tokens == 8
    assert reply.cost_usd == 0 and reply.credits is None
    rec = json.loads(log.read_text().splitlines()[0])
    assert rec["argv"] == engine.build_argv("el prompt")[1:]
    assert rec["argv"] == ["run", "--standalone", "--format", "json", "--agent", "judge",
                           "--model", MODEL, "el prompt"]
    assert json.loads(rec["config"]) == JUDGE_CONFIG
    assert rec["cwd"] != os.getcwd() and rec["ls"] == []


def test_judge_agent_is_deny_all():
    agent = JUDGE_CONFIG["agent"]["judge"]
    assert agent["tools"] == {"*": False} and agent["permission"] == {"*": "deny"}
    assert agent["mode"] == "primary"


def test_env_keeps_the_rest_of_the_environment(fake_cli, monkeypatch):
    fake_cli("opencode", script(EVENTS))
    monkeypatch.setenv("SOME_VAR", "kept")
    env = OpencodeEngine(MODEL).build_env()
    assert env["SOME_VAR"] == "kept"
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"]) == JUDGE_CONFIG


def test_two_text_events_are_concatenated(fake_cli):
    events = [{"type": "text", "part": {"text": "Veredicto: "}},
              {"type": "text", "part": {"text": "no_delito"}}]
    fake_cli("opencode", script(events))
    assert OpencodeEngine(MODEL).judge("p").text == "Veredicto: no_delito"


def test_no_step_finish_gives_none(fake_cli):
    fake_cli("opencode", script(EVENTS[:2]))
    reply = OpencodeEngine(MODEL).judge("p")
    assert reply == Reply(text="Veredicto: delito", model_id=MODEL)
    assert reply.input_tokens is None and reply.output_tokens is None
    assert reply.cost_usd is None


def test_several_step_finish_events_are_summed(fake_cli):
    finish = {"type": "step_finish", "part": {"cost": 0.5, "tokens": {
        "input": 10, "output": 2, "reasoning": 3, "cache": {"read": 1, "write": 2}}}}
    fake_cli("opencode", script([EVENTS[1], finish, finish]))
    reply = OpencodeEngine(MODEL).judge("p")
    assert (reply.input_tokens, reply.output_tokens, reply.cost_usd) == (26, 10, 1.0)


def test_error_event_with_exit_0(fake_cli):
    events = [{"type": "error", "error": {
        "type": "provider.invalid-request",
        "message": "request (4885 tokens) exceeds the context", "status": 400}}]
    fake_cli("opencode", script(events))
    with pytest.raises(EngineError, match="4885 tokens") as exc:
        OpencodeEngine(MODEL).judge("p")
    assert not isinstance(exc.value, RateLimited)


def test_error_event_even_with_a_text_event(fake_cli):
    events = [EVENTS[1], {"type": "error", "error": {"type": "x", "message": "boom"}}]
    fake_cli("opencode", script(events))
    with pytest.raises(EngineError, match="boom"):
        OpencodeEngine(MODEL).judge("p")


def test_error_event_429_is_rate_limited(fake_cli):
    events = [{"type": "error", "error": {"type": "provider.error",
                                          "message": "slow down", "status": 429}}]
    fake_cli("opencode", script(events))
    with pytest.raises(RateLimited):
        OpencodeEngine(MODEL).judge("p")


def test_error_event_rate_limit_text(fake_cli):
    events = [{"type": "error", "error": {"type": "provider.error",
                                          "message": "Rate limit exceeded"}}]
    fake_cli("opencode", script(events))
    with pytest.raises(RateLimited):
        OpencodeEngine(MODEL).judge("p")


def test_no_text_and_exit_0(fake_cli):
    fake_cli("opencode", script([EVENTS[0]]))
    with pytest.raises(EngineError):
        OpencodeEngine(MODEL).judge("p")


def test_nonzero_exit(fake_cli):
    fake_cli("opencode", script(EVENTS, code=1, stderr="Error: rate limit"))
    with pytest.raises(RateLimited):
        OpencodeEngine(MODEL).judge("p")


def test_timeout(fake_cli):
    fake_cli("opencode", "import sys, time\n"
                         "if sys.argv[1:2] == ['models']:\n    print('ollama/x')\n"
                         "else:\n    time.sleep(5)\n")
    with pytest.raises(EngineError, match="timeout"):
        OpencodeEngine("ollama/x", timeout=0.5).judge("p")


def test_unlisted_model_is_refused(fake_cli):
    fake_cli("opencode", script(EVENTS))
    with pytest.raises(EngineError, match="opencode models"):
        OpencodeEngine("nope/x")


def test_variant_is_accepted_and_passed_unchanged(fake_cli):
    log = fake_cli("opencode", script(EVENTS))
    engine = OpencodeEngine(f"{MODEL}#high")
    assert engine.model == f"{MODEL}#high"
    reply = engine.judge("p")
    assert reply.model_id == f"{MODEL}#high"
    argv = json.loads(log.read_text().splitlines()[0])["argv"]
    assert argv[argv.index("--model") + 1] == f"{MODEL}#high"


def test_no_model_given():
    with pytest.raises(ValueError, match="opencode"):
        OpencodeEngine(None)
    with pytest.raises(ValueError):
        OpencodeEngine()


def test_empty_model_list_does_not_block(fake_cli):
    fake_cli("opencode", script(EVENTS, models=""))
    assert OpencodeEngine("any/thing").model == "any/thing"


def test_models(fake_cli):
    fake_cli("opencode", script(EVENTS, models=f"{MODELS}\nsome banner without slash\n"))
    assert OpencodeEngine.models() == ["claude-agent/haiku", MODEL, "opencode/big-pickle"]


def test_models_failure(fake_cli, tmp_path, monkeypatch):
    fake_cli("opencode", "import sys\nsys.exit(1)\n")
    assert OpencodeEngine.models() == []
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    assert OpencodeEngine.models() == []


def test_installed_and_missing(fake_cli, tmp_path, monkeypatch):
    fake_cli("opencode", "")
    assert OpencodeEngine.installed() is True
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    assert OpencodeEngine.installed() is False
    with pytest.raises(EngineMissing):
        OpencodeEngine("any/model").judge("p")


def test_binary_fallback_in_home(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    home = tmp_path / "home"
    (home / ".opencode" / "bin").mkdir(parents=True)
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(home))
    assert OpencodeEngine.binary() is None
    exe = home / ".opencode" / "bin" / "opencode"
    exe.write_text(f"#!{sys.executable}\nprint('ollama/x')\n")
    assert OpencodeEngine.binary() is None          # not executable yet
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    assert OpencodeEngine.binary() == str(exe)
    assert OpencodeEngine.installed() is True
    assert OpencodeEngine.models() == ["ollama/x"]
    assert OpencodeEngine("ollama/x").build_argv("P")[0] == str(exe)
