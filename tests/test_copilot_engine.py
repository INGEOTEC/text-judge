import json
import os

import pytest

from text_judge.engines import ENGINES, CopilotEngine, get_engine
from text_judge.engines.base import EngineError, EngineMissing, RateLimited, Reply
from text_judge.engines.copilot import TOOL_FLAGS

USAGE = {
    "totalPremiumRequestCost": 1, "totalNanoAiu": 127108500,
    "modelMetrics": {"claude-haiku-5.5": {
        "requests": {"count": 1, "cost": 1},
        "usage": {"inputTokens": 25351, "outputTokens": 323, "cacheReadTokens": 17906,
                  "cacheWriteTokens": 7441, "reasoningTokens": 228}}},
}

EVENTS = [
    {"type": "session.start", "data": {}},
    {"type": "assistant.message_delta", "data": {"deltaContent": "Vere"}},
    {"type": "assistant.message_delta", "data": {"deltaContent": "dicto"}},
    {"type": "assistant.message", "data": {"content": "Veredicto: delito",
                                           "model": "claude-haiku-5.5"}},
    {"type": "session.usage_checkpoint", "data": {}},
]


def script(events, usage=USAGE, code=0, stderr=""):
    return ("import json, os, sys\n"
            "argv = sys.argv[1:]\n"
            "open(LOG, 'a').write(json.dumps({'argv': argv, 'cwd': os.getcwd(),"
            " 'ls': os.listdir('.')}) + '\\n')\n"
            f"usage = {usage!r}\n"
            "if usage is not None and '--usage-output-file' in argv:\n"
            "    open(argv[argv.index('--usage-output-file') + 1], 'w').write(json.dumps(usage))\n"
            f"sys.stderr.write({stderr!r})\n"
            f"for e in {events!r}:\n"
            "    print(json.dumps(e))\n"
            "print('not json at all')\n"
            f"sys.exit({code})\n")


def test_registered():
    assert get_engine("copilot") is CopilotEngine
    assert ENGINES["copilot"] is CopilotEngine
    assert CopilotEngine.default_model == "claude-haiku-5.5"
    assert CopilotEngine().model == "claude-haiku-5.5"
    assert CopilotEngine(model="gpt-6-luna").model == "gpt-6-luna"


def test_build_argv_pins_the_flags():
    argv = CopilotEngine().build_argv("P", "/tmp/u.json")
    assert argv == ["copilot", "-p", "P", "--model", "claude-haiku-5.5",
                    "--output-format", "json", "--no-custom-instructions",
                    "--disable-builtin-mcps", "--no-ask-user",
                    "--usage-output-file", "/tmp/u.json", "--available-tools", ""]
    # an empty tool list is what removes the tools (tool_count 0 when measured)
    assert TOOL_FLAGS == ["--available-tools", ""]


def test_judge_success(fake_cli):
    log = fake_cli("copilot", script(EVENTS))
    reply = CopilotEngine().judge("el prompt")
    assert isinstance(reply, Reply)
    assert reply.text == "Veredicto: delito"
    assert reply.model_id == "claude-haiku-5.5"
    assert reply.input_tokens == 25351 and reply.output_tokens == 323
    assert reply.credits == pytest.approx(0.1271085)
    assert reply.cost_usd is None
    rec = json.loads(log.read_text().splitlines()[0])
    usage_file = rec["argv"][rec["argv"].index("--usage-output-file") + 1]
    assert rec["argv"] == CopilotEngine().build_argv("el prompt", usage_file)[1:]
    assert rec["cwd"] != os.getcwd() and rec["ls"] == []
    assert not os.path.exists(usage_file)           # its directory is removed
    assert os.path.dirname(usage_file) != rec["cwd"]


def test_judge_takes_the_last_assistant_message(fake_cli):
    events = EVENTS[:3] + [
        {"type": "assistant.message", "data": {"content": "first", "model": "m1"}},
        {"type": "assistant.message", "data": {"content": "last"}},
    ]
    fake_cli("copilot", script(events))
    reply = CopilotEngine().judge("p")
    assert reply.text == "last" and reply.model_id == "claude-haiku-5.5"   # model falls back


def test_judge_no_usage_file(fake_cli):
    fake_cli("copilot", script(EVENTS, usage=None))
    reply = CopilotEngine().judge("p")
    assert reply == Reply(text="Veredicto: delito", model_id="claude-haiku-5.5")
    assert reply.input_tokens is None and reply.credits is None


def test_judge_partial_usage(fake_cli):
    fake_cli("copilot", script(EVENTS, usage={"totalNanoAiu": 1_000_000_000}))
    reply = CopilotEngine().judge("p")
    assert reply.credits == 1.0
    assert reply.input_tokens is None and reply.output_tokens is None


def test_judge_sums_models(fake_cli):
    usage = {"modelMetrics": {"a": {"usage": {"inputTokens": 1, "outputTokens": 2}},
                              "b": {"usage": {"inputTokens": 10, "outputTokens": 20}}}}
    fake_cli("copilot", script(EVENTS, usage=usage))
    reply = CopilotEngine().judge("p")
    assert (reply.input_tokens, reply.output_tokens, reply.credits) == (11, 22, None)


def test_no_assistant_message_and_exit_1(fake_cli):
    fake_cli("copilot", script([{"type": "session.start", "data": {}}], code=1, stderr="boom"))
    with pytest.raises(EngineError) as exc:
        CopilotEngine().judge("p")
    assert not isinstance(exc.value, RateLimited) and "boom" in str(exc.value)


def test_no_assistant_message_with_exit_0(fake_cli):
    fake_cli("copilot", script([{"type": "session.start", "data": {}}]))
    with pytest.raises(EngineError):
        CopilotEngine().judge("p")


def test_nonzero_exit_even_with_a_message(fake_cli):
    fake_cli("copilot", script(EVENTS, code=1))
    with pytest.raises(EngineError):
        CopilotEngine().judge("p")


def test_rate_limit_event(fake_cli):
    events = [{"type": "session.error", "data": {"message": "rate limit exceeded"}}]
    fake_cli("copilot", script(events, code=1))
    with pytest.raises(RateLimited, match="rate limit exceeded"):
        CopilotEngine().judge("p")


def test_rate_limit_in_stderr(fake_cli):
    fake_cli("copilot", script([], code=1, stderr="Error: quota exceeded"))
    with pytest.raises(RateLimited):
        CopilotEngine().judge("p")


def test_missing_binary(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(EngineMissing):
        CopilotEngine().judge("p")


def test_timeout(fake_cli):
    fake_cli("copilot", "import time\ntime.sleep(5)\n")
    with pytest.raises(EngineError, match="timeout"):
        CopilotEngine(timeout=0.5).judge("p")


HELP_CONFIG = '''Configuration Settings:

  `banner`: show the banner
  `model`: AI model to use for Copilot CLI. Refer to `copilot help providers`.
    - "claude-sonnet-5.5"
    - "claude-haiku-5.5"
    - "gpt-6-luna"
  `theme`: color theme
    - "auto"
    - "dark"
'''


def test_models(fake_cli):
    fake_cli("copilot", f"print({HELP_CONFIG!r})\n")
    assert CopilotEngine.models() == ["claude-sonnet-5.5", "claude-haiku-5.5", "gpt-6-luna"]


def test_models_failure(fake_cli, tmp_path, monkeypatch):
    fake_cli("copilot", "import sys\nsys.exit(1)\n")
    assert CopilotEngine.models() == []
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert CopilotEngine.models() == []


def test_models_no_block(fake_cli):
    fake_cli("copilot", "print('nothing useful')\n")
    assert CopilotEngine.models() == []


def test_installed(fake_cli, tmp_path, monkeypatch):
    fake_cli("copilot", "")
    assert CopilotEngine.installed() is True
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert CopilotEngine.installed() is False


GH_USER = {
    "copilot_plan": "individual", "quota_reset_date_utc": "2027-01-01T00:00:00.000Z",
    "quota_snapshots": {"premium_interactions": {
        "entitlement": 1500, "credits_used": 116, "quota_remaining": 1383.5,
        "remaining": 1383, "percent_remaining": 92.2, "unlimited": False,
        "overage_permitted": False, "timestamp_utc": "2026-12-18T20:17:45.351Z"}},
}


def gh_script(payload, code=0):
    return ("import json, sys\n"
            "open(LOG, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"sys.stdout.write({payload!r})\n"
            f"sys.exit({code})\n")


def test_account_snapshot(fake_cli):
    log = fake_cli("gh", gh_script(json.dumps(GH_USER)))
    snap = CopilotEngine.account_snapshot()
    assert json.loads(log.read_text().splitlines()[0]) == ["api", "/copilot_internal/user"]
    assert snap["credits_used"] == 116.0 and snap["remaining"] == 1383.5
    assert snap["entitlement"] == 1500.0
    assert snap["timestamp_utc"] == "2026-12-18T20:17:45.351Z"
    assert snap["reset"] == "2027-01-01T00:00:00.000Z"
    assert snap["time"].endswith("Z")
    assert CopilotEngine().account_snapshot()["credits_used"] == 116.0   # also on an instance


@pytest.mark.parametrize("payload, code", [
    (json.dumps(GH_USER), 1),
    ("not json", 0),
    (json.dumps({"copilot_plan": "individual"}), 0),
    (json.dumps({"quota_snapshots": {}, "quota_reset_date_utc": "x"}), 0),
    ("[1]", 0),
])
def test_account_snapshot_failures(fake_cli, payload, code):
    fake_cli("gh", gh_script(payload, code))
    assert CopilotEngine.account_snapshot() is None


def test_account_snapshot_without_gh(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert CopilotEngine.account_snapshot() is None
