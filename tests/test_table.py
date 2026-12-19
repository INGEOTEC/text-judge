import json

import pytest

from text_judge import table
from text_judge.data import DataError
from text_judge.table import Table


def write(path, content, encoding="utf-8"):
    path.write_bytes(content.encode(encoding) if isinstance(content, str) else content)
    return path


# --- encodings --------------------------------------------------------------

def test_utf8_bom(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv", "﻿id,texto\n1,canción\n"))
    assert t.columns == ("id", "texto")
    assert t.rows[0]["texto"] == "canción"


def test_cp1252_and_latin1(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv", "id,texto\n1,canción “x”\n", "cp1252"))
    assert t.rows[0]["texto"] == "canción “x”"
    # 0x81 is undefined in cp1252, so only latin-1 decodes it
    t = table.read_csv(write(tmp_path / "b.csv", b"id,texto\n1,caf\xe9 \x81\n"))
    assert t.rows[0]["texto"] == "café \x81"


# --- delimiters -------------------------------------------------------------

@pytest.mark.parametrize("name, delim", [("a.csv", ","), ("a.csv", ";"), ("a.csv", "\t"),
                                         ("a.tsv", "\t"), ("a.txt", "|")])
def test_delimiters(tmp_path, name, delim):
    content = "\n".join(delim.join(r) for r in
                        [["id", "texto", "codigo"], ["1", "uno dos", "a"],
                         ["2", "tres cuatro", "b"]]) + "\n"
    t = table.read_csv(write(tmp_path / name, content))
    assert t.columns == ("id", "texto", "codigo")
    assert t.rows[1]["texto"] == "tres cuatro"


def test_tsv_with_commas_in_cells(tmp_path):
    t = table.read_csv(write(tmp_path / "a.tsv", "id\ttexto\n1\thola, mundo, si\n"))
    assert t.columns == ("id", "texto") and t.rows[0]["texto"] == "hola, mundo, si"


def test_sniffer_falls_back_to_comma(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv", "texto\nhola\nadios\n"))
    assert t.columns == ("texto",) and len(t.rows) == 2


def test_quoted_newlines(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv",
                             'id,texto\n1,"line one\nline two, with comma"\n2,plain\n'))
    assert t.rows[0]["texto"] == "line one\nline two, with comma"
    assert t.rows[1]["id"] == "2"


# --- header and rows --------------------------------------------------------

def test_duplicate_header(tmp_path):
    with pytest.raises(DataError, match="duplicated column name 'a'"):
        table.read_csv(write(tmp_path / "a.csv", "a,b,a\n1,2,3\n"))


def test_empty_header_name_and_leading_blank_lines(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv", "\n,,\nid,,texto\n1,x,y\n"))
    assert t.columns == ("id", "column_2", "texto")


def test_short_rows_padded_and_blank_rows_skipped(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv", "a,b,c\n1,2\n,,\n4,5,6\n"))
    assert [r["c"] for r in t.rows] == ["", "6"]
    assert len(t.rows) == 2


def test_long_rows(tmp_path):
    t = table.read_csv(write(tmp_path / "a.csv", "a,b\n1,2,\n3,4,,\n"))
    assert len(t.rows) == 2 and set(t.rows[0]) == {"a", "b"}
    with pytest.raises(DataError, match="line 3"):
        table.read_csv(write(tmp_path / "b.csv", "a,b\n1,2\n3,4,5\n"))


def test_no_rows(tmp_path):
    with pytest.raises(DataError, match="no rows"):
        table.read_csv(write(tmp_path / "a.csv", "a,b\n"))
    with pytest.raises(DataError, match="no rows"):
        table.read_csv(write(tmp_path / "b.csv", ""))


def test_missing_file(tmp_path):
    with pytest.raises(DataError, match="could not open"):
        table.read_csv(tmp_path / "nope.csv")


def test_read_table_dispatch(tmp_path):
    assert table.is_table("A.CSV") and table.is_table("x.xlsx") and table.is_table("x.XLSM")
    assert not table.is_table("x.jsonl")
    with pytest.raises(DataError, match="could not open"):
        table.read_table(tmp_path / "x.xlsx")
    with pytest.raises(DataError, match="--sheet applies to Excel files only"):
        table.read_table(write(tmp_path / "a.csv", "a\n1\n"), sheet="Hoja1")
    with pytest.raises(DataError, match="save it as .xlsx or CSV"):
        table.read_table("x.xls")
    with pytest.raises(DataError, match="supported suffixes"):
        table.read_table("x.json")


# --- ids and records --------------------------------------------------------

def make(rows, columns=("id", "texto", "codigo")):
    return Table(tuple(columns), tuple(dict(zip(columns, r)) for r in rows), "t.csv")


def test_row_ids():
    t = make([("007", "a", "x"), ("008", "b", "y")])
    assert table.row_ids(t) == [1, 2]
    assert table.row_ids(t, "id") == ["007", "008"]
    with pytest.raises(DataError, match="no column 'zz'.*columns: id, texto, codigo"):
        table.row_ids(t, "zz")


def test_row_ids_duplicate_and_empty():
    with pytest.raises(DataError, match="row 2 repeats the id 'a'"):
        table.row_ids(make([("a", "x", ""), ("a", "y", "")]), "id")
    with pytest.raises(DataError, match="row 2 has an empty 'id'"):
        table.row_ids(make([("a", "x", ""), (" ", "y", "")]), "id")


def test_records_skip_empty_texts_without_renumbering():
    t = make([("a", "uno", "x"), ("b", "  ", "y"), ("c", "tres", "")])
    recs = table.records_from_table(t, "texto", gold_column="codigo")
    assert recs == [{"id": 1, "text": "uno", "gold": "x"}, {"id": 3, "text": "tres"}]
    recs = table.records_from_table(t, "texto", id_column="id")
    assert [r["id"] for r in recs] == ["a", "c"]


def test_records_default_text_column_and_errors():
    t = make([("a", "uno", "x")], columns=("id", "text", "codigo"))
    assert table.records_from_table(t)[0]["text"] == "uno"
    t = make([("a", "uno", "x")])
    with pytest.raises(DataError, match="--text-column; columns: id, texto, codigo"):
        table.records_from_table(t)
    with pytest.raises(DataError, match="no column 'nada'"):
        table.records_from_table(t, "nada")
    with pytest.raises(DataError, match="no column 'nada'"):
        table.records_from_table(t, "texto", gold_column="nada")


def test_read_records(tmp_path):
    jsonl = write(tmp_path / "a.jsonl", json.dumps({"id": 1, "text": "hola"}) + "\n")
    assert table.read_records(jsonl) == [{"id": 1, "text": "hola"}]
    with pytest.raises(DataError, match="apply to CSV and Excel files only"):
        table.read_records(jsonl, text_column="text")
    with pytest.raises(DataError, match="apply to CSV and Excel files only"):
        table.read_records(jsonl, gold_column="g")
    csvf = write(tmp_path / "a.csv", "folio,resp\n9,hola\n")
    assert table.read_records(csvf, "resp", "folio") == [{"id": "9", "text": "hola"}]


# --- describe ---------------------------------------------------------------

def test_describe_has_no_cell_values():
    t = make([("1", "SECRETO-uno largo largo", "a"), ("2", "SECRETO-dos", "a"),
              ("3", "", "b")])
    info = table.describe(t)
    assert [c["name"] for c in info] == ["id", "texto", "codigo"]
    texto = info[1]
    assert texto["non_empty"] == 2 and texto["max_length"] == 23 and texto["distinct"] == 2
    assert info[2]["distinct"] == 2
    assert "SECRETO" not in json.dumps(info)


def test_suggest_text_column():
    t = make([("1", "una frase larga de ejemplo", "a"), ("2", "otra frase larga", "b")])
    assert table.suggest_text_column(t) == "texto"
    # a long column filled in less than half of the rows is not chosen
    t = make([("1", "x", "una frase larguisima que casi nadie respondio"),
              ("2", "y", ""), ("3", "z", "")])
    assert table.suggest_text_column(t) in {"id", "texto"}
    assert table.suggest_text_column(make([("", "", "")])) is None


def test_read_table_xlsx_and_sheet(tmp_path):
    from tests.test_xlsx import make_xlsx
    path = make_xlsx(tmp_path / "a.xlsx", {"Hoja1": [["a"], ["uno"]],
                                           "Hoja2": [["b"], ["dos"]]})
    assert table.read_table(path).columns == ("a",)
    assert table.read_table(path, "Hoja2").rows[0]["b"] == "dos"
    assert table.read_records(path, "a") == [{"id": 1, "text": "uno"}]
    with pytest.raises(DataError, match="--sheet apply"):
        table.read_records(write(tmp_path / "a.jsonl", "{}"), sheet="Hoja1")
