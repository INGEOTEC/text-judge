"""Report: turn a results file into the numbers of the judge procedure.

Label proportions per formulation, the ``unk`` rate, consistency (the share of
texts whose k labels agree, ``unk`` counting as a label of its own), and the
majority vote scored against gold labels. Only texts with all k formulations
count toward consistency and the vote.
"""
from __future__ import annotations

import csv
import gzip
import json
import random
from pathlib import Path

from text_judge.data import DataError, cache_dir, download
from text_judge.rubric import UNK, Rubric

REFERENCE_URL = ("https://github.com/INGEOTEC/AprendizajeComputacional/"
                 "releases/download/datos-v1/delitos_juez.csv.gz")
REFERENCE_FILE = "delitos_juez.csv.gz"
REFERENCE_HEADING = "reference (Qwen3.5, GPU, published)"


# --- loading ---------------------------------------------------------------

def load_results(path) -> dict[tuple[str, str], dict]:
    """``{(engine, model_id): {id: {formulation: label}}}``.

    Lines that do not parse are skipped; when a pair appears twice, the last wins.
    """
    out: dict[tuple[str, str], dict] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
                key = (d["engine"], d.get("model_id") or d["model"])
                ident, formulation, label = d["id"], d["formulation"], d["label"]
                hash(ident)
            except (ValueError, KeyError, TypeError):
                continue
            if (isinstance(formulation, bool) or not isinstance(formulation, int)
                    or not isinstance(label, str)):
                continue
            out.setdefault(key, {}).setdefault(ident, {})[formulation] = label
    return out


# --- metrics ---------------------------------------------------------------

def _sort_key(i):
    return (str(type(i)), i)


def complete_items(labels_by_id, k) -> dict:
    """Only the ids that have all ``k`` formulations, in a stable order."""
    return {i: labels_by_id[i] for i in sorted(labels_by_id, key=_sort_key)
            if all(f in labels_by_id[i] for f in range(1, k + 1))}


def proportions(labels_by_id, k, labels) -> dict:
    """``{formulation: {label | "unk": share}}``; formulations without labels are absent."""
    result = {}
    for f in range(1, k + 1):
        found = [item[f] for item in labels_by_id.values() if f in item]
        if not found:
            continue
        shares = {label: found.count(label) / len(found) for label in labels}
        shares[UNK] = sum(1 for x in found if x not in labels) / len(found)
        result[f] = shares
    return result


def unk_rate(labels_by_id, labels=None) -> float:
    """The share of ``unk`` over all labels present (0.0 when there are none)."""
    found = [x for item in labels_by_id.values() for x in item.values()]
    if not found:
        return 0.0
    if labels is None:
        unk = sum(1 for x in found if x == UNK)
    else:
        unk = sum(1 for x in found if x not in labels)
    return unk / len(found)


def consistency_flags(complete, k) -> list[int]:
    """1 when all ``k`` labels of a text are equal (``unk`` counts as a label), else 0."""
    return [int(len({item[f] for f in range(1, k + 1)}) == 1) for item in complete.values()]


def majority(votes: list[str], labels, negative: str) -> str:
    """The label (never ``unk``) with a count strictly greater than k/2, else ``negative``."""
    for label in labels:
        if votes.count(label) > len(votes) / 2:
            return label
    return negative


def macro_recall(gold: list[str], pred: list[str], labels) -> float:
    """Mean over ``labels`` of TP / (TP + FN); a class with no gold items is skipped."""
    recalls = []
    for label in labels:
        support = sum(1 for g in gold if g == label)
        if support == 0:
            continue
        tp = sum(1 for g, p in zip(gold, pred) if g == label and p == label)
        recalls.append(tp / support)
    return sum(recalls) / len(recalls) if recalls else 0.0


def macro_f1(gold: list[str], pred: list[str], labels) -> float:
    """Mean over ``labels`` of 2PR / (P + R); a zero denominator counts as 0."""
    scores = []
    for label in labels:
        tp = sum(1 for g, p in zip(gold, pred) if g == label and p == label)
        predicted = sum(1 for p in pred if p == label)
        actual = sum(1 for g in gold if g == label)
        precision = tp / predicted if predicted else 0.0
        recall = tp / actual if actual else 0.0
        scores.append(2 * precision * recall / (precision + recall)
                      if precision + recall else 0.0)
    return sum(scores) / len(scores) if scores else 0.0


def bootstrap_ci(flags: list[int], B: int = 1000, seed: int = 0) -> tuple[float, float]:
    """Percentile 95 % interval of the mean of ``flags`` (``random.Random(seed)``)."""
    if not flags:
        raise ValueError("bootstrap_ci needs at least one flag")
    rng = random.Random(seed)
    n = len(flags)
    means = sorted(sum(flags[rng.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return means[int(0.025 * B)], means[int(0.975 * B) - 1]


def evaluate(labels_by_id, rubric: Rubric, gold: dict | None) -> dict:
    """All the numbers for one model."""
    k = rubric.k
    ids = set(labels_by_id)
    complete = complete_items(labels_by_id, k)
    flags = consistency_flags(complete, k)
    result = {
        "pairs_done": sum(1 for item in labels_by_id.values()
                          for f in item if 1 <= f <= k),
        "pairs_expected": (len(gold) if gold else len(ids)) * k,
        "texts_complete": len(complete),
        "proportions": proportions(labels_by_id, k, rubric.labels),
        "unk_rate": unk_rate(labels_by_id, rubric.labels),
        "consistency": sum(flags) / len(flags) if flags else None,
        "consistency_ci": list(bootstrap_ci(flags)) if flags else None,
    }
    if gold:
        scored = [i for i in complete if i in gold]
        y_true = [gold[i] for i in scored]
        y_pred = [majority([complete[i][f] for f in range(1, k + 1)],
                           rubric.labels, rubric.negative) for i in scored]
        result["n_scored"] = len(scored)
        result["macro_recall"] = macro_recall(y_true, y_pred, rubric.labels) if scored else None
        result["macro_f1"] = macro_f1(y_true, y_pred, rubric.labels) if scored else None
    return result


# --- the published reference -----------------------------------------------

def fetch_reference() -> Path:
    """The cached reference CSV, downloaded when missing."""
    path = cache_dir() / REFERENCE_FILE
    if path.is_file() and path.stat().st_size > 0:
        return path
    return download(REFERENCE_URL, path)


def load_reference(path) -> dict[str, dict]:
    """``{modelo: {indice: {prompt: etiqueta}}}``, only for ``particion == "prueba"``."""
    out: dict[str, dict] = {}
    try:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if row["particion"] != "prueba":
                    continue
                by_id = out.setdefault(row["modelo"], {})
                by_id.setdefault(int(row["indice"]), {})[int(row["prompt"])] = row["etiqueta"]
    except (OSError, EOFError, KeyError, ValueError, csv.Error) as exc:
        raise DataError(f"could not read the reference {path}: {exc!r}") from exc
    return out


# --- the report ------------------------------------------------------------

def build(results_path, rubric: Rubric, gold: dict | None, reference: dict | None = None) -> dict:
    """``{"results": [...], "reference": [...]}`` with one dict per model."""
    by_model = load_results(results_path)
    if not by_model:
        raise DataError(f"no results in {results_path}")
    report = {"results": [], "reference": []}
    for (engine, model_id), labels_by_id in sorted(by_model.items()):
        report["results"].append(
            {"engine": engine, "model_id": model_id, **evaluate(labels_by_id, rubric, gold)})
    for modelo, labels_by_id in sorted((reference or {}).items()):
        report["reference"].append(
            {"engine": "reference", "model_id": modelo, **evaluate(labels_by_id, rubric, gold)})
    return report


def _f4(x) -> str:
    return "-" if x is None else f"{x:.4f}"


def format_block(e: dict, rubric: Rubric) -> list[str]:
    lines = [f"{e['engine']} / {e['model_id']}   pairs {e['pairs_done']}/{e['pairs_expected']}"
             f"   texts complete {e['texts_complete']}"]
    for f in range(1, rubric.k + 1):
        shares = e["proportions"].get(f)
        if shares is None:
            lines.append(f"  formulation {f}: no labels")
            continue
        cells = "  ".join(f"{label} {_f4(shares[label])}" for label in rubric.labels)
        lines.append(f"  formulation {f}: {cells}  {UNK} {_f4(shares[UNK])}")
    lines.append(f"  unk rate {_f4(e['unk_rate'])}")
    ci = e["consistency_ci"]
    interval = f"  [{_f4(ci[0])}, {_f4(ci[1])}]" if ci else ""
    lines.append(f"  consistency {_f4(e['consistency'])}{interval}")
    if "macro_recall" in e:
        lines.append(f"  majority vote: macro-recall {_f4(e['macro_recall'])}  "
                     f"macro-F1 {_f4(e['macro_f1'])}  (n={e['n_scored']})")
    return lines


def format_text(report: dict, rubric: Rubric) -> str:
    lines: list[str] = []
    for e in report["results"]:
        lines.extend(format_block(e, rubric))
        lines.append("")
    if report["reference"]:
        lines.append(REFERENCE_HEADING)
        lines.append("")
        for e in report["reference"]:
            lines.extend(format_block(e, rubric))
            lines.append("")
    return "\n".join(lines).rstrip("\n")
