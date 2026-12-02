"""Выгрузка для перевода в Excel и чтение переведённого Excel.

Excel надёжнее Word: Яндекс переводит каждую ячейку отдельно и не трогает
числовые ячейки, поэтому слова не «переезжают» из текста в столбец «№»
(в Word таблица переводится построчно, и такое случается).
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .word_io import DocxReadError, Row, Unit, parse_number


def export_xlsx(units: list[Unit], path: str | Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Перевод"
    ws.append(["№", "Текст"])
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E8EEFB")
    wrap = Alignment(wrap_text=True, vertical="top")
    for unit in units:
        ws.append([unit.number, unit.text])
        num_cell, text_cell = ws.cell(ws.max_row, 1), ws.cell(ws.max_row, 2)
        # Текст вроде «=Сумма» Excel иначе посчитает формулой.
        text_cell.value = unit.text
        text_cell.data_type = "s"
        text_cell.alignment = wrap
        num_cell.alignment = Alignment(vertical="top")
    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 100
    ws.freeze_panes = "A2"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    use_shared_strings(path)


# --------------------------------------------------------------------------- #
# Общая таблица строк (sharedStrings.xml)
# --------------------------------------------------------------------------- #
# openpyxl 3.1 пишет текст прямо в ячейки (t="inlineStr"), а настоящий Excel —
# в общую таблицу xl/sharedStrings.xml. Яндекс Переводчик переводит только эту
# таблицу: файл с inline-строками он возвращает без перевода. Поэтому после
# сохранения переделываем файл «как у Excel».

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_SST_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings"
_SST_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def use_shared_strings(path: str | Path) -> None:
    import zipfile

    from lxml import etree

    path = Path(path)
    with zipfile.ZipFile(path) as zin:
        items = [(info, zin.read(info.filename)) for info in zin.infolist()]
    names = {info.filename for info, _ in items}
    if "xl/sharedStrings.xml" in names:
        return

    strings: list[str] = []
    index: dict[str, int] = {}
    total = 0
    out_items = []
    for info, data in items:
        if info.filename.startswith("xl/worksheets/sheet") and info.filename.endswith(".xml"):
            root = etree.fromstring(data)
            for cell in root.iter(f"{{{_NS}}}c"):
                if cell.get("t") != "inlineStr":
                    continue
                text = "".join(t.text or "" for t in cell.iter(f"{{{_NS}}}t"))
                for child in list(cell):
                    cell.remove(child)
                if text not in index:
                    index[text] = len(strings)
                    strings.append(text)
                total += 1
                cell.set("t", "s")
                etree.SubElement(cell, f"{{{_NS}}}v").text = str(index[text])
            data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        elif info.filename == "[Content_Types].xml":
            root = etree.fromstring(data)
            etree.SubElement(root, f"{{{_CT_NS}}}Override",
                             PartName="/xl/sharedStrings.xml", ContentType=_SST_CT)
            data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        elif info.filename == "xl/_rels/workbook.xml.rels":
            root = etree.fromstring(data)
            ids = {rel.get("Id") for rel in root}
            n = len(ids) + 1
            while f"rId{n}" in ids:
                n += 1
            etree.SubElement(root, f"{{{_REL_NS}}}Relationship",
                             Id=f"rId{n}", Type=_SST_TYPE, Target="sharedStrings.xml")
            data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        out_items.append((info.filename, data))

    sst = etree.Element(f"{{{_NS}}}sst", nsmap={None: _NS}, count=str(total), uniqueCount=str(len(strings)))
    for text in strings:
        t = etree.SubElement(etree.SubElement(sst, f"{{{_NS}}}si"), f"{{{_NS}}}t")
        t.text = text
        if text != text.strip() or "\n" in text:
            t.set(_XML_SPACE, "preserve")
    out_items.append(("xl/sharedStrings.xml",
                      etree.tostring(sst, xml_declaration=True, encoding="UTF-8", standalone=True)))

    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in out_items:
            zout.writestr(name, data)
    tmp.replace(path)


def read_xlsx_rows(path: str | Path) -> list[Row]:
    try:
        wb = load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:  # битый/не тот файл
        raise DocxReadError(f"Не удалось открыть Excel-файл: {exc}") from exc
    rows: list[Row] = []
    position = 0
    try:
        for ws in wb.worksheets:
            first = True
            for values in ws.iter_rows(values_only=True):
                values = list(values) + [None, None]
                num_value, text_value = values[0], values[1]
                if num_value is None and text_value is None:
                    continue
                if isinstance(num_value, float) and num_value.is_integer():
                    num_value = int(num_value)
                number_raw = "" if num_value is None else str(num_value).strip()
                number, mixed = parse_number(number_raw)
                if first and number is None:   # шапка «№ | Текст» (возможно, переведённая)
                    first = False
                    continue
                first = False
                position += 1
                text = "" if text_value is None else str(text_value)
                rows.append(Row(position=position, number_raw=number_raw, number=number,
                                text=text.replace("\r\n", "\n").replace("_x000D_", ""),
                                mixed=mixed))
    finally:
        wb.close()
    if not rows:
        raise DocxReadError("В Excel-файле не найдено строк «№ | Текст».")
    return rows
