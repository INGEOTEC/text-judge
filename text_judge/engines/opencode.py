"""opencode engine: ``opencode run --standalone`` with a deny-all ``judge`` agent.

opencode's default agent sends its own system prompt and tool definitions
(about 4.9k tokens), which would flood the judge's context, and a custom agent
is only seen by a private server (``--standalone``). The agent is passed
through ``OPENCODE_CONFIG_CONTENT``. opencode exits 0 on provider errors, so
the events are inspected, never the exit code alone.

There is no default model: which ones exist depends on the providers each user
has connected (``opencode models``).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from text_judge.engines.base import (Engine, EngineError, EngineMissing, RateLimited,
                                     Reply, error_for, run_isolated)

JUDGE_CONFIG = {"agent": {"judge": {"mode": "primary",
                                    "prompt": "You are a text classifier.",
                                    "tools": {"*": False},
                                    "permission": {"*": "deny"}}}}


class OpencodeEngine(Engine):
    name = "opencode"
    default_model = None

    def __init__(self, model: str | None = None, timeout: float = 120):
        super().__init__(model, timeout)
        self.check_model()

    @classmethod
    def binary(cls) -> str | None:
        found = shutil.which("opencode")
        if found:
            return found
        fallback = Path.home() / ".opencode" / "bin" / "opencode"
        if fallback.is_file() and os.access(fallback, os.X_OK):
            return str(fallback)
        return None

    @classmethod
    def installed(cls) -> bool:
        return cls.binary() is not None

    @classmethod
    def models(cls) -> list[str]:
        """The ``provider/model`` ids of ``opencode models``; [] on any failure."""
        binary = cls.binary()
        if binary is None:
            return []
        try:
            cp = subprocess.run([binary, "models"], capture_output=True, text=True,
                                timeout=30, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return []
        if cp.returncode != 0:
            return []
        lines = (line.strip() for line in cp.stdout.splitlines())
        return [line for line in lines if line and "/" in line]

    def check_model(self) -> None:
        """Refuse a model that ``opencode models`` does not list (ignoring ``#variant``).

        Called from ``__init__``: the engine is built once per ``predict`` run,
        so a typo fails once and not 1,080 times.
        """
        listed = self.models()
        base = self.model.split("#")[0]
        if listed and base not in listed:
            raise EngineError(f"opencode: model {self.model!r} is not listed by "
                              "`opencode models`; run it to see the available ids")

    def build_argv(self, prompt: str) -> list[str]:
        # The model may be provider/model#variant: opencode's own syntax, passed as is.
        return [self.binary() or "opencode", "run", "--standalone", "--format", "json",
                "--agent", "judge", "--model", self.model, prompt]

    def build_env(self) -> dict:
        return dict(os.environ, OPENCODE_CONFIG_CONTENT=json.dumps(JUDGE_CONFIG))

    def judge(self, prompt: str) -> Reply:
        if self.binary() is None:
            raise EngineMissing("opencode: command not found")
        cp = run_isolated(self.build_argv(prompt), self.timeout, env=self.build_env())
        events = _events(cp.stdout)

        for e in events:
            if e.get("type") == "error":
                raise _error_from(e)

        text = "".join(
            (e.get("part") or {}).get("text") or ""
            for e in events if e.get("type") == "text")
        if cp.returncode != 0 or not text:
            raise error_for(cp.stderr.strip()
                            or f"opencode returned no answer (exit {cp.returncode})")

        input_tokens = output_tokens = cost = None
        for e in events:
            if e.get("type") != "step_finish":
                continue
            part = e.get("part") or {}
            tokens = part.get("tokens")
            if isinstance(tokens, dict):
                cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
                input_tokens = (input_tokens or 0) + _n(tokens.get("input")) \
                    + _n(cache.get("read")) + _n(cache.get("write"))
                output_tokens = (output_tokens or 0) + _n(tokens.get("output")) \
                    + _n(tokens.get("reasoning"))
            if isinstance(part.get("cost"), (int, float)) and not isinstance(part["cost"], bool):
                cost = (cost or 0) + part["cost"]
        return Reply(text=text, model_id=self.model, input_tokens=input_tokens,
                     output_tokens=output_tokens, cost_usd=cost, credits=None)


def _n(value) -> int | float:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            events.append(e)
    return events


def _error_from(event: dict) -> EngineError:
    err = event.get("error")
    if not isinstance(err, dict):
        return error_for(f"opencode error: {err}")
    data = err.get("data") if isinstance(err.get("data"), dict) else {}
    message = err.get("message") or data.get("message") or ""
    text = f"{err.get('type', 'error')}: {message}".strip()
    status = err.get("status", data.get("statusCode"))
    if status == 429:
        return RateLimited(text)
    return error_for(text)
