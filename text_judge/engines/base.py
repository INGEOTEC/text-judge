"""Engine interface: one prompt in, one answer out, by calling a host CLI once."""
from __future__ import annotations

import abc
import re
import subprocess
import tempfile
from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class Reply:
    text: str
    model_id: str                     # exact id the host reports, else the requested model
    input_tokens: int | None = None   # None = the host did not report it; never guessed
    output_tokens: int | None = None
    cost_usd: float | None = None
    credits: float | None = None      # Copilot AI credits; None elsewhere


class EngineError(RuntimeError):
    """A call failed; worth retrying."""


class RateLimited(EngineError):
    """Usage or rate limit; the runner backs off."""


class EngineMissing(EngineError):
    """The CLI is not installed; never retried."""


RATE_LIMIT = re.compile(
    r"(?i)rate[ _-]?limit|too many requests|\b429\b|usage limit|"
    r"overloaded|quota|credits? (?:exhausted|exceeded|insufficient)|"
    r"insufficient credits|limit reached")


def error_for(message: str) -> EngineError:
    """``RateLimited`` when the message looks like a limit, else ``EngineError``."""
    if RATE_LIMIT.search(message):
        return RateLimited(message)
    return EngineError(message)


def run_isolated(argv: list[str], timeout: float,
                 env: dict | None = None, *, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run ``argv`` in a fresh empty temporary directory, with optional UTF-8 input.

    The exit status is not interpreted here; each engine does it.
    """
    with tempfile.TemporaryDirectory() as cwd:
        try:
            return subprocess.run(
                argv, cwd=cwd, stdin=subprocess.DEVNULL if stdin is None else None,
                input=stdin, encoding="utf-8" if stdin is not None else None,
                capture_output=True,
                text=True, timeout=timeout, env=env)
        except FileNotFoundError as exc:
            raise EngineMissing(f"{argv[0]}: command not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise EngineError(f"timeout after {timeout:g} s") from exc


class Engine(abc.ABC):
    name: ClassVar[str]
    default_model: ClassVar[str | None]

    def __init__(self, model: str | None = None, timeout: float = 120):
        self.model = model or self.default_model
        if self.model is None:
            raise ValueError(f"{self.name}: no model given and no default")
        self.timeout = timeout

    @classmethod
    @abc.abstractmethod
    def installed(cls) -> bool:
        """Whether the host CLI is available."""

    @classmethod
    @abc.abstractmethod
    def models(cls) -> list[str]:
        """Model names worth suggesting; any other id can still be passed."""

    @abc.abstractmethod
    def judge(self, prompt: str) -> Reply:
        """Send one prompt (one text) and return the host's answer."""

    @classmethod
    def account_snapshot(cls) -> dict | None:
        """The host account balance, when the host exposes one; ``None`` otherwise.

        Engines that can read it return ``{"time", "credits_used", "remaining",
        ...}`` and must never raise: reading a balance may not break a run.
        """
        return None
