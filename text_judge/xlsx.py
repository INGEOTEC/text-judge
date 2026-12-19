"""Read Excel ``.xlsx``/``.xlsm`` workbooks with the standard library only.

A workbook is a zip archive of XML files. Elements are matched by local name
(the ``{namespace}`` is stripped) so transitional and strict OOXML both work.
Formulas give their cached value, dates stay Excel serial numbers, and any
member with a DTD is refused (entity-expansion guard).
"""
from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile

from text_judge.data import DataError
from text_judge.table import Table

MAX_MEMBER_BYTES = 200 * 1024 * 1024
_WORKBOOK = "xl/workbook.xml"
_RELS = "xl/_rels/workbook.xml.rels"
_SHARED = "xl/sharedStrings.xml"
_CELL_REF = re.compile(r"([A-Za-z]+)(\d*)")


def _local(tag) -> str:
    """The tag or attribute name without its ``{namespace}``."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _attr(element, name: str):
    """The attribute whose local name is ``name`` (or None)."""
    for key, value in element.attrib.items():
        if _local(key) == name:
            return value
    return None


def _children(element, name: str):
    return [c for c in element if _local(c.tag) == name]


def _open(path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise DataError(f"{path}: not a valid .xlsx file") from None
    except OSError as exc:
        raise DataError(f"could not open {path}: {exc}") from exc


def _xml(zf: zipfile.ZipFile, path, name: str, required: bool = True):
    """Parse one member; ``None`` when an optional member is absent."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        if required:
            raise DataError(f"{path}: not a valid .xlsx file (no {name})") from None
        return None
    if info.file_size > MAX_MEMBER_BYTES:
        raise DataError(f"{path}: {name} is too large (over 200 MB)")
    try:
        raw = zf.read(info)
    except (zipfile.BadZipFile, OSError, RuntimeError, EOFError, zipfile.LargeZipFile) as exc:
        raise DataError(f"{path}: cannot read {name} ({exc})") from exc
    if b"<!DOCTYPE" in raw:
        raise DataError(f"{path}: {name} has a DTD, which a valid workbook never needs")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise DataError(f"{path}: {name} is not valid XML ({exc})") from exc


def _sheets(zf: zipfile.ZipFile, path) -> list[tuple[str, str]]:
    """``[(sheet name, member name)]`` in workbook order."""
    workbook = _xml(zf, path, _WORKBOOK)
    rels = _xml(zf, path, _RELS)
    targets = {}
    for rel in rels.iter():
        if _local(rel.tag) == "Relationship":
            targets[rel.get("Id")] = rel.get("Target") or ""
    out = []
    for element in workbook.iter():
        if _local(element.tag) != "sheet":
            continue
        name, rid = element.get("name"), _attr(element, "id")
        target = targets.get(rid)
        if name is None or target is None:
            raise DataError(f"{path}: sheet {name!r} has no part in the workbook")
        member = (target.lstrip("/") if target.startswith("/")
                  else posixpath.normpath(posixpath.join("xl", target)))
        out.append((name, member))
    if not out:
        raise DataError(f"{path}: the workbook has no sheets")
    return out


def sheet_names(path) -> list[str]:
    """The sheet names of a workbook, in order."""
    with _open(path) as zf:
        return [name for name, _ in _sheets(zf, path)]


def _text(element) -> str:
    """The text of every ``t`` descendant, except phonetic hints (``rPh``)."""
    parts: list[str] = []

    def walk(node):
        for child in node:
            tag = _local(child.tag)
            if tag == "rPh":
                continue
            if tag == "t":
                parts.append(child.text or "")
            else:
                walk(child)

    walk(element)
    return "".join(parts)


def _shared_strings(zf: zipfile.ZipFile, path) -> list[str]:
    root = _xml(zf, path, _SHARED, required=False)
    if root is None:
        return []
    return [_text(si) for si in root if _local(si.tag) == "si"]


def _number(v: str) -> str:
    try:
        x = float(v)
    except ValueError:
        return v
    if x.is_integer() and abs(x) < 1e15:   # False for inf and nan
        return str(int(x))
    return v


def _column_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _cell_value(cell, shared: list[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        for child in cell:
            if _local(child.tag) == "is":
                return _text(child)
        return ""
    v = ""
    for child in cell:
        if _local(child.tag) == "v":
            v = child.text or ""
    if v == "":
        return ""
    if kind == "s":
        try:
            return shared[int(v)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if v.strip() == "1" else "FALSE"
    if kind in ("str", "e"):
        return v
    return _number(v.strip())


def _grid(sheet, shared: list[str]) -> list[list[str]]:
    """The sheet as rows of cells, ordered by row, with empty rows dropped."""
    by_row: dict[int, dict[int, str]] = {}
    last_row = -1
    for data in sheet.iter():
        if _local(data.tag) != "sheetData":
            continue
        for row in data:
            if _local(row.tag) != "row":
                continue
            r = row.get("r")
            index = int(r) - 1 if r and r.isdigit() else last_row + 1
            last_row = index
            cells = by_row.setdefault(index, {})
            last_col = -1
            for cell in row:
                if _local(cell.tag) != "c":
                    continue
                match = _CELL_REF.fullmatch(cell.get("r") or "")
                col = _column_index(match.group(1)) if match and match.group(1) else last_col + 1
                last_col = col
                cells[col] = _cell_value(cell, shared)
    rows = []
    for index in sorted(by_row):
        cells = by_row[index]
        if any(v.strip() for v in cells.values()):
            rows.append(cells)
    width = 1 + max((c for cells in rows for c, v in cells.items() if v.strip()), default=-1)
    return [[cells.get(c, "") for c in range(width)] for cells in rows]


def read_xlsx(path, sheet: str | None = None) -> Table:
    """The first sheet (or the one called ``sheet``) as a ``Table``."""
    with _open(path) as zf:
        sheets = _sheets(zf, path)
        names = [name for name, _ in sheets]
        if sheet is None:
            member = sheets[0][1]
        elif sheet in names:
            member = sheets[names.index(sheet)][1]
        else:
            raise DataError(f"no sheet {sheet!r} in {path}; sheets: {', '.join(names)}")
        shared = _shared_strings(zf, path)
        root = _xml(zf, path, member)
        grid = _grid(root, shared)
    if not grid:
        raise DataError(f"{path}: no rows")
    header: list[str] = []
    for n, name in enumerate(grid[0], start=1):
        name = name.strip() or f"column_{n}"
        if name in header:
            raise DataError(f"{path}: duplicated column name {name!r}")
        header.append(name)
    rows = [dict(zip(header, row)) for row in grid[1:]]
    if not rows:
        raise DataError(f"{path}: no rows")
    return Table(columns=tuple(header), rows=tuple(rows), source=str(path))
