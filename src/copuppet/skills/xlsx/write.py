"""Building an Excel workbook inside the contained worker (#151 S5). A checked spec in (see copuppet/docwrite.py),
file bytes out. Text is always stored as text, even when it starts with = + - or @; a formula exists only where the
spec names one ({"formula": "=..."}), and the person saw each on the card. No macros, links, images, charts, data
connections or external references are ever written by this code."""
from __future__ import annotations

import base64
import io


def run(data: bytes, options: dict) -> dict:
    import json

    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    spec = json.loads(data.decode("utf-8"))
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sh in spec["sheets"]:
        ws = wb.create_sheet(sh["name"])
        for r, row in enumerate(sh["rows"], 1):
            for c, cell in enumerate(row, 1):
                if cell is None:
                    continue
                target = ws.cell(row=r, column=c)
                if isinstance(cell, dict):
                    target.value = cell["formula"]                  # data_type "f": the approved formula
                elif isinstance(cell, str):
                    target.value = cell
                    target.data_type = "s"                          # text stays text (CM-83)
                else:
                    target.value = cell
                if sh.get("header") and r == 1:
                    target.font = Font(bold=True)
        if sh.get("header"):
            ws.freeze_panes = "A2"
        for c, w in enumerate(sh.get("widths") or [], 1):
            ws.column_dimensions[get_column_letter(c)].width = float(w)
    wb.calculation.fullCalcOnLoad = True                            # Excel computes the formulas on open
    p = wb.properties
    p.creator = p.lastModifiedBy = ""
    p.title = spec.get("title", "")
    out = io.BytesIO()
    wb.save(out)
    return {"format": "xlsx", "file": base64.b64encode(out.getvalue()).decode("ascii")}
