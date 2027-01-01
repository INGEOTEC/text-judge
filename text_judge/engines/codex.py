"""One ephemeral Codex CLI turn per classification."""
from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import time

from .base import Engine, EngineError, RATE_LIMIT, RateLimited, Reply, run_isolated

DISCOVERY_TIMEOUT = 5.0


def _responses(stream, deadline):
    # readline can block past the deadline on a partial notification.
    pending = b""
    while True:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stream], [], [], left)[0]:
            return
        chunk = os.read(stream.fileno(), 65536)
        if not chunk:
            return
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                yield json.loads(line)


def _discover():
    deadline = time.monotonic() + DISCOVERY_TIMEOUT
    with subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          bufsize=0) as proc:
        responses = _responses(proc.stdout, deadline)

        def send(message):
            proc.stdin.write((json.dumps(message) + "\n").encode())

        def request(number, method, params):
            send({"id": number, "method": method, "params": params})
            for message in responses:
                if message.get("id") == number and "method" not in message:
                    if "error" in message or not isinstance(message.get("result"), dict):
                        break
                    return message["result"]
            raise ValueError("missing RPC result")

        try:
            request(1, "initialize", {"clientInfo": {"name": "text-judge", "version": "0"}})
            send({"method": "initialized"})
            return request(2, "model/list", {}).get("data")
        finally:
            proc.stdin.close()
            proc.kill()  # Popen's context manager closes stdout and reaps the server.


def _failure(detail):
    # Host errors can echo both the prompt and credentials.
    if RATE_LIMIT.search(detail):
        return RateLimited("codex: usage or rate limit reached")
    return EngineError("codex: turn failed; check CLI login and model")


def _parse(result, model):
    answer = None
    started = completed = False
    usage = {}
    errors = []
    for line in result.stdout.split("\n"):
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event["type"]
        if not isinstance(kind, str) or completed:
            raise ValueError
        if kind == "turn.started":
            if started or answer is not None:
                raise ValueError
            started = True
        elif kind in ("error", "turn.failed"):
            errors.append(json.dumps(event))
        elif kind == "item.completed":
            item = event["item"]
            if item["type"] == "agent_message" and item.get("phase") in (None, "final_answer"):
                answer = item["text"]
            elif item["type"] == "error" and item.get("severity") != "warning":
                errors.append(json.dumps(item))
        elif kind == "turn.completed":
            completed = True
            usage = event.get("usage") or {}
        if kind in ("thread.started", "turn.started", "turn.completed"):
            reported = event.get("model") or event.get("model_id")
            if isinstance(reported, str) and reported.strip():
                model = reported

    if errors or result.returncode or not completed:
        raise _failure("\n".join(errors + [result.stderr]))
    if not isinstance(answer, str) or not answer.strip():
        raise EngineError("codex: missing final answer")

    def tokens(key):
        value = usage.get(key)
        return value if type(value) is int and value >= 0 else None

    return Reply(answer, model, tokens("input_tokens"), tokens("output_tokens"))


class CodexEngine(Engine):
    name = "codex"
    default_model = None

    @classmethod
    def installed(cls):
        return shutil.which("codex") is not None

    @classmethod
    def models(cls):
        """Suggest the visible default first, without requiring discovery to run."""
        try:
            entries = _discover()
        except (OSError, ValueError, AttributeError, RecursionError):
            return []
        models = []
        default = None
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict) or entry.get("hidden"):
                continue
            name = entry.get("id")
            if isinstance(name, str) and name.strip():
                if name not in models:
                    models.append(name)
                if entry.get("isDefault") and default is None:
                    default = name
        if default:
            models.remove(default)
            models.insert(0, default)
        return models

    def judge(self, prompt):
        argv = ["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", "--web-search", "disabled",
                "--ignore-user-config", "--no-read-memories", "--no-subagents",
                "--disable", "shell_tool", "--disable", "apps", "--disable", "hooks",
                "--disable", "image_generation", "--model", self.model, "-"]
        try:
            result = run_isolated(argv, self.timeout, stdin=prompt)
        except (OSError, UnicodeError):
            raise EngineError("codex: could not execute CLI or decode output") from None
        try:
            return _parse(result, self.model)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            if result.returncode:
                raise _failure(result.stderr) from None
            raise EngineError("codex: invalid event stream") from None
