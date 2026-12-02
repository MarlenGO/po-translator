"""Общие помощники для тестов, в том числе имитация перевода Яндексом."""
from __future__ import annotations

import random
import re
import sys
from pathlib import Path

import pytest
from docx import Document

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = Path(__file__).resolve().parent / "data"
SAMPLE = ROOT / "samples" / "elma_sample.po"

# Всё, что переводчик обязан оставить как есть: переменные ELMA, DateTime(...),
# HTML-теги, плейсхолдеры printf/python.
_PROTECTED = re.compile(
    r"\{DateTime\([^)]*\)\}|\{\$[^}]*\}|\{[^{}]*\}|<[^>]+>|%\([^)]+\)[sd]|%[sd]"
)


def fake_translate(text: str, lang: str = "en") -> str:
    """«Переводит» кириллические слова, не трогая переменные и теги.

    Слово «Проверка» → «EN_Проверка». Так легко проверить, что перевод
    попал именно в ту запись, и что переменные остались нетронутыми.
    """
    prefix = lang.upper() + "_"
    parts, last = [], 0
    for m in _PROTECTED.finditer(text):
        parts.append(re.sub(r"[А-Яа-яЁё]+", lambda w: prefix + w.group(0), text[last:m.start()]))
        parts.append(m.group(0))
        last = m.end()
    parts.append(re.sub(r"[А-Яа-яЁё]+", lambda w: prefix + w.group(0), text[last:]))
    return "".join(parts)


def translate_docx(src: Path, dst: Path, *, lang: str = "en", shuffle: bool = False,
                   split_paragraphs: bool = False, translate_header: bool = True,
                   edit=None, seed: int = 1) -> None:
    """Имитирует Яндекс Переводчик: переводит столбец «Текст» в .docx.

    shuffle          — перемешать строки таблицы (сопоставление должно идти по №);
    split_paragraphs — разрывы строк превратить в отдельные абзацы;
    edit(number, text) -> text | None — ручная порча отдельных строк для тестов
    (None — удалить строку таблицы).
    """
    doc = Document(str(src))
    table = doc.tables[0]
    if translate_header:
        table.rows[0].cells[0].text = "No."
        table.rows[0].cells[1].text = "Text"
    tbl = table._tbl
    data_rows = list(table.rows)[1:]
    for row in data_rows:
        number = int(row.cells[0].text)
        cell = row.cells[1]
        original = "\n".join(p.text for p in cell.paragraphs)
        new = fake_translate(original, lang).strip()  # Яндекс теряет краевые пробелы
        if edit is not None:
            new = edit(number, new)
            if new is None:
                tbl.remove(row._tr)
                continue
        for p in cell.paragraphs[1:]:
            p._p.getparent().remove(p._p)
        para = cell.paragraphs[0]
        for r in list(para.runs):
            r._r.getparent().remove(r._r)
        if split_paragraphs and "\n" in new:
            lines = new.split("\n")
            para.add_run(lines[0])
            for line in lines[1:]:
                cell.add_paragraph(line)
        else:
            para.add_run(new)
    if shuffle:
        trs = [r._tr for r in list(table.rows)[1:]]
        for tr in trs:
            tbl.remove(tr)
        random.Random(seed).shuffle(trs)
        for tr in trs:
            tbl.append(tr)
    doc.save(str(dst))


def translate_xlsx(src: Path, dst: Path, *, lang: str = "en", shuffle: bool = False,
                   edit=None, seed: int = 1) -> None:
    """Имитирует перевод Excel-файла Яндексом (столбец B, шапка тоже переводится)."""
    from openpyxl import load_workbook
    wb = load_workbook(str(src))
    ws = wb.active
    ws["A1"], ws["B1"] = "No.", "Text"
    rows = []
    for number, text in ws.iter_rows(min_row=2, values_only=True):
        new = fake_translate(text, lang).strip()
        if edit is not None:
            new = edit(number, new)
            if new is None:
                continue
        rows.append((number, new))
    ws.delete_rows(2, ws.max_row)
    if shuffle:
        random.Random(seed).shuffle(rows)
    for number, text in rows:
        ws.append([number, text])
    wb.save(str(dst))


@pytest.fixture
def po_files():
    files = [DATA / "elma_like.po", DATA / "edge_cases.po"]
    if SAMPLE.exists():
        files.append(SAMPLE)
    return files
