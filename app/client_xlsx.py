"""Excel для заказчика: таблица «№ | Русский | перевод» из переведённого .po.

Каждая запись .po — строка таблицы (у множественных форм — по строке на форму).
Шапка закреплена, текст переносится, ширина столбцов подобрана для чтения.
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .languages import language_name
from .po_io import load_po, translatable_entries

SOURCE_TITLE = "Русский"


def rows_for_client(po_path: str | Path) -> list[tuple[str, str]]:
    rows = []
    for entry in translatable_entries(load_po(po_path)):
        if entry.msgid_plural:
            for k in sorted(entry.msgstr_plural, key=int) or [0]:
                rows.append((entry.msgid if int(k) == 0 else entry.msgid_plural,
                             entry.msgstr_plural.get(k, "")))
        else:
            rows.append((entry.msgid, entry.msgstr))
    return rows


def export_client_xlsx(po_path: str | Path, lang: str, out_path: str | Path) -> int:
    """Записывает Excel и возвращает число строк."""
    rows = rows_for_client(po_path)
    wb = Workbook()
    ws = wb.active
    ws.title = "Перевод"
    ws.append(["№", SOURCE_TITLE, language_name(lang)])
    head_fill = PatternFill("solid", fgColor="E3ECE6")
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = head_fill
        cell.alignment = Alignment(vertical="center")
    wrap = Alignment(wrap_text=True, vertical="top")
    for n, (source, translation) in enumerate(rows, 1):
        ws.append([n, source, translation])
        r = ws.max_row
        ws.cell(r, 1).alignment = Alignment(vertical="top")
        for col, value in ((2, source), (3, translation)):
            cell = ws.cell(r, col)
            cell.value = value          # текст вроде «=Сумма» — не формула
            cell.data_type = "s"
            cell.alignment = wrap
    for col, width in ((1, 7), (2, 60), (3, 60)):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:C{ws.max_row}"
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out_path))
    return len(rows)
