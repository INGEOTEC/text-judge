"""Export: the original table plus the judge's columns, written as CSV.

Added columns are prefixed ``tj_``: ``tj_id``, ``tj_label`` (the majority
vote), ``tj_agree`` (1 when all formulations agree), ``tj_votes`` and one
``tj_label_<f>`` per formulation. A name collision is an error, never a silent
rename.
"""
from __future__ import annotations

import csv
import json
import os
import tempfile
from pathlib import Path

from text_judge import report
from text_judge.data import DataError
from text_judge.rubric import UNK, Rubric
from text_judge.table import Table


def pick_model(by_model: dict, model_id: str | None = None) -> dict:
    """The ``{id: {formulation: label}}`` of one model of ``report.load_results``."""
    if not by_model:
        raise DataError("no results in the results file")
    if model_id is not None:
        for (engine, mid), labels_by_id in by_model.items():
            if mid == model_id:
                return labels_by_id
        known = ", ".join(sorted(mid for _, mid in by_model))
        raise DataError(f"no results for model id {model_id!r}; the results hold: {known}")
    if len(by_model) == 1:
        return next(iter(by_model.values()))
    models = "; ".join(f"{engine} / {mid}" for engine, mid in sorted(by_model))
    raise DataError(f"the results hold several models ({models}); "
                    "choose one with --model-id")


def vote_summary(item: dict, rubric: Rubric) -> dict:
    """``label, agree, votes, top`` for the labels of one id (``{formulation: label}``)."""
    k = rubric.k
    complete = all(f in item for f in range(1, k + 1))
    found = [item[f] for f in range(1, k + 1) if f in item]
    counts: dict[str, int] = {}
    for label in found:
        counts[label] = counts.get(label, 0) + 1

    def order(label):
        position = rubric.labels.index(label) if label in rubric.labels else len(rubric.labels)
        return (-counts[label], label == UNK, position, label)

    ranked = sorted(counts, key=order)
    label = agree = ""
    if complete:
        label = report.majority(found, rubric.labels, rubric.negative)
        agree = "1" if len(set(found)) == 1 else "0"
    return {
        "label": label,
        "agree": agree,
        "votes": "|".join(f"{name}:{counts[name]}" for name in ranked),
        "top": max(counts.values()) if counts else 0,
    }


def load_explanations(path, model_id: str | None = None) -> dict:
    """``{id: {formulation: str | None}}`` of the model ``pick_model`` would choose.

    Only result lines with an ``explanation`` key count (``predict --explain``
    writes it, possibly as ``null``). The result is empty when there are none.
    """
    by_model: dict = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
                key = (d["engine"], d.get("model_id") or d["model"])
                ident, formulation = d["id"], d["formulation"]
                hash(ident)
            except (ValueError, KeyError, TypeError):
                continue
            if ("explanation" not in d or isinstance(formulation, bool)
                    or not isinstance(formulation, int)
                    or not isinstance(d["explanation"], (str, type(None)))):
                continue
            by_model.setdefault(key, {}).setdefault(ident, {})[formulation] = d["explanation"]
    if not by_model:
        return {}
    # Models without explanations must not change the rule of which model is chosen.
    labelled = report.load_results(path)
    chosen = pick_model(labelled, model_id)
    for key, labels in labelled.items():
        if labels is chosen:
            return by_model.get(key, {})
    return {}


def added_columns(rubric: Rubric, explanations: bool = False) -> list[str]:
    columns = (["tj_id", "tj_label", "tj_agree", "tj_votes"]
               + [f"tj_label_{f}" for f in range(1, rubric.k + 1)])
    if explanations:
        columns += [f"tj_explanation_{f}" for f in range(1, rubric.k + 1)]
    return columns


def export_table(table: Table, ids: list, labels_by_id: dict, rubric: Rubric,
                 explanations: dict | None = None) -> tuple[list[str], list[dict]]:
    """``(columns, rows)``: the table in its order, then the ``tj_`` columns.

    A non-empty ``explanations`` (see ``load_explanations``) adds
    ``tj_explanation_1..k`` after ``tj_label_k``.
    """
    extra = added_columns(rubric, bool(explanations))
    clash = [name for name in extra if name in table.columns]
    if clash:
        raise DataError(f"{table.source} already has the column(s) {', '.join(clash)}; "
                        "rename them before exporting")
    if len(ids) != len(table.rows):
        raise DataError("export needs one id per row")
    rows = []
    for ident, row in zip(ids, table.rows):
        out = dict(row)
        item = labels_by_id.get(ident)
        out["tj_id"] = str(ident)
        if item:
            summary = vote_summary(item, rubric)
            out["tj_label"] = summary["label"]
            out["tj_agree"] = summary["agree"]
            out["tj_votes"] = summary["votes"]
        else:
            out["tj_label"] = out["tj_agree"] = out["tj_votes"] = ""
        for f in range(1, rubric.k + 1):
            out[f"tj_label_{f}"] = item.get(f, "") if item else ""
        if explanations:
            found = explanations.get(ident) or {}
            for f in range(1, rubric.k + 1):
                out[f"tj_explanation_{f}"] = found.get(f) or ""
        rows.append(out)
    return list(table.columns) + extra, rows


def review_rows(records: list, labels_by_id: dict, explanations: dict,
                rubric: Rubric) -> tuple[list[str], list[dict]]:
    """``(columns, rows)`` of the texts whose formulations do not all agree.

    Only complete texts (all ``k`` labels, ``unk`` counts as a label) with at
    least two different labels are included, the most split vote first, then the
    most ``unk`` labels, then input order. ``reviewer_label`` and
    ``reviewer_note`` are left empty for the reviewer; the ``tj_explanation_*``
    columns appear only when ``explanations`` is not empty.
    """
    k = rubric.k
    with_explanations = bool(explanations)
    columns = (["tj_id", "text", "tj_votes", "tj_label"]
               + [f"tj_label_{f}" for f in range(1, k + 1)]
               + ([f"tj_explanation_{f}" for f in range(1, k + 1)]
                  if with_explanations else [])
               + ["reviewer_label", "reviewer_note"])
    queue = []
    for position, rec in enumerate(records):
        item = labels_by_id.get(rec["id"])
        if not item or not all(f in item for f in range(1, k + 1)):
            continue
        found = [item[f] for f in range(1, k + 1)]
        if len(set(found)) == 1:
            continue
        summary = vote_summary(item, rubric)
        queue.append(((summary["top"], -found.count(UNK), position), rec, item, summary))
    queue.sort(key=lambda entry: entry[0])
    rows = []
    for _, rec, item, summary in queue:
        row = {"tj_id": str(rec["id"]), "text": rec["text"], "tj_votes": summary["votes"],
               "tj_label": summary["label"]}
        for f in range(1, k + 1):
            row[f"tj_label_{f}"] = item[f]
        if with_explanations:
            found = explanations.get(rec["id"]) or {}
            for f in range(1, k + 1):
                row[f"tj_explanation_{f}"] = found.get(f) or ""
        row["reviewer_label"] = row["reviewer_note"] = ""
        rows.append(row)
    return columns, rows


def write_csv(path, columns, rows, bom: bool = True) -> None:
    """Write a CSV atomically (temporary file in the same directory, then rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(columns), delimiter=",",
                                    quoting=csv.QUOTE_MINIMAL)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
