"""Codebook spec: turn a short description of a coding task into a rubric.

A *spec* is a small JSON object (the task, optional conditions and the
categories with their definitions, in the user's own words). ``build_rubric``
writes the base formulation with the structure of the Delitos rubric and
derives the other formulations by permuting the order of the criteria items
and of the verdict options, which is the only thing formulations may differ in.
Everything here is deterministic and never calls a model.
"""
from __future__ import annotations

import json
import random
import re
from math import factorial
from pathlib import Path

from .rubric import UNK

LANGUAGES = ("es", "en")

_KEYS = ("name", "language", "task", "conditions_intro", "conditions", "input_name",
         "categories", "fallback", "verdict_key", "explanation_key")

_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
_LABEL = re.compile(r"^[a-z][a-z0-9_]*$")

# Fixed words of the template, per language.
_WORDS = {
    "es": {
        "preamble": "Eres un evaluador. Tu tarea es {task}",
        "input": "Entrada",
        "criteria": "Criterios",
        "output": "Formato de salida",
        "or": "o",
        "hint": "[Una oración que explique la decisión]",
        "input_name": "Texto",
        "verdict_key": "Veredicto",
        "explanation_key": "Explicación breve",
    },
    "en": {
        "preamble": "You are an evaluator. Your task is to {task}",
        "input": "Input",
        "criteria": "Criteria",
        "output": "Output format",
        "or": "or",
        "hint": "[One sentence that explains the decision]",
        "input_name": "Text",
        "verdict_key": "Verdict",
        "explanation_key": "Brief explanation",
    },
}


class CodebookError(ValueError):
    """The codebook spec (or a request derived from it) is not valid."""


def _strings(value):
    """Yield every string inside a JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def validate_spec(data, source: str = "spec") -> dict:
    """Validate a spec dict and return a copy with the defaults filled in."""

    def fail(msg: str):
        raise CodebookError(f"{source}: {msg}")

    if not isinstance(data, dict):
        fail("the top level must be a JSON object")
    extra = sorted(set(data) - set(_KEYS))
    if extra:
        fail(f"unexpected keys: {', '.join(extra)}")
    missing = [k for k in ("name", "language", "task", "categories", "fallback")
               if k not in data]
    if missing:
        fail(f"missing keys: {', '.join(missing)}")
    for text in _strings(data):
        if "{text}" in text:
            fail("no string may contain '{text}': it is the placeholder the "
                 "rubric adds itself")

    def non_empty_str(key):
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            fail(f"{key!r} must be a non-empty string")
        return value

    name = non_empty_str("name")
    if not _NAME.match(name):
        fail(f"'name' ({name!r}) may only contain letters, digits, '_' and '-'")
    language = data["language"]
    if language not in LANGUAGES:
        fail(f"'language' must be one of {', '.join(LANGUAGES)}, got {language!r}")
    words = _WORDS[language]
    task = non_empty_str("task")

    conditions = data.get("conditions")
    intro = data.get("conditions_intro")
    if conditions is not None:
        if (not isinstance(conditions, list) or not conditions
                or not all(isinstance(c, str) and c.strip() for c in conditions)):
            fail("'conditions' must be a non-empty list of non-empty strings")
        if intro is None:
            fail("'conditions' needs 'conditions_intro', the sentence that "
                 "introduces the numbered list")
    if intro is not None:
        if conditions is None:
            fail("'conditions_intro' is only used together with 'conditions'")
        if not isinstance(intro, str) or not intro.strip():
            fail("'conditions_intro' must be a non-empty string")

    optional = {}
    for key in ("input_name", "verdict_key", "explanation_key"):
        value = data.get(key, words[key])
        if not isinstance(value, str) or not value.strip():
            fail(f"{key!r} must be a non-empty string")
        optional[key] = value

    categories = data["categories"]
    if not isinstance(categories, list) or len(categories) < 2:
        fail("'categories' must be a list with at least 2 categories")
    clean, seen, squashed = [], set(), {}
    for i, cat in enumerate(categories, start=1):
        if not isinstance(cat, dict) or set(cat) != {"label", "definition"}:
            fail(f"category {i} must be an object with exactly the keys "
                 "'label' and 'definition'")
        label, definition = cat["label"], cat["definition"]
        if not isinstance(label, str) or not _LABEL.match(label):
            fail(f"category {i}: label {label!r} must be lower-case ASCII: a "
                 "letter followed by letters, digits or '_'")
        if label == UNK:
            fail(f"category {i}: {UNK!r} is reserved and cannot be a label")
        if label in seen:
            fail(f"category {i}: duplicate label {label!r}")
        key = label.replace("_", "")
        if key in squashed:
            fail(f"labels {squashed[key]!r} and {label!r} are the same once '_' "
                 "is removed, and the verdict parser ignores '_'")
        if not isinstance(definition, str) or not definition.strip():
            fail(f"category {i} ({label}): 'definition' must be a non-empty string")
        seen.add(label)
        squashed[key] = label
        clean.append({"label": label, "definition": definition})

    fallback = data["fallback"]
    if not isinstance(fallback, str) or fallback not in seen:
        fail(f"'fallback' ({fallback!r}) must be one of the labels: "
             f"{', '.join(c['label'] for c in clean)}")

    spec = {"name": name, "language": language, "task": task}
    if conditions is not None:
        spec["conditions_intro"] = intro
        spec["conditions"] = list(conditions)
    spec.update(optional)
    spec["categories"] = clean
    spec["fallback"] = fallback
    return spec


def load_spec(path) -> dict:
    """Read a spec JSON file, validate it and fill in the defaults."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CodebookError(f"{path}: not valid JSON ({exc})") from None
    except UnicodeDecodeError as exc:
        raise CodebookError(f"{path}: not valid UTF-8 ({exc})") from None
    except OSError as exc:
        raise CodebookError(f"{path}: cannot be read ({exc})") from None
    return validate_spec(data, str(path))


def _join_options(labels: list[str], word: str) -> str:
    if len(labels) == 1:
        return labels[0]
    return f"{', '.join(labels[:-1])} {word} {labels[-1]}"


def formulation(spec: dict, item_order, option_order) -> str:
    """One formulation: criteria in ``item_order``, options in ``option_order``.

    Both orders are tuples of category indices. The spec must be validated.
    """
    words = _WORDS[spec["language"]]
    cats = spec["categories"]
    n = len(cats)
    for name, order in (("item_order", item_order), ("option_order", option_order)):
        if sorted(order) != list(range(n)):
            raise CodebookError(f"{name} must be a permutation of 0..{n - 1}, "
                                f"got {tuple(order)!r}")
    blocks = [words["preamble"].format(task=spec["task"])]
    if "conditions" in spec:
        blocks.append(spec["conditions_intro"])
        blocks.append("\n".join(f"{i}. {c}" for i, c in enumerate(spec["conditions"], 1)))
    blocks.append(words["input"])
    blocks.append(f"{spec['input_name']}: {{text}}")
    blocks.append(words["criteria"])
    for i in item_order:
        blocks.append(f"{cats[i]['label']}: {cats[i]['definition']}")
    blocks.append(words["output"])
    options = _join_options([cats[i]["label"] for i in option_order], words["or"])
    blocks.append(f"{spec['verdict_key']}: [{options}]\n"
                  f"{spec['explanation_key']}: {words['hint']}")
    return "\n\n".join(blocks)


def orders(n: int, k: int, seed: int = 0) -> list[tuple[tuple, tuple]]:
    """``k`` distinct ``(item_order, option_order)`` pairs for ``n`` categories.

    The first pair is the identity; the rest come from ``random.Random(seed)``,
    so the same arguments always give the same list.
    """
    maximum = factorial(n) ** 2
    if k < 1 or k > maximum:
        raise CodebookError(f"k must be between 1 and {maximum} (the number of "
                            f"distinct orderings of {n} categories), got {k}")
    identity = tuple(range(n))
    pairs = [(identity, identity)]
    rng = random.Random(seed)
    while len(pairs) < k:
        items = tuple(rng.sample(range(n), n))
        options = tuple(rng.sample(range(n), n))
        if (items, options) not in pairs:
            pairs.append((items, options))
    return pairs


def build_rubric(spec: dict, k: int = 3) -> dict:
    """The rubric (a dict ready to be written as JSON) for a validated spec."""
    labels = [c["label"] for c in spec["categories"]]
    pairs = orders(len(labels), k)
    return {
        "name": spec["name"],
        "labels": labels,
        "negative": spec["fallback"],
        "verdict_key": spec["verdict_key"],
        "explanation_key": spec["explanation_key"],
        "formulations": [formulation(spec, *pair) for pair in pairs],
    }
