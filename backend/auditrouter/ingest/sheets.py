"""Spreadsheet introspection: per-sheet headers, per-column sums, JSON grids.

The index stage stores this metadata so the extraction LLM can name exact
sheets/columns/cells in its plan — and so the evidence viewer can render the
sheet with the summed cells highlighted.
"""
from __future__ import annotations

import io
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from ..money import fmt, parse_amount, signed_sum

MAX_GRID_ROWS = 500
MAX_GRID_COLS = 40


def sheets_meta(data: bytes) -> dict[str, Any]:
    """{"Sheet1": {"headers": {"A": "nurse", ...}, "col_sums": {"F": "123.00"}, "rows": 42}}"""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    meta: dict[str, Any] = {}
    try:
        for ws in wb.worksheets:
            headers: dict[str, str] = {}
            col_values: dict[str, list[Any]] = {}
            rows = 0
            for r_idx, row in enumerate(ws.iter_rows(max_row=2000, max_col=MAX_GRID_COLS), start=1):
                rows = r_idx
                # read-only mode yields EmptyCell without .column — derive the
                # letter from position (max_col pads rows to a fixed width)
                for c_idx, cell in enumerate(row, start=1):
                    letter = get_column_letter(c_idx)
                    if r_idx == 1:
                        if cell.value is not None:
                            headers[letter] = str(cell.value).strip()
                    else:
                        col_values.setdefault(letter, []).append(cell.value)
            col_sums = {}
            for letter, values in col_values.items():
                if any(parse_amount(v) is not None for v in values):
                    col_sums[letter] = fmt(signed_sum(values))
            meta[ws.title] = {"headers": headers, "col_sums": col_sums, "rows": max(0, rows - 1)}
    finally:
        wb.close()
    return meta


def grid(data: bytes, sheet: str | None = None) -> dict[str, Any]:
    """JSON grid for the evidence viewer split pane."""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        names = [ws.title for ws in wb.worksheets]
        target = sheet if sheet in names else names[0]
        ws = wb[target]
        out_rows: list[list[str]] = []
        for row in ws.iter_rows(max_row=MAX_GRID_ROWS, max_col=MAX_GRID_COLS):
            out_rows.append(["" if c.value is None else str(c.value) for c in row])
        return {"sheets": names, "sheet": target, "grid": out_rows, "merged": []}
    finally:
        wb.close()


def cell_values(data: bytes, sheet: str, cells: list[str]) -> list[Any]:
    """Fetch named cells (deterministic re-derivation path for slot amounts)."""
    wb = load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            return []
        ws = wb[sheet]
        return [ws[ref].value for ref in cells]
    finally:
        wb.close()


def column_cells(data: bytes, sheet: str, column_letter: str) -> list[str]:
    """All data-row cell refs in a column that parse as amounts."""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            return []
        ws = wb[sheet]
        refs: list[str] = []
        for r_idx, row in enumerate(ws.iter_rows(min_row=2, max_row=2000, max_col=MAX_GRID_COLS), start=2):
            for c_idx, cell in enumerate(row, start=1):
                if get_column_letter(c_idx) == column_letter and parse_amount(cell.value) is not None:
                    refs.append(f"{column_letter}{r_idx}")
        return refs
    finally:
        wb.close()


def find_header_column(meta_for_sheet: dict, names: list[str]) -> str | None:
    """Match a preset column name (case-insensitive) to a column letter."""
    headers: dict[str, str] = meta_for_sheet.get("headers", {})
    wanted = {n.strip().lower() for n in names}
    for letter, header in headers.items():
        if header.strip().lower() in wanted:
            return letter
    return None
