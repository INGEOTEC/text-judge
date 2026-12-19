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
