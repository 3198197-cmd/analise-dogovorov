"""Выгрузка реестра в Excel и в автономный HTML-файл."""
from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

WEB = Path(__file__).parent / "web" / "index.html"
FILL = {"expired": "F6D5D2", "expiring": "FBE6C5", "active": "D6EBDC", "future": "D9E4F3",
        "open": "D6EBDC", "terminated": "E3E7EA", "unknown": "ECECEC"}


def render_page(boot: dict) -> str:
    payload = json.dumps(boot, ensure_ascii=False).replace("<", "\\u003c")
    return WEB.read_text(encoding="utf-8").replace("/*BOOT*/null", payload, 1)


def to_html(registry: dict) -> bytes:
    return render_page({"registry": registry, "snapshot": True}).encode("utf-8")


def _d(s):
    return date.fromisoformat(s) if s else None


def to_xlsx(reg: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    def sheet(ws, heads, widths, rows, fills=None, fill_col=0):
        ws.append(heads)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0B5C6B")
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for n, row in enumerate(rows):
            ws.append(row)
            for c in ws[ws.max_row]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
                if c.data_type == "f":
                    c.data_type = "s"  # текст из чужого документа не должен стать формулой
                if isinstance(c.value, date):
                    c.number_format = "DD.MM.YYYY"
            if fills:
                ws.cell(ws.max_row, fill_col).fill = PatternFill("solid", fgColor=fills[n])
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    cs = reg["contracts"]
    ws = wb.active
    ws.title = "Реестр"
    sheet(ws, ["Контрагент", "Вид договора", "Номер", "Дата договора", "Начало", "Окончание по договору",
               "Окончание с учётом доп. соглашений", "Осталось дней", "Статус", "Основание срока", "Доп. соглашений",
               "Автопродление", "Замечания", "Примечание", "Файл"],
          [34, 24, 18, 13, 13, 16, 20, 11, 18, 26, 12, 14, 44, 30, 44],
          [[c["counterparty"], c["title"], c["number"], _d(c["date"]), _d(c["start"]), _d(c["base_end"]), _d(c["end"]),
            c["days"], reg["statuses"][c["status"]], c["source"], len(c["amendments"]),
            "да" if c["prolongation"] else "", "; ".join(c["warnings"]), c["note"], c["id"]] for c in cs],
          [FILL[c["status"]] for c in cs], 9)

    rows = [[c["counterparty"], c["number"], a] for c in cs for a in c["amendments"]]
    rows += [["Договор не найден", a["parent_number"], a] for a in reg["orphans"]]
    sheet(wb.create_sheet("Доп. соглашения"),
          ["Контрагент", "Договор", "Номер ДС", "Дата ДС", "Начало ДС", "Окончание ДС", "Влияние на срок договора",
           "Новый срок договора", "Замечания", "Файл"],
          [34, 18, 12, 13, 13, 22, 26, 18, 44, 44],
          [[p, n, a["number"], _d(a["date"]), _d(a["own_start"]),
            _d(a["own_end"]) or ("до окончания договора" if a["follows"] else None), a["effect"], _d(a["result_end"]),
            "; ".join(a["warnings"]), a["id"]] for p, n, a in rows])
    if reg["unread"]:
        sheet(wb.create_sheet("Не распознано"), ["Файл", "Причина"], [70, 60],
              [[u["id"], u["reason"]] for u in reg["unread"]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
