"""Verdict parser: read the label from the judge's reply."""
from __future__ import annotations

import re
from functools import lru_cache

from .rubric import UNK, Rubric

_NORMALISE = re.compile(r"[\s_-]+")


def _norm(s: str) -> str:
    return _NORMALISE.sub("", s.lower())


@lru_cache(maxsize=None)
def _patterns(labels: tuple[str, ...], verdict_key: str):
    # Longest label first, so that "no_delito" is tried before "delito".
    ordered = sorted(labels, key=len, reverse=True)
    alts = "|".join(re.escape(label).replace("_", r"[\s_-]*") for label in ordered)
    # A bracketed list of two or more labels: "[a o b]", "[a, b o c]",
    # "[a, b, or c]", "[a / b / c]".
    sep = r"(?:\s*,\s*(?:(?:o|or|y|and)\s+)?|\s+(?:o|or|y|and)\s+|\s*[/|]\s*)"
    bracket = re.compile(rf"(?i)\[\s*(?:{alts})(?:{sep}(?:{alts}))+\s*\]")
    key = re.escape(verdict_key)
    verdict = re.compile(
        rf"(?i)\b{key}\s*\**\s*(?:es\b\s*)?:?\s*[\*\[\"'`\s]*({alts})\b"
    )
    return bracket, verdict


def extract_label(response: str, rubric: Rubric) -> str:
    """Return one of ``rubric.labels``, or ``UNK`` when nothing can be read."""
    bracket, verdict = _patterns(rubric.labels, rubric.verdict_key)
    text = response.split("</think>")[-1]
    # A reply that only copies the format line decides nothing.
    text = bracket.sub("[?]", text)
    found = verdict.findall(text)
    if not found:
        return UNK
    last = _norm(found[-1])
    for label in rubric.labels:
        if _norm(label) == last:
            return label
    return UNK


_EXPLANATION_MAX = 500
_STRIP = " \t\r\n*_[]\"'`“”‘’«»"


def _clean_explanation(text: str) -> str:
    text = " ".join(text.strip(_STRIP).split())
    if len(text) > _EXPLANATION_MAX:
        text = text[:_EXPLANATION_MAX - 1] + "…"
    return text


def extract_explanation(response: str, rubric: Rubric) -> str | None:
    """The sentence after the explanation key, or ``None`` when there is none.

    Only the text after the last ``</think>`` is read. The last line that starts
    with the key wins; when nothing follows the key on its line, the next
    non-empty line is used. The result is at most 500 characters.
    """
    if rubric.explanation_key is None:
        return None
    pattern = re.compile(
        rf"(?i)^[\s>*_#-]*{re.escape(rubric.explanation_key)}[\s*_]*:[\s*_]*(.*)$")
    lines = response.split("</think>")[-1].splitlines()
    found = None
    for i, line in enumerate(lines):
        m = pattern.match(line)
        if not m:
            continue
        rest = _clean_explanation(m.group(1))
        if not rest:
            rest = next((_clean_explanation(x) for x in lines[i + 1:]
                         if _clean_explanation(x)), "")
        found = rest
    return found or None
