import zipfile
from xml.sax.saxutils import escape

import pytest

from text_judge import xlsx
from text_judge.data import DataError

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
STRICT = "http://purl.oclc.org/ooxml/spreadsheetml/main"
STRICT_REL = "http://purl.oclc.org/ooxml/officeDocument/relationships"


def col_letters(i):
    s = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


def make_xlsx(path, sheets, *, refs=True, absolute=False, main=MAIN, rel=REL,
              shared_xml=None, extra=None):
    """Write a minimal workbook. Cells: str -> shared string, int/float -> number,
    bool -> boolean, ("inline", s), ("err", s), ("str", s), None -> missing."""
    shared: list[str] = []

    def shared_index(s):
        if s not in shared:
            shared.append(s)
        return shared.index(s)

    sheet_xml = []
    for rows in sheets.values():
        out = []
        for r, row in enumerate(rows, start=1):
            cells = []
            for c, value in enumerate(row):
                if value is None:
                    continue
                ref = f' r="{col_letters(c)}{r}"' if refs else ""
                if isinstance(value, bool):
                    cells.append(f'<c{ref} t="b"><v>{int(value)}</v></c>')
                elif isinstance(value, (int, float)):
                    cells.append(f"<c{ref}><v>{value}</v></c>")
                elif isinstance(value, tuple) and value[0] == "inline":
                    cells.append(f'<c{ref} t="inlineStr"><is><t>{escape(value[1])}</t></is></c>')
                elif isinstance(value, tuple):
                    cells.append(f'<c{ref} t="{value[0]}"><v>{escape(value[1])}</v></c>')
                else:
                    cells.append(f'<c{ref} t="s"><v>{shared_index(value)}</v></c>')
            row_ref = f' r="{r}"' if refs else ""
            out.append(f"<row{row_ref}>{''.join(cells)}</row>")
        sheet_xml.append(f'<worksheet xmlns="{main}"><sheetData>{"".join(out)}'
                         "</sheetData></worksheet>")
    names = list(sheets)
    workbook = (f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                + "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>'
                          for i, n in enumerate(names, start=1))
                + "</sheets></workbook>")
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="x" Target="'
                      f'{"/xl/" if absolute else ""}worksheets/sheet{i}.xml"/>'
                      for i in range(1, len(names) + 1))
            + "</Relationships>")
    if shared_xml is None:
        shared_xml = (f'<sst xmlns="{main}">'
                      + "".join(f"<si><t>{escape(s)}</t></si>" for s in shared) + "</sst>")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        if shared_xml:
            zf.writestr("xl/sharedStrings.xml", shared_xml)
        for i, body in enumerate(sheet_xml, start=1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", body)
        for name, body in (extra or {}).items():
            zf.writestr(name, body)
    return path


def test_basic_types(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"Hoja1": [
        ["folio", "respuesta", "n", "ok"],
        ["007", "hola, mundo", 3, True],
        ["008", ("inline", "en línea"), 3.5, False],
        ["009", ("str", "formula"), 3.0, ("err", "#N/A")],
    ]})
    t = xlsx.read_xlsx(path)
    assert t.columns == ("folio", "respuesta", "n", "ok")
    assert [r["folio"] for r in t.rows] == ["007", "008", "009"]
    assert [r["respuesta"] for r in t.rows] == ["hola, mundo", "en línea", "formula"]
    assert [r["n"] for r in t.rows] == ["3", "3.5", "3"]
    assert [r["ok"] for r in t.rows] == ["TRUE", "FALSE", "#N/A"]
    assert t.source == str(path)


def test_number_formats():
    assert xlsx._number("3") == "3" and xlsx._number("3.0") == "3"
    assert xlsx._number("3E0") == "3" and xlsx._number("3.5") == "3.5"
    assert xlsx._number("1E+20") == "1E+20" and xlsx._number("12345678901234567") == "12345678901234567"
    assert xlsx._number("inf") == "inf" and xlsx._number("abc") == "abc"


def test_rich_text_and_phonetic_hints_in_shared_strings(tmp_path):
    shared = (f'<sst xmlns="{MAIN}">'
              "<si><t>texto</t></si>"
              "<si><r><t>uno </t></r><r><rPr><b/></rPr><t>dos</t></r>"
              "<rPh sb=\"0\" eb=\"1\"><t>IGNORED</t></rPh></si></sst>")
    sheet = (f'<worksheet xmlns="{MAIN}"><sheetData>'
             '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'
             '<row r="2"><c r="A2" t="s"><v>1</v></c></row></sheetData></worksheet>')
    path = make_xlsx(tmp_path / "a.xlsx", {"S": []}, shared_xml=shared)
    # replace the sheet by the hand-written one
    with zipfile.ZipFile(path) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    members["xl/worksheets/sheet1.xml"] = sheet.encode()
    with zipfile.ZipFile(path, "w") as zf:
        for n, b in members.items():
            zf.writestr(n, b)
    t = xlsx.read_xlsx(path)
    assert t.rows[0]["texto"] == "uno dos"


def test_missing_cells_and_widths(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [
        ["a", None, "c"],
        ["x", None, "z"],
        [None, None, None],
        ["y"],
    ]})
    t = xlsx.read_xlsx(path)
    assert t.columns == ("a", "column_2", "c")
    assert t.rows[0] == {"a": "x", "column_2": "", "c": "z"}
    assert t.rows[1] == {"a": "y", "column_2": "", "c": ""}
    assert len(t.rows) == 2


def test_far_column_and_trailing_empty_cells(tmp_path):
    # a value in column AB (index 27); empty strings beyond the last value add no width
    row = ["a"] + [None] * 26 + ["b", ("inline", "")]
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [row, ["1"] + [None] * 26 + ["2"]]})
    t = xlsx.read_xlsx(path)
    assert len(t.columns) == 28 and t.columns[27] == "b"
    assert t.rows[0]["b"] == "2"


def test_rows_and_cells_without_refs(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a", "b"], ["1", "2"]]}, refs=False)
    t = xlsx.read_xlsx(path)
    assert t.columns == ("a", "b") and t.rows[0] == {"a": "1", "b": "2"}


def test_rows_out_of_order(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a"], ["1"], ["2"]]})
    with zipfile.ZipFile(path) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    body = members["xl/worksheets/sheet1.xml"].decode()
    r1, r2, r3 = [f"<row r=\"{i}\">" for i in (1, 2, 3)]
    body = body.replace(r2, "<row r=\"9\">").replace(r3, r2)   # rows 1, 9, 2 in file order
    members["xl/worksheets/sheet1.xml"] = body.encode()
    with zipfile.ZipFile(path, "w") as zf:
        for n, b in members.items():
            zf.writestr(n, b)
    t = xlsx.read_xlsx(path)
    assert [r["a"] for r in t.rows] == ["2", "1"]


def test_absolute_target(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a"], ["1"]]}, absolute=True)
    assert xlsx.read_xlsx(path).rows[0]["a"] == "1"


def test_no_shared_strings_member(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [[("inline", "a")], [5]]}, shared_xml="")
    t = xlsx.read_xlsx(path)
    assert t.columns == ("a",) and t.rows[0]["a"] == "5"


def test_sheets(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {
        "Hoja1": [["a"], ["uno"]], "Hoja2": [["b"], ["dos"]]})
    assert xlsx.sheet_names(path) == ["Hoja1", "Hoja2"]
    assert xlsx.read_xlsx(path).columns == ("a",)
    assert xlsx.read_xlsx(path, "Hoja2").rows[0]["b"] == "dos"
    with pytest.raises(DataError, match="no sheet 'Hoja3'.*sheets: Hoja1, Hoja2"):
        xlsx.read_xlsx(path, "Hoja3")


def test_strict_namespace(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a"], ["1"]]},
                     main=STRICT, rel=STRICT_REL)
    assert xlsx.read_xlsx(path).rows[0]["a"] == "1"


def test_duplicate_header_and_empty_sheet(tmp_path):
    with pytest.raises(DataError, match="duplicated column name 'a'"):
        xlsx.read_xlsx(make_xlsx(tmp_path / "a.xlsx", {"S": [["a", "a"], ["1", "2"]]}))
    with pytest.raises(DataError, match="no rows"):
        xlsx.read_xlsx(make_xlsx(tmp_path / "b.xlsx", {"S": []}))
    with pytest.raises(DataError, match="no rows"):
        xlsx.read_xlsx(make_xlsx(tmp_path / "c.xlsx", {"S": [["a", "b"]]}))


def test_not_a_zip(tmp_path):
    path = tmp_path / "a.xlsx"
    path.write_text("just text")
    with pytest.raises(DataError, match="not a valid .xlsx file"):
        xlsx.read_xlsx(path)
    with pytest.raises(DataError, match="not a valid .xlsx file"):
        xlsx.sheet_names(path)
    with pytest.raises(DataError, match="could not open"):
        xlsx.read_xlsx(tmp_path / "missing.xlsx")


def test_zip_without_workbook(tmp_path):
    path = tmp_path / "a.xlsx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("hello.txt", "x")
    with pytest.raises(DataError, match="not a valid .xlsx file"):
        xlsx.read_xlsx(path)


def test_doctype_is_refused(tmp_path):
    bomb = ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa">]>'
            f'<sst xmlns="{MAIN}"><si><t>&a;</t></si></sst>')
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a"], ["1"]]}, shared_xml=bomb)
    with pytest.raises(DataError, match="DTD"):
        xlsx.read_xlsx(path)


def test_oversized_member_is_refused(tmp_path, monkeypatch):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a"], ["1"]]})
    monkeypatch.setattr(xlsx, "MAX_MEMBER_BYTES", 10)
    with pytest.raises(DataError, match="too large"):
        xlsx.read_xlsx(path)


def test_broken_xml(tmp_path):
    path = make_xlsx(tmp_path / "a.xlsx", {"S": [["a"], ["1"]]}, shared_xml="<sst><si>")
    with pytest.raises(DataError, match="not valid XML"):
        xlsx.read_xlsx(path)
