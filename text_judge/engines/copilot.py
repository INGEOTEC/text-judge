"""GitHub Copilot CLI engine: ``copilot -p`` with extra context switched off.

Every call is one premium request. Copilot reports AI credits and tokens in a
usage file, never money, so ``Reply.cost_usd`` stays ``None``.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from text_judge.engines.base import Engine, Reply, error_for, run_isolated

_MODEL_LINE = re.compile(r'^\s*-\s*"([^"]+)"\s*$')

# `--available-tools` with an empty list leaves no tool in the request
# (tool_count 0, measured with one real call); a bare `--available-tools` left 25.
TOOL_FLAGS: list[str] = ["--available-tools", ""]


class CopilotEngine(Engine):
    name = "copilot"
    default_model = "claude-haiku-5.5"

    @classmethod
    def installed(cls) -> bool:
        return shutil.which("copilot") is not None

    @classmethod
    def models(cls) -> list[str]:
        """The ids listed under ``model`` by ``copilot help config``; [] on failure."""
        try:
            cp = subprocess.run(["copilot", "help", "config"], capture_output=True,
                                text=True, timeout=20, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return []
        if cp.returncode != 0:
            return []
        models: list[str] = []
        in_block = False
        for line in cp.stdout.splitlines():
            if not in_block:
                in_block = line.strip().startswith("`model`:")
                continue
            m = _MODEL_LINE.match(line)
            if not m:
                break
            models.append(m.group(1))
        return models

    def build_argv(self, prompt: str, usage_file) -> list[str]:
        return ["copilot", "-p", prompt, "--model", self.model,
                "--output-format", "json", "--no-custom-instructions",
                "--disable-builtin-mcps", "--no-ask-user",
                "--usage-output-file", str(usage_file), *TOOL_FLAGS]

    def judge(self, prompt: str) -> Reply:
        # The usage file must not sit in the cwd that run_isolated creates.
        with tempfile.TemporaryDirectory() as tmp:
            usage_file = Path(tmp) / "usage.json"
            cp = run_isolated(self.build_argv(prompt, usage_file), self.timeout)
            events = _events(cp.stdout)
            message = next((e for e in reversed(events)
                            if e.get("type") == "assistant.message"), None)
            if cp.returncode != 0 or message is None:
                raise error_for(_failure_text(cp, events))
            data = message.get("data") or {}
            content = data.get("content")
            if not isinstance(content, str):
                raise error_for(_failure_text(cp, events) or "copilot: no answer text")
            usage = _read_usage(usage_file)
        input_tokens, output_tokens, credits = _consumption(usage)
        return Reply(
            text=content,
            model_id=data.get("model") or self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=None,
            credits=credits,
        )

    @classmethod
    def account_snapshot(cls) -> dict | None:
        """The premium-request balance from ``gh api /copilot_internal/user``.

        The endpoint is undocumented, so any failure gives ``None``; it must
        never break a run.
        """
        try:
            cp = subprocess.run(["gh", "api", "/copilot_internal/user"],
                                capture_output=True, text=True, timeout=30,
                                stdin=subprocess.DEVNULL)
            if cp.returncode != 0:
                return None
            data = json.loads(cp.stdout)
            q = data["quota_snapshots"]["premium_interactions"]
            return {
                "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "credits_used": float(q["credits_used"]),
                "remaining": float(q["quota_remaining"]),
                "entitlement": float(q["entitlement"]),
                "timestamp_utc": q["timestamp_utc"],
                "reset": data["quota_reset_date_utc"],
            }
        except (OSError, subprocess.SubprocessError, ValueError, KeyError,
                TypeError, AttributeError):
            return None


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


def _failure_text(cp, events) -> str:
    parts = [cp.stderr.strip()]
    for e in events:
        if "error" in str(e.get("type", "")):
            data = e.get("data")
            message = data.get("message") if isinstance(data, dict) else None
            parts.append(f"{e['type']}: {message}" if message else str(e["type"]))
    text = "\n".join(p for p in parts if p)
    return text or f"copilot failed (exit {cp.returncode}) without an answer"


def _read_usage(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _consumption(usage):
    """``(input_tokens, output_tokens, credits)``; each None when not reported."""
    if usage is None:
        return None, None, None
    metrics = usage.get("modelMetrics")
    totals = {"inputTokens": None, "outputTokens": None}
    if isinstance(metrics, dict):
        for m in metrics.values():
            u = m.get("usage") if isinstance(m, dict) else None
            if not isinstance(u, dict):
                continue
            for key in totals:
                if isinstance(u.get(key), (int, float)):
                    totals[key] = (totals[key] or 0) + u[key]
    nano = usage.get("totalNanoAiu")
    credits = nano / 1e9 if isinstance(nano, (int, float)) and not isinstance(nano, bool) else None
    return totals["inputTokens"], totals["outputTokens"], credits
