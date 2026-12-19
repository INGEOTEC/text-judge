"""Tables: read a CSV/TSV, describe its columns and turn it into records.

A social scientist has a spreadsheet with many columns. ``Table`` holds it,
``records_from_table`` picks the text (and optionally id and gold) columns, and
``describe`` summarises the columns without ever returning a cell.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

from text_judge import data
from text_judge.data import DataError

CSV_SUFFIXES = (".csv", ".tsv", ".txt")
EXCEL_SUFFIXES = (".xlsx", ".xlsm")
_SNIFF_BYTES = 64 * 1024


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[dict[str, str], ...]   # every row has every column; missing cells are ""
    source: str                        # the path, for messages


def is_table(path) -> bool:
    """True for the CSV/TSV and Excel suffixes (compared in lower case)."""
    return Path(str(path)).suffix.lower() in CSV_SUFFIXES + EXCEL_SUFFIXES


def _decode(raw: bytes) -> str:
    """UTF-8 (BOM allowed), else cp1252 (Excel on Windows), else latin-1."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")   # always decodes


def _delimiter(path: Path, text: str) -> str:
    if path.suffix.lower() == ".tsv":
        return "\t"
    try:
        return csv.Sniffer().sniff(text[:_SNIFF_BYTES], delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def read_csv(path) -> Table:
    """Read a CSV/TSV file; the first non-empty row is the header."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise DataError(f"could not open {path}: {exc}") from exc
    text = _decode(raw)
    delimiter = _delimiter(path, text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    header = None
    rows: list[dict[str, str]] = []
    try:
        for row in reader:
            line = reader.line_num
            if header is None:
                if not any(cell.strip() for cell in row):
                    continue
                header = []
                for n, name in enumerate(row, start=1):
                    name = name.strip()
                    if not name:
                        name = f"column_{n}"
                    if name in header:
                        raise DataError(f"{path}: duplicated column name {name!r}")
                    header.append(name)
                continue
            if not any(cell.strip() for cell in row):
                continue
            if len(row) > len(header):
                if any(cell.strip() for cell in row[len(header):]):
                    raise DataError(
                        f"{path}, line {line}: {len(row)} cells but the header "
                        f"has {len(header)} columns")
                row = row[:len(header)]
            row = list(row) + [""] * (len(header) - len(row))
            rows.append(dict(zip(header, row)))
    except csv.Error as exc:
        raise DataError(f"{path}: not a valid CSV ({exc})") from exc
    if not rows:
        raise DataError(f"{path}: no rows")
    return Table(columns=tuple(header), rows=tuple(rows), source=str(path))


def read_table(path, sheet: str | None = None) -> Table:
    """Read a table, dispatching on the file suffix (``sheet`` is for Excel only)."""
    suffix = Path(str(path)).suffix.lower()
    if sheet is not None and suffix not in EXCEL_SUFFIXES:
        raise DataError("--sheet applies to Excel files only")
    if suffix in CSV_SUFFIXES:
        return read_csv(path)
    if suffix in EXCEL_SUFFIXES:
        from text_judge import xlsx   # imported here: xlsx needs Table from this module
        return xlsx.read_xlsx(path, sheet)
    if suffix in (".xls", ".ods"):
        raise DataError(f"cannot read {path}: save it as .xlsx or CSV")
    raise DataError(f"cannot read {path}: unsupported file type; supported suffixes: "
                    f"{', '.join(CSV_SUFFIXES + EXCEL_SUFFIXES)}")


def row_ids(table: Table, id_column: str | None = None) -> list:
    """One id per row: the stripped cells of ``id_column``, else 1-based row numbers."""
    if id_column is None:
        return list(range(1, len(table.rows) + 1))
    _need_column(table, id_column)
    ids, seen = [], set()
    for n, row in enumerate(table.rows, start=1):
        ident = row[id_column].strip()
        if not ident:
            raise DataError(f"{table.source}: row {n} has an empty {id_column!r}")
        if ident in seen:
            raise DataError(f"{table.source}: row {n} repeats the id {ident!r} "
                            f"in column {id_column!r}")
        seen.add(ident)
        ids.append(ident)
    return ids


def _need_column(table: Table, name: str) -> None:
    if name not in table.columns:
        raise DataError(f"no column {name!r} in {table.source}; "
                        f"columns: {', '.join(table.columns)}")


def records_from_table(table: Table, text_column: str | None = None,
                       id_column: str | None = None,
                       gold_column: str | None = None) -> list[dict]:
    """``{"id", "text"[, "gold"]}`` per row; rows with an empty text are skipped.

    Ids are taken over all rows first, so skipping a row never renumbers the rest.
    """
    if text_column is None:
        if "text" not in table.columns:
            raise DataError("choose the column with the texts with --text-column; "
                            f"columns: {', '.join(table.columns)}")
        text_column = "text"
    _need_column(table, text_column)
    if gold_column is not None:
        _need_column(table, gold_column)
    ids = row_ids(table, id_column)
    records = []
    for ident, row in zip(ids, table.rows):
        text = row[text_column]
        if not text.strip():
            continue
        rec = {"id": ident, "text": text}
        if gold_column is not None and row[gold_column].strip():
            rec["gold"] = row[gold_column].strip()
        records.append(rec)
    return records


def read_records(path, text_column: str | None = None, id_column: str | None = None,
                 gold_column: str | None = None, sheet: str | None = None) -> list[dict]:
    """Records from a table file, or from JSON lines when it is not a table."""
    if is_table(path):
        return records_from_table(read_table(path, sheet), text_column, id_column,
                                  gold_column)
    if text_column or id_column or gold_column or sheet:
        raise DataError("--text-column/--id-column/--gold-column/--sheet apply to CSV "
                        "and Excel files only")
    return data.read_jsonl_input(path)


def describe(table: Table) -> list[dict]:
    """Per column: ``name, non_empty, mean_length, max_length, distinct``.

    Computed over the stripped cells. It never returns a cell value.
    """
    out = []
    for name in table.columns:
        cells = [row[name].strip() for row in table.rows]
        filled = [c for c in cells if c]
        lengths = [len(c) for c in filled]
        out.append({
            "name": name,
            "non_empty": len(filled),
            "mean_length": round(sum(lengths) / len(lengths), 1) if lengths else 0.0,
            "max_length": max(lengths) if lengths else 0,
            "distinct": len(set(filled)),
        })
    return out


def suggest_text_column(table: Table) -> str | None:
    """Among the columns filled in at least half the rows, the one with the longest cells."""
    best, best_mean = None, -1.0
    for info in describe(table):
        if info["non_empty"] * 2 < len(table.rows):
            continue
        if info["non_empty"] and info["mean_length"] > best_mean:
            best, best_mean = info["name"], info["mean_length"]
    return best
