import csv
import gzip
import json
from pathlib import Path

import pytest

from text_judge import report
from text_judge.data import DataError, cache_dir
from text_judge.report import (bootstrap_ci, complete_items, consistency_flags, evaluate,
                               fetch_reference, load_reference, load_results, macro_f1,
                               macro_recall, majority, proportions, unk_rate)
from text_judge.rubric import Rubric, load_rubric

RUBRIC = load_rubric(Path(__file__).resolve().parent.parent / "examples" / "delitos" / "rubric.json")
LABELS = RUBRIC.labels
D, N, U = "delito", "no_delito", "unk"


@pytest.mark.parametrize("votes, expected", [
    ([D, D, N], D),
    ([D, U, U], N),
    ([N, U, D], N),
    ([U, U, U], N),
    ([D, D, D], D),
    ([N, N, D], N),
    ([D, D, U], D),
])
def test_majority(votes, expected):
    assert majority(votes, LABELS, "no_delito") == expected


def test_consistency_flags():
    complete = {0: {1: U, 2: U, 3: U}, 1: {1: D, 2: D, 3: U}, 2: {1: D, 2: D, 3: D}}
    assert consistency_flags(complete, 3) == [1, 0, 1]


def test_macro_recall_and_f1_by_hand():
    gold = [D, D, D, D, N, N]
    pred = [D, D, D, D, D, N]
    # delito: TP 4, actual 4, predicted 5 -> R 1.0, P 0.8, F1 0.8889
    # no_delito: TP 1, actual 2, predicted 1 -> R 0.5, P 1.0, F1 0.6667
    assert macro_recall(gold, pred, LABELS) == pytest.approx(0.75)
    assert macro_f1(gold, pred, LABELS) == pytest.approx((8 / 9 + 2 / 3) / 2)


def test_class_never_predicted():
    gold, pred = [D, N], [N, N]
    # delito: P and R are 0, so F1 is 0; no_delito: P 0.5, R 1.0, F1 2/3
    assert macro_f1(gold, pred, LABELS) == pytest.approx(1 / 3)
    assert macro_recall(gold, pred, LABELS) == pytest.approx(0.5)


def test_macro_recall_skips_class_without_gold():
    assert macro_recall([N, N], [N, D], LABELS) == pytest.approx(0.5)


def test_bootstrap_ci():
    assert bootstrap_ci([1] * 20) == (1.0, 1.0)
    flags = [1] * 12 + [0] * 8
    lo, hi = bootstrap_ci(flags)
    assert bootstrap_ci(flags) == (lo, hi)               # reproducible
    assert lo <= sum(flags) / len(flags) <= hi
    assert 0.0 <= lo < hi <= 1.0
    with pytest.raises(ValueError):
        bootstrap_ci([])


def test_bootstrap_uses_percentiles_25_and_974():
    # With B=1000 the interval is (means[25], means[974]) of the sorted means.
    import random
    flags = [1, 0, 1, 1, 0, 1, 0, 0, 1, 1]
    rng = random.Random(0)
    means = sorted(sum(flags[rng.randrange(10)] for _ in range(10)) / 10 for _ in range(1000))
    assert bootstrap_ci(flags) == (means[25], means[974])


def labels_for(n=4, missing=None):
    out = {}
    for i in range(n):
        out[i] = {f: (D if i % 2 == 0 else N) for f in (1, 2, 3)}
    if missing is not None:
        del out[missing[0]][missing[1]]
    return out


def test_complete_items_and_proportions():
    by_id = labels_for(missing=(1, 3))
    assert sorted(complete_items(by_id, 3)) == [0, 2, 3]
    p = proportions(by_id, 3, LABELS)
    assert p[1] == {D: 0.5, N: 0.5, U: 0.0}
    assert p[3][D] == pytest.approx(2 / 3)


def test_unk_rate():
    by_id = {0: {1: U, 2: D, 3: U}, 1: {1: N}}
    assert unk_rate(by_id) == pytest.approx(0.5)
    assert unk_rate({}) == 0.0


def test_evaluate_missing_formulation():
    by_id = labels_for(missing=(1, 3))
    gold = {0: D, 1: N, 2: D, 3: N}
    e = evaluate(by_id, RUBRIC, gold)
    assert e["texts_complete"] == 3
    assert e["pairs_done"] == 11 and e["pairs_expected"] == 12
    assert e["consistency"] == 1.0 and e["consistency_ci"] == [1.0, 1.0]
    assert e["n_scored"] == 3      # id 1 is incomplete and is excluded
    assert e["macro_recall"] == 1.0 and e["macro_f1"] == 1.0
    assert e["unk_rate"] == 0.0


def test_evaluate_unk_is_a_label_and_the_negative():
    by_id = {0: {1: D, 2: D, 3: U}, 1: {1: U, 2: U, 3: U}, 2: {1: D, 2: U, 3: U}}
    gold = {0: D, 1: N, 2: D}
    e = evaluate(by_id, RUBRIC, gold)
    assert e["consistency"] == pytest.approx(1 / 3)      # only the all-unk text agrees
    assert e["unk_rate"] == pytest.approx(6 / 9)
    # votes: D, N, N -> recall: delito 1/2, no_delito 1/1
    assert e["macro_recall"] == pytest.approx(0.75)


def test_evaluate_without_gold():
    e = evaluate(labels_for(), RUBRIC, None)
    assert e["pairs_expected"] == 12 and "macro_recall" not in e
    assert e["consistency"] == 1.0


def test_evaluate_no_complete_text():
    e = evaluate({0: {1: D}}, RUBRIC, {0: D})
    assert e["consistency"] is None and e["consistency_ci"] is None
    assert e["macro_recall"] is None and e["n_scored"] == 0


def write_results(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def row(i, f, label, model_id="m-1", engine="claude"):
    return {"id": i, "formulation": f, "label": label, "engine": engine,
            "model": "m", "model_id": model_id, "rubric": "delitos", "time": "t"}


def test_load_results(tmp_path):
    p = tmp_path / "r.jsonl"
    write_results(p, [row(0, 1, D), row(0, 1, N), row(0, 2, D),
                      row(1, 1, N, model_id="m-2")])
    with open(p, "a") as f:
        f.write("not json\n[1]\n" + '{"id": 5, "formulation": 1, "lab')
    out = load_results(p)
    assert out == {("claude", "m-1"): {0: {1: N, 2: D}},
                   ("claude", "m-2"): {1: {1: N}}}


def make_reference(path):
    rows = [("particion", "indice", "modelo", "prompt", "etiqueta")]
    for part in ("prueba", "entrenamiento"):
        for modelo in ("qwen3.5-2b", "qwen3.5-4b"):
            for i in range(4):
                for prompt in (1, 2, 3):
                    label = D if (i % 2 == 0) == (part == "prueba") else N
                    rows.append((part, i, modelo, prompt, label))
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


def test_load_reference_only_prueba(tmp_path):
    ref = load_reference(make_reference(tmp_path / "ref.csv.gz"))
    assert set(ref) == {"qwen3.5-2b", "qwen3.5-4b"}
    assert sorted(ref["qwen3.5-2b"]) == [0, 1, 2, 3]
    assert ref["qwen3.5-2b"][0] == {1: D, 2: D, 3: D}
    assert ref["qwen3.5-2b"][1] == {1: N, 2: N, 3: N}   # not the entrenamiento labels


def test_load_reference_bad_file(tmp_path):
    bad = tmp_path / "bad.gz"
    bad.write_bytes(b"not gzip")
    with pytest.raises(DataError):
        load_reference(bad)


def test_fetch_reference_uses_cache(monkeypatch):
    make_reference(cache_dir() / "delitos_juez.csv.gz")

    def boom(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(report.download.__globals__["urllib"].request, "urlopen", boom)
    assert fetch_reference() == cache_dir() / "delitos_juez.csv.gz"


def test_build_and_format(tmp_path):
    p = tmp_path / "r.jsonl"
    write_results(p, [row(i, f, D if i % 2 == 0 else N) for i in range(4) for f in (1, 2, 3)])
    gold = {0: D, 1: N, 2: D, 3: N}
    ref = load_reference(make_reference(tmp_path / "ref.csv.gz"))
    rep = report.build(p, RUBRIC, gold, ref)
    assert [e["model_id"] for e in rep["results"]] == ["m-1"]
    assert [e["model_id"] for e in rep["reference"]] == ["qwen3.5-2b", "qwen3.5-4b"]
    assert rep["reference"][0]["engine"] == "reference"
    text = report.format_text(rep, RUBRIC)
    lines = text.splitlines()
    assert lines[0] == "claude / m-1   pairs 12/12   texts complete 4"
    assert lines[1] == "  formulation 1: delito 0.5000  no_delito 0.5000  unk 0.0000"
    assert "  unk rate 0.0000" in lines
    assert "  consistency 1.0000  [1.0000, 1.0000]" in lines
    assert "  majority vote: macro-recall 1.0000  macro-F1 1.0000  (n=4)" in lines
    assert text.index("reference (Qwen3.5, GPU, published)") > text.index("claude / m-1")
    assert text.index("reference / qwen3.5-2b") > text.index("reference (Qwen3.5")
    json.dumps(rep)     # JSON serialisable


def test_build_no_results(tmp_path):
    p = tmp_path / "empty.jsonl"
    p.write_text("\n")
    with pytest.raises(DataError, match="no results in"):
        report.build(p, RUBRIC, None)


# --- three labels (multi-class) ---------------------------------------------------

THREE = Rubric(name="three", labels=("a", "b", "c"), negative="c", verdict_key="V",
               formulations=("{text}", "{text}", "{text}"))


@pytest.mark.parametrize("votes, expected", [
    (["a", "a", "b"], "a"),
    (["b", "c", "b"], "b"),
    (["a", "b", "c"], "c"),          # no strict majority: the fallback
    (["a", "b", U], "c"),
    (["b", U, U], "c"),
    (["c", "c", "a"], "c"),
])
def test_majority_three_labels(votes, expected):
    assert majority(votes, ("a", "b", "c"), "c") == expected


def test_proportions_three_labels():
    by_id = {0: {1: "a", 2: "b", 3: "c"}, 1: {1: "a", 2: U, 3: "c"}}
    p = proportions(by_id, 3, THREE.labels)
    assert p[1] == {"a": 1.0, "b": 0.0, "c": 0.0, U: 0.0}
    assert p[2] == {"a": 0.0, "b": 0.5, "c": 0.0, U: 0.5}


def test_evaluate_and_format_three_labels():
    by_id = {
        0: {1: "a", 2: "a", 3: "a"},
        1: {1: "b", 2: "b", 3: "c"},
        2: {1: "c", 2: "c", 3: "c"},
        3: {1: "a", 2: "b", 3: "c"},
    }
    gold = {0: "a", 1: "b", 2: "c", 3: "a"}
    e = evaluate(by_id, THREE, gold)
    assert e["consistency"] == pytest.approx(0.5)
    # votes a, b, c, c -> recall a 1/2, b 1/1, c 1/1
    assert e["macro_recall"] == pytest.approx((0.5 + 1 + 1) / 3)
    assert e["n_scored"] == 4
    entry = {"engine": "x", "model_id": "m", **e}
    text = report.format_text({"results": [entry], "reference": []}, THREE)
    assert "formulation 1: a 0.5000  b 0.2500  c 0.2500  unk 0.0000" in text
    assert "majority vote: macro-recall" in text
