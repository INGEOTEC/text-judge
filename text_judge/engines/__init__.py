"""Engines: one per host CLI."""
from text_judge.engines.base import (Engine, EngineError, EngineMissing,
                                     RateLimited, Reply)
from text_judge.engines.claude import ClaudeEngine
from text_judge.engines.codex import CodexEngine
from text_judge.engines.copilot import CopilotEngine
from text_judge.engines.opencode import OpencodeEngine

ENGINES: dict[str, type[Engine]] = {"claude": ClaudeEngine, "copilot": CopilotEngine,
                                    "opencode": OpencodeEngine, "codex": CodexEngine}


def get_engine(name: str) -> type[Engine]:
    """Raise ``ValueError`` naming the known engines when ``name`` is unknown."""
    try:
        return ENGINES[name]
    except KeyError:
        raise ValueError(
            f"unknown engine {name!r}; known engines: {', '.join(sorted(ENGINES))}"
        ) from None
