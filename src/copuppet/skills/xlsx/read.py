"""Reading an Excel workbook inside the contained worker (#151). Bytes in, passages out: one per non-empty row of each
visible sheet, cells joined with " | ", anchored to the row's range (Sales!A14:F14). Values are the last calculated
ones (formulas are not evaluated); hidden sheets are named, not read; charts and images are counted."""
from __future__ import annotations

import datetime as dt
import io

MAX_SHEETS = 50
MAX_ROWS = 50_000
MAX_CELLS = 200_000
CELL_TEXT = 2_000
EMPTY_RUN = 1_000
MAX_TEXT = 400_000


def col(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def show(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time() else v.isoformat(sep=" ", timespec="seconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    return " ".join(str(v).split())


def run(data: bytes, options: dict) -> dict:
    import openpyxl

    formulas_too = bool(options.get("formulas"))     # S5 read-back: formula text, and which cells hold formulas
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=not formulas_too, keep_links=False)
    passages, notes, hidden, formulas = [], [], [], []
    counts = {"sheets": len(wb.sheetnames), "hidden_sheets": 0, "clipped_cells": 0, "rows": 0}
    cells = chars = 0
    stop = ""
    for s, ws in enumerate(wb.worksheets):
        if s >= MAX_SHEETS:
            notes.append(f"stopped after {MAX_SHEETS} sheets")
            break
        if getattr(ws, "sheet_state", "visible") != "visible":
            hidden.append(ws.title)
            continue
        empty = 0
        for r, row in enumerate(ws.iter_rows(values_only=not formulas_too), start=1):
            if r > MAX_ROWS:
                notes.append(f"sheet {ws.title!r}: stopped after {MAX_ROWS} rows")
                break
            if formulas_too:
                for c, cell in enumerate(row, 1):
                    if getattr(cell, "data_type", "") == "f":
                        formulas.append({"cell": f"{ws.title}!{col(c)}{r}", "f": str(cell.value)})
                row = [getattr(cell, "value", None) for cell in row]
            vals = [show(v) for v in row]
            used = [i for i, v in enumerate(vals) if v]
            if not used:
                empty += 1
                if empty > EMPTY_RUN:
                    break                               # a dimension record may claim a million rows
                continue
            empty = 0
            a, b = used[0], used[-1]
            out = []
            for v in vals[a:b + 1]:
                if len(v) > CELL_TEXT:
                    v, counts["clipped_cells"] = v[:CELL_TEXT] + " [...]", counts["clipped_cells"] + 1
                out.append(v)
            text = " | ".join(out)
            passages.append({"anchor": f"{ws.title}!{col(a + 1)}{r}:{col(b + 1)}{r}", "text": text})
            counts["rows"] += 1
            cells += len(out)
            chars += len(text)
            if cells > MAX_CELLS:
                stop = f"stopped after {MAX_CELLS} cells, in sheet {ws.title!r}"
            elif chars > MAX_TEXT:
                stop = f"stopped after {MAX_TEXT} characters, in sheet {ws.title!r}"
            if stop:
                break
        if stop:
            notes.append(stop)
            break
    wb.close()
    counts["hidden_sheets"] = len(hidden)
    if hidden:
        notes.append("hidden sheets not read: " + ", ".join(repr(h) for h in hidden[:20]))
    out = {"format": "xlsx", "passages": passages, "counts": counts, "notes": notes}
    if formulas_too:
        out["formulas"] = formulas
    return out
