import json
import time
from pathlib import Path

import pytest

from text_judge.engines import CodexEngine, EngineError, EngineMissing, RateLimited


def test_suggestions_and_isolation(fake_codex):
    assert CodexEngine.installed()
    assert CodexEngine.models() == ["best", "other"]
    assert not fake_codex.exists()
    engine = CodexEngine("manual")
    prompts = ["--help\n¿qué? 🐍", "two"]
    for prompt in prompts:
        reply = engine.judge(prompt)
        assert reply.text == "Veredicto: delito\nPRIVATE-REPLY"
        assert reply.model_id == "manual"
        assert (reply.input_tokens, reply.output_tokens, reply.cost_usd) == (12, 4, None)
    calls = list(map(json.loads, fake_codex.read_text().splitlines()))
    assert [c["prompt"] for c in calls] == prompts
    assert calls[0]["cwd"] != calls[1]["cwd"]
    for call in calls:
        assert not call["ls"] and not Path(call["cwd"]).exists()
        args = call["argv"]
        assert args[-3:] == ["--model", "manual", "-"]
        assert {"--ephemeral", "--json", "read-only", "--skip-git-repo-check",
                "--ignore-user-config", "--web-search", "disabled", "shell_tool"} <= set(args)
        assert call["prompt"] not in " ".join(args)


def test_missing(monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert not CodexEngine.installed()
    assert CodexEngine.models() == []
    with pytest.raises(EngineMissing):
        CodexEngine("manual").judge("private")


def test_stalled_partial_line(fake_cli, monkeypatch):
    fake_cli("codex", 'import time\nprint("{", end="", flush=True)\ntime.sleep(8)')
    monkeypatch.setattr("text_judge.engines.codex.DISCOVERY_TIMEOUT", .2)
    start = time.monotonic()
    assert CodexEngine.models() == []
    with pytest.raises(EngineError, match="timeout"):
        CodexEngine("manual", timeout=.2).judge("private")
    assert time.monotonic() - start < 4


ANSWER = '{"type":"item.completed","item":{"type":"agent_message","text":"PRIVATE"}}'
DONE = '{"type":"turn.completed"}'


def test_manual_without_rpc_or_usage(fake_cli):
    fake_cli("codex", f'import sys\nif sys.argv[1]=="exec": print({ANSWER!r}, {DONE!r}, sep="\\n")')
    assert CodexEngine.models() == []
    reply = CodexEngine("unlisted").judge("private")
    assert reply.text == "PRIVATE"
    assert reply.input_tokens is reply.output_tokens is reply.cost_usd is None


@pytest.mark.parametrize("stream,code,error", [
    (ANSWER, 0, EngineError),
    (ANSWER + "\n" + DONE, 1, EngineError),
    (ANSWER + '\n{"type":"turn.failed","error":{"message":"PRIVATE"}}', 0, EngineError),
    ('{"type":"error","message":"PRIVATE usage limit"}', 1, RateLimited),
    ("PRIVATE invalid", 0, EngineError),
    (DONE, 0, EngineError),
    (ANSWER.replace('"text"', '"phase":"commentary","text"') + "\n" + DONE, 0, EngineError),
])
def test_redacted_failures(fake_cli, stream, code, error):
    fake_cli("codex", f'import sys\nprint({stream!r})\nprint("PRIVATE", file=sys.stderr)\nsys.exit({code})')
    with pytest.raises(error) as caught:
        CodexEngine("manual").judge("PRIVATE")
    assert type(caught.value) is error
    assert "PRIVATE" not in str(caught.value)


def test_reported_model_and_last_message(fake_cli):
    stream = "\n".join([ANSWER, ANSWER.replace("PRIVATE", "final"),
                        '{"type":"turn.completed","model":"actual"}'])
    fake_cli("codex", f"print({stream!r})")
    reply = CodexEngine("alias").judge("private")
    assert (reply.text, reply.model_id) == ("final", "actual")
