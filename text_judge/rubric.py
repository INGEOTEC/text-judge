"""Rubric format: loading, validation and rendering.

A rubric is a JSON file holding one instruction written as several
formulations (only the order of its parts changes between them), the labels
the judge may answer with, and the key of the output line that carries the
verdict.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

UNK = "unk"

_KEYS = ("name", "labels", "negative", "verdict_key", "formulations")
_OPTIONAL_KEYS = ("explanation_key",)


class RubricError(ValueError):
    """The rubric file is not valid."""


@dataclass(frozen=True)
class Rubric:
    name: str
    labels: tuple[str, ...]        # e.g. ("delito", "no_delito")
    negative: str                  # one of labels; the vote's fallback
    verdict_key: str               # e.g. "Veredicto"
    formulations: tuple[str, ...]  # each contains "{text}" exactly once
    explanation_key: str | None = None  # key of the explanation line, if any

    @property
    def k(self) -> int:
        return len(self.formulations)


def load_rubric(path) -> Rubric:
    """Read and validate a rubric JSON file."""
    path = Path(path)

    def fail(msg: str):
        raise RubricError(f"{path}: {msg}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"not valid JSON ({exc})")
    except UnicodeDecodeError as exc:
        fail(f"not valid UTF-8 ({exc})")
    except OSError as exc:
        fail(f"cannot be read ({exc})")
    if not isinstance(data, dict):
        fail("the top level must be a JSON object")

    missing = [key for key in _KEYS if key not in data]
    if missing:
        fail(f"missing keys: {', '.join(missing)}")
    extra = sorted(set(data) - set(_KEYS) - set(_OPTIONAL_KEYS))
    if extra:
        fail(f"unexpected keys: {', '.join(extra)}")

    for key in ("name", "verdict_key", "negative"):
        if not isinstance(data[key], str):
            fail(f"{key!r} must be a string")
    if not data["name"].strip():
        fail("'name' must not be empty")
    if not data["verdict_key"].strip():
        fail("'verdict_key' must not be empty")

    explanation_key = data.get("explanation_key")
    if "explanation_key" in data and (
            not isinstance(explanation_key, str) or not explanation_key.strip()):
        fail("'explanation_key' must be a non-empty string")

    labels = data["labels"]
    if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
        fail("'labels' must be a list of strings")
    if len(labels) < 2:
        fail("'labels' needs at least 2 entries")
    if len(set(labels)) != len(labels):
        fail("'labels' has duplicates")
    if UNK in labels:
        fail(f"{UNK!r} is reserved and cannot be a label")
    if data["negative"] not in labels:
        fail(f"'negative' ({data['negative']!r}) is not in 'labels'")

    forms = data["formulations"]
    if not isinstance(forms, list) or not forms:
        fail("'formulations' must be a non-empty list")
    for i, form in enumerate(forms, start=1):
        if not isinstance(form, str):
            fail(f"formulation {i} must be a string")
        if form.count("{text}") != 1:
            fail(f"formulation {i} must contain '{{text}}' exactly once")

    return Rubric(
        name=data["name"],
        labels=tuple(labels),
        negative=data["negative"],
        verdict_key=data["verdict_key"],
        formulations=tuple(forms),
        explanation_key=explanation_key,
    )


def render(rubric: Rubric, k: int, text: str) -> str:
    """Return formulation ``k`` (1-based) with ``text`` inserted.

    Uses ``str.replace``, never ``str.format``: texts and rubrics may contain
    braces.
    """
    if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= rubric.k:
        raise ValueError(f"k must be an integer in 1..{rubric.k}, got {k!r}")
    return rubric.formulations[k - 1].replace("{text}", text)


def rubric_digest(rubric: Rubric) -> str:
    """12 hex characters that identify the content of a rubric.

    Editing a rubric changes the digest, so files named after it (the pilot's)
    never mix results of two different codebooks.
    """
    payload = json.dumps(
        [rubric.name, list(rubric.labels), rubric.negative, rubric.verdict_key,
         list(rubric.formulations), rubric.explanation_key], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
