"""The pilot: label a small sample with explanations, to read before a full run.

A researcher runs 20-30 texts, reads each label and the reason the model gave,
adjusts the codebook and repeats. The files are named after the digest of the
rubric, so an edited rubric starts a new pilot and an unchanged one resumes.
"""
from __future__ import annotations

import random
from datetime import datetime, timezone
from pathlib import Path

from text_judge.export import vote_summary
from text_judge.rubric import UNK, Rubric, rubric_digest

TEXT_PREVIEW = 200


def pick(records: list, n: int, seed: int = 0) -> list:
    """``n`` records chosen at random (seeded), kept in input order."""
    if len(records) <= n:
        return list(records)
    chosen = random.Random(seed).sample(range(len(records)), n)
    return [records[i] for i in sorted(chosen)]


def paths(out_dir, rubric: Rubric) -> dict:
    """The ``results``, ``table`` and ``summary`` files of the pilot of ``rubric``."""
    base = Path(out_dir) / f"pilot-{rubric_digest(rubric)}"
    return {"results": base.with_suffix(".jsonl"),
            "table": base.with_suffix(".csv"),
            "summary": base.with_suffix(".json")}


def _per(total, count):
    return None if total is None or not count else total / count


def summary(stats: dict, settings, engine, rubric: Rubric, n_texts: int) -> dict:
    """What the pilot measured, for the estimate of the full run.

    ``seconds_per_call`` excludes the pause. The token, cost and credit figures
    are per written pair and ``None`` when the engine did not report them.
    """
    calls, written = stats["calls"], stats["written"]
    return {
        "engine": engine.name,
        "model": engine.model,
        "rubric": rubric.name,
        "digest": rubric_digest(rubric),
        "n_texts": n_texts,
        "k": rubric.k,
        "pause": settings.pause,
        "calls": calls,
        "written": written,
        "seconds_per_call": _per(stats["call_seconds"], calls),
        "input_tokens_per_call": _per(stats["input_tokens"], written),
        "output_tokens_per_call": _per(stats["output_tokens"], written),
        "cost_usd_per_call": _per(stats["cost_usd"], written),
        "credits_per_call": _per(stats["credits"], written),
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def columns(rubric: Rubric) -> list[str]:
    return (["tj_id", "text", "tj_label", "tj_agree", "tj_votes"]
            + [f"tj_label_{f}" for f in range(1, rubric.k + 1)]
            + [f"tj_explanation_{f}" for f in range(1, rubric.k + 1)])


def pilot_rows(records: list, labels_by_id: dict, explanations: dict,
               rubric: Rubric) -> list[dict]:
    """One row per record with the columns of ``columns(rubric)`` (all strings)."""
    rows = []
    for rec in records:
        item = labels_by_id.get(rec["id"]) or {}
        found = explanations.get(rec["id"]) or {}
        votes = vote_summary(item, rubric)
        row = {"tj_id": str(rec["id"]), "text": rec["text"],
               "tj_label": votes["label"], "tj_agree": votes["agree"],
               "tj_votes": votes["votes"]}
        for f in range(1, rubric.k + 1):
            row[f"tj_label_{f}"] = item.get(f, "")
        for f in range(1, rubric.k + 1):
            row[f"tj_explanation_{f}"] = found.get(f) or ""
        rows.append(row)
    return rows


def _preview(text: str) -> str:
    text = " ".join(text.split())
    return text[:TEXT_PREVIEW] + "…" if len(text) > TEXT_PREVIEW else text


def format_pilot(rows: list[dict], rubric: Rubric) -> str:
    """One block per text, then the totals."""
    lines: list[str] = []
    for row in rows:
        head = f"[id {row['tj_id']}] {row['tj_label']}   votes {row['tj_votes']}"
        if row["tj_agree"] == "0":
            head += "   formulations disagree"
        lines.append(head)
        lines.append(f"  text: {_preview(row['text'])}")
        for f in range(1, rubric.k + 1):
            label = row[f"tj_label_{f}"]
            if label:
                lines.append(f"  {f} {label}: "
                             f"{row[f'tj_explanation_{f}'] or '(no explanation)'}")
        lines.append("")
    counts = {label: sum(1 for r in rows if r["tj_label"] == label)
              for label in rubric.labels}
    unk = sum(1 for r in rows for f in range(1, rubric.k + 1)
              if r[f"tj_label_{f}"] == UNK)
    pairs = sum(1 for r in rows for f in range(1, rubric.k + 1)
                if r[f"tj_label_{f}"])
    lines.append(f"texts: {len(rows)}")
    lines.append("final labels: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    lines.append(f"formulations disagree: {sum(1 for r in rows if r['tj_agree'] == '0')} "
                 f"of {len(rows)} texts")
    lines.append(f"unk labels: {unk} of {pairs}")
    return "\n".join(lines)
