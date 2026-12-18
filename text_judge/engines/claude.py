"""Claude Code engine: ``claude -p`` with every source of extra context removed."""
from __future__ import annotations

import json
import shutil

from text_judge.engines.base import Engine, Reply, error_for, run_isolated


class ClaudeEngine(Engine):
    name = "claude"
    default_model = "haiku"

    @classmethod
    def installed(cls) -> bool:
        return shutil.which("claude") is not None

    @classmethod
    def models(cls) -> list[str]:
        return ["haiku", "sonnet", "opus"]

    def build_argv(self, prompt: str) -> list[str]:
        # No tools, no settings, no MCP, no session, empty system prompt: the
        # judge sees nothing but the prompt.
        return ["claude", "-p", prompt, "--model", self.model,
                "--output-format", "json", "--tools", "",
                "--no-session-persistence", "--strict-mcp-config",
                "--setting-sources", "", "--system-prompt", ""]

    def judge(self, prompt: str) -> Reply:
        cp = run_isolated(self.build_argv(prompt), self.timeout)
        try:
            data = json.loads(cp.stdout)
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
        except ValueError:
            raise error_for(f"{cp.stderr}\n{cp.stdout[:500]}".strip()
                            or "claude returned no output") from None
        if (cp.returncode != 0 or data.get("is_error")
                or data.get("subtype") != "success"):
            parts = [data.get("result"), data.get("api_error_status"), cp.stderr]
            message = "\n".join(str(p) for p in parts if p).strip()
            raise error_for(message or f"claude failed (exit {cp.returncode})")
        usage = data.get("usage")
        input_tokens = output_tokens = None
        if isinstance(usage, dict):
            input_tokens = sum(usage.get(k) or 0 for k in (
                "input_tokens", "cache_creation_input_tokens",
                "cache_read_input_tokens"))
            output_tokens = usage.get("output_tokens")
        model_usage = data.get("modelUsage")
        model_id = next(iter(model_usage)) if model_usage else self.model
        return Reply(
            text=data["result"],
            model_id=model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=data.get("total_cost_usd"),
            credits=None,
        )
