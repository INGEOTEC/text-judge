import csv

import pytest

from text_judge import export
from text_judge.data import DataError
from text_judge.rubric import Rubric
from text_judge.table import Table

RUBRIC = Rubric("r", ("a", "b"), "b", "V", ("{text}", "{text}", "{text}"))
RUBRIC3 = Rubric("r3", ("a", "b", "c"), "c", "V", ("{text}", "{text}", "{text}"))


def test_vote_summary_complete():
    s = export.vote_summary({1: "a", 2: "a", 3: "b"}, RUBRIC)
    assert s == {"label": "a", "agree": "0", "votes": "a:2|b:1", "top": 2}
    s = export.vote_summary({1: "b", 2: "b", 3: "b"}, RUBRIC)
    assert s == {"label": "b", "agree": "1", "votes": "b:3", "top": 3}


def test_vote_summary_unk():
    s = export.vote_summary({1: "unk", 2: "unk", 3: "unk"}, RUBRIC)
    assert s["agree"] == "1" and s["label"] == "b" and s["votes"] == "unk:3"
    s = export.vote_summary({1: "unk", 2: "a", 3: "b"}, RUBRIC)
    assert s["votes"] == "a:1|b:1|unk:1" and s["label"] == "b" and s["agree"] == "0"


def test_vote_summary_incomplete():
    s = export.vote_summary({1: "a", 3: "b"}, RUBRIC)
    assert s == {"label": "", "agree": "", "votes": "a:1|b:1", "top": 1}
    assert export.vote_summary({}, RUBRIC) == {"label": "", "agree": "", "votes": "", "top": 0}


def test_vote_summary_three_labels():
    s = export.vote_summary({1: "c", 2: "b", 3: "b"}, RUBRIC3)
    assert s == {"label": "b", "agree": "0", "votes": "b:2|c:1", "top": 2}
    # a three-way tie: no majority, the negative label; ties follow rubric.labels
    s = export.vote_summary({1: "c", 2: "b", 3: "a"}, RUBRIC3)
    assert s["label"] == "c" and s["votes"] == "a:1|b:1|c:1" and s["top"] == 1


def make_table(columns=("folio", "texto")):
    rows = [dict(zip(columns, ("x1", "uno, \"con\" coma"))),
            dict(zip(columns, ("x2", "dos"))),
            dict(zip(columns, ("x3", "tres")))]
    return Table(tuple(columns), tuple(rows), "in.csv")


def test_export_table_missing_results():
    t = make_table()
    labels = {1: {1: "a", 2: "a", 3: "b"}, 3: {1: "b", 3: "b"}}
    columns, rows = export.export_table(t, [1, 2, 3], labels, RUBRIC)
    assert columns == ["folio", "texto", "tj_id", "tj_label", "tj_agree", "tj_votes",
                       "tj_label_1", "tj_label_2", "tj_label_3"]
    assert rows[0]["tj_label"] == "a" and rows[0]["tj_votes"] == "a:2|b:1"
    assert rows[0]["tj_label_3"] == "b" and rows[0]["texto"] == 'uno, "con" coma'
    assert rows[1]["tj_id"] == "2" and rows[1]["tj_label"] == "" and rows[1]["tj_label_1"] == ""
    assert rows[2]["tj_label"] == "" and rows[2]["tj_votes"] == "b:2"
    assert rows[2]["tj_label_2"] == ""


def test_export_table_collision():
    with pytest.raises(DataError, match="tj_label"):
        export.export_table(make_table(("tj_label", "texto")), [1, 2, 3], {}, RUBRIC)


def test_pick_model():
    one = {("claude", "m1"): {1: {1: "a"}}}
    assert export.pick_model(one) == {1: {1: "a"}}
    two = {("claude", "m1"): {1: {1: "a"}}, ("copilot", "m2"): {1: {1: "b"}}}
    with pytest.raises(DataError, match="claude / m1.*copilot / m2.*--model-id"):
        export.pick_model(two)
    assert export.pick_model(two, "m2") == {1: {1: "b"}}
    with pytest.raises(DataError, match="'zz'"):
        export.pick_model(two, "zz")


def test_write_csv_bom_and_atomic(tmp_path):
    columns, rows = ["a", "b"], [{"a": "é", "b": "x,y\nz"}]
    out = tmp_path / "sub" / "o.csv"
    export.write_csv(out, columns, rows)
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")
    with open(out, encoding="utf-8-sig", newline="") as fh:
        assert list(csv.DictReader(fh)) == rows
    export.write_csv(out, columns, rows, bom=False)
    assert not out.read_bytes().startswith(b"\xef\xbb\xbf")
    assert [p.name for p in out.parent.iterdir()] == ["o.csv"]


def test_write_csv_failure_leaves_nothing(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    with pytest.raises(ValueError):
        export.write_csv(d / "o.csv", ["a"], [{"zz": "1"}])
    assert list(d.iterdir()) == []


# --- explanations -----------------------------------------------------------------

import json  # noqa: E402


def write_results(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def result(i, f, label, explanation="missing", model_id="m-1", engine="claude"):
    d = {"id": i, "formulation": f, "label": label, "engine": engine,
         "model": "m", "model_id": model_id}
    if explanation != "missing":
        d["explanation"] = explanation
    return d


def test_load_explanations(tmp_path):
    path = tmp_path / "r.jsonl"
    write_results(path, [result(1, 1, "a", "porque"), result(1, 2, "a", None),
                         result(2, 1, "b", "otra")])
    assert export.load_explanations(path) == {1: {1: "porque", 2: None}, 2: {1: "otra"}}


def test_load_explanations_none_when_absent(tmp_path):
    path = tmp_path / "r.jsonl"
    write_results(path, [result(1, 1, "a")])
    assert export.load_explanations(path) == {}


def test_load_explanations_follows_the_model_rule(tmp_path):
    path = tmp_path / "r.jsonl"
    write_results(path, [result(1, 1, "a", "one", model_id="m-1"),
                         result(1, 1, "b", "two", model_id="m-2", engine="copilot")])
    with pytest.raises(DataError, match="--model-id"):
        export.load_explanations(path)
    assert export.load_explanations(path, "m-2") == {1: {1: "two"}}


def test_export_table_with_explanations():
    t = make_table()
    labels = {1: {1: "a", 2: "a", 3: "b"}}
    expl = {1: {1: "uno", 2: None, 3: "tres"}}
    columns, rows = export.export_table(t, [1, 2, 3], labels, RUBRIC, expl)
    assert columns[-6:] == ["tj_label_1", "tj_label_2", "tj_label_3",
                            "tj_explanation_1", "tj_explanation_2", "tj_explanation_3"]
    assert [rows[0][f"tj_explanation_{f}"] for f in (1, 2, 3)] == ["uno", "", "tres"]
    assert rows[1]["tj_explanation_1"] == ""


def test_export_table_without_explanations_is_unchanged():
    columns, _ = export.export_table(make_table(), [1, 2, 3], {}, RUBRIC, {})
    assert not any("explanation" in c for c in columns)


# --- review_rows ------------------------------------------------------------------

RUBRIC_ABC = Rubric("r3", ("a", "b", "c"), "c", "V", ("{text}", "{text}", "{text}"),
                    explanation_key="Why")


def recs(n):
    return [{"id": i, "text": f"texto {i}"} for i in range(1, n + 1)]


def labelled(*triples):
    return {i: dict(zip((1, 2, 3), t)) for i, t in enumerate(triples, start=1)}


def test_review_rows_order_and_exclusions():
    labels = labelled(
        ("a", "a", "b"),        # 1: top 2
        ("a", "b", "c"),        # 2: top 1, no unk
        ("a", "a", "a"),        # 3: agrees -> left out
        ("a", "unk", "b"),      # 4: top 1, one unk
        ("b", "a", "a"),        # 5: top 2
        ("unk", "unk", "a"),    # 6: top 2, two unk
        ("unk", "a", "b"),      # 7: top 1, one unk (after 4: input order)
    )
    labels[8] = {1: "a", 2: "b"}                  # incomplete -> left out
    columns, rows = export.review_rows(recs(9), labels, {}, RUBRIC_ABC)
    assert [r["tj_id"] for r in rows] == ["4", "7", "2", "6", "1", "5"]
    assert columns == ["tj_id", "text", "tj_votes", "tj_label", "tj_label_1", "tj_label_2",
                       "tj_label_3", "reviewer_label", "reviewer_note"]
    first = rows[2]                                 # id 2
    assert first["text"] == "texto 2" and first["tj_votes"] == "a:1|b:1|c:1"
    assert first["tj_label"] == "c" and first["tj_label_2"] == "b"
    assert all(r["reviewer_label"] == "" and r["reviewer_note"] == "" for r in rows)


def test_review_rows_with_explanations():
    labels = labelled(("a", "b", "b"))
    expl = {1: {1: "one", 2: None, 3: "three"}}
    columns, rows = export.review_rows(recs(1), labels, expl, RUBRIC_ABC)
    assert columns[-5:] == ["tj_explanation_1", "tj_explanation_2", "tj_explanation_3",
                            "reviewer_label", "reviewer_note"]
    assert [rows[0][f"tj_explanation_{f}"] for f in (1, 2, 3)] == ["one", "", "three"]


def test_review_rows_nothing_to_review():
    columns, rows = export.review_rows(recs(2), labelled(("a", "a", "a"), ("b", "b", "b")),
                                       {}, RUBRIC_ABC)
    assert rows == [] and columns[0] == "tj_id"
    assert export.review_rows([], {}, {}, RUBRIC_ABC)[1] == []


def test_review_rows_ignores_results_of_other_ids():
    labels = labelled(("a", "b", "c"))
    assert export.review_rows([{"id": 99, "text": "x"}], labels, {}, RUBRIC_ABC)[1] == []
