"""Конвертер .po ↔ Word для перевода в Яндекс Переводчике.

Схема:
1. build_units()     — уникальные исходные тексты .po → пронумерованные строки;
2. export_docx()     — таблица «№ | Текст» в .docx; рядом карта выгрузки (map.json);
3. read_docx_rows()  — читаем переведённый .docx;
4. analyze_import()  — отчёт: все ли номера на месте, нет ли пустых и дублей;
5. apply_translations() — собираем .po с заполненными msgstr.

Сопоставление идёт строго по номеру из столбца «№», а не по порядку строк.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import polib
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Cm, Pt

from .po_io import entry_key, nplurals, set_language_header, split_key, translatable_entries

MAP_VERSION = 1


# --------------------------------------------------------------------------- #
# Пробелы по краям
# --------------------------------------------------------------------------- #
# Яндекс и Word теряют пробелы и переносы в начале/конце ячейки, а в выгрузках
# ELMA365 их много («Регистрация документа »). Поэтому в Word отправляем текст
# без краевых пробелов, а при импорте возвращаем края из оригинала каждой записи.

def split_edges(text: str) -> tuple[str, str, str]:
    core = text.strip()
    if not core:
        return text, "", ""
    start = text.index(core)
    return text[:start], core, text[start + len(core):]


def with_source_edges(source: str, translation: str) -> str:
    lead, core, trail = split_edges(source)
    if not core:
        return source
    return lead + translation.strip() + trail


# --------------------------------------------------------------------------- #
# Строки выгрузки
# --------------------------------------------------------------------------- #

@dataclass
class Unit:
    number: int
    text: str                      # текст без краевых пробелов — он уходит в Word
    keys: list[dict] = field(default_factory=list)  # [{"key": ..., "field": "msgid"|"msgid_plural"}]


def _needs_translation(entry: polib.POEntry, targets: list[str],
                       existing: dict[str, dict[str, dict]]) -> bool:
    key = entry_key(entry)
    return any(key not in existing.get(lang, {}) for lang in targets)


def build_units(po: polib.POFile, *, targets: list[str] | None = None,
                existing: dict[str, dict[str, dict]] | None = None,
                only_untranslated: bool = False) -> list[Unit]:
    """Уникальные тексты для перевода.

    existing — уже имеющиеся переводы: язык → {ключ → перевод}.
    При only_untranslated выгружаются записи, у которых нет перевода хотя бы
    на один из целевых языков `targets`.
    """
    existing = existing or {}
    targets = targets or []
    units: list[Unit] = []
    by_text: dict[str, Unit] = {}
    for entry in translatable_entries(po):
        if only_untranslated and not _needs_translation(entry, targets, existing):
            continue
        fields = [("msgid", entry.msgid)]
        if entry.msgid_plural:
            fields.append(("msgid_plural", entry.msgid_plural))
        for field_name, source in fields:
            _, core, _ = split_edges(source)
            if not core:
                continue  # одни пробелы — переводить нечего
            unit = by_text.get(core)
            if unit is None:
                unit = Unit(number=len(units) + 1, text=core)
                units.append(unit)
                by_text[core] = unit
            unit.keys.append({"key": entry_key(entry), "field": field_name})
    return units


# --------------------------------------------------------------------------- #
# Экспорт в Word
# --------------------------------------------------------------------------- #

def export_docx(units: list[Unit], path: str | Path) -> None:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    section = doc.sections[0]
    section.left_margin = section.right_margin = Cm(1.5)

    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = table.rows[0].cells
    hdr[0].text = "№"
    hdr[1].text = "Текст"
    for cell in hdr:
        for run in cell.paragraphs[0].runs:
            run.bold = True

    for unit in units:
        cells = table.add_row().cells
        cells[0].text = str(unit.number)
        # Run.text сам превращает "\n" в разрыв строки (<w:br/>) внутри одного
        # абзаца, а "\t" — в табуляцию. Новый абзац не создаётся.
        cells[1].paragraphs[0].add_run(unit.text)

    widths = (Cm(1.6), Cm(16.4))
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = width
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def save_map(units: list[Unit], path: str | Path, *, source_name: str,
             targets: list[str], only_untranslated: bool) -> None:
    data = {
        "version": MAP_VERSION,
        "created": datetime.now().isoformat(timespec="seconds"),
        "source": source_name,
        "targets": targets,
        "only_untranslated": only_untranslated,
        "units": [{"n": u.number, "text": u.text, "keys": u.keys} for u in units],
    }
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load_map(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Чтение переведённого Word
# --------------------------------------------------------------------------- #

@dataclass
class Row:
    position: int          # порядковый номер строки в таблице (для сообщений)
    number_raw: str
    number: int | None
    text: str
    mixed: bool = False    # в столбце «№» кроме номера оказались слова


_NUM_RE = re.compile(r"^\s*№?\s*(\d+)\s*[.)]?\s*$")


def parse_number(raw: str) -> tuple[int | None, bool]:
    """Номер из столбца «№».

    Возвращает (номер, mixed). mixed=True — в ячейке кроме единственного числа
    есть слова: так бывает, когда Яндекс переносит слова перевода между
    столбцами таблицы Word («area 149», «-in Time\\n151»).
    """
    m = _NUM_RE.match(raw)
    if m:
        return int(m.group(1)), False
    numbers = re.findall(r"\d+", raw)
    if len(numbers) == 1:
        return int(numbers[0]), True
    return None, False


class DocxReadError(Exception):
    """Файл перевода (Word или Excel) не удалось прочитать."""


def _cell_text(cell) -> str:
    # Paragraph.text превращает <w:br/> в "\n", а <w:tab/> — в "\t".
    # Если Яндекс разбил текст на абзацы — склеиваем их через "\n".
    return "\n".join(p.text for p in cell.paragraphs)


def read_docx_rows(path: str | Path) -> list[Row]:
    try:
        doc = Document(str(path))
    except Exception as exc:  # битый/не тот файл
        raise DocxReadError(f"Не удалось открыть Word-файл: {exc}") from exc
    tables = [t for t in doc.tables if len(t.columns) >= 2]
    if not tables:
        raise DocxReadError("В документе не найдена таблица с двумя столбцами «№» и «Текст».")
    rows: list[Row] = []
    position = 0
    for t_index, table in enumerate(tables):
        for r_index, row in enumerate(table.rows):
            cells = row.cells
            number_raw = cells[0].text.strip()
            number, mixed = parse_number(number_raw)
            # Строка-шапка первой таблицы («№ | Текст», возможно переведённая).
            if t_index == 0 and r_index == 0 and number is None:
                continue
            position += 1
            rows.append(Row(position=position, number_raw=number_raw, number=number,
                            text=_cell_text(cells[1]), mixed=mixed))
    return rows


# --------------------------------------------------------------------------- #
# Отчёт перед применением
# --------------------------------------------------------------------------- #

@dataclass
class ImportReport:
    expected: int = 0
    rows_in_doc: int = 0
    matched: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing: list[int] = field(default_factory=list)
    empty: list[int] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    duplicates: list[int] = field(default_factory=list)
    unchanged: list[int] = field(default_factory=list)
    mixed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["ok"] = self.ok
        return d


def _short(nums: list, limit: int = 30) -> str:
    s = ", ".join(str(n) for n in nums[:limit])
    return s + (f" … и ещё {len(nums) - limit}" if len(nums) > limit else "")


def collect_translations(rows: list[Row]) -> dict[int, str]:
    """Номер → перевод. При дублях берётся первый непустой."""
    result: dict[int, str] = {}
    for row in rows:
        if row.number is None:
            continue
        if not result.get(row.number, "").strip():
            result[row.number] = row.text
    return result


def analyze_import(map_data: dict, rows: list[Row]) -> ImportReport:
    units = {u["n"]: u for u in map_data["units"]}
    rep = ImportReport(expected=len(units), rows_in_doc=len(rows))

    seen: dict[int, list[Row]] = {}
    for row in rows:
        if row.mixed:
            rep.mixed.append(f"{row.number} («{' '.join(row.number_raw.split())}»)")
        if row.number is None:
            rep.unknown.append(f"строка {row.position}: «{row.number_raw or '(пусто)'}»")
            continue
        if row.number not in units:
            rep.unknown.append(f"строка {row.position}: номер {row.number} отсутствует в выгрузке")
            continue
        seen.setdefault(row.number, []).append(row)

    for n, dup_rows in seen.items():
        if len(dup_rows) > 1:
            texts = {r.text.strip() for r in dup_rows if r.text.strip()}
            rep.duplicates.append(n)
            if len(texts) > 1:
                rep.errors.append(f"Номер {n} встречается {len(dup_rows)} раза с разными переводами.")

    rep.missing = sorted(n for n in units if n not in seen)
    translations = collect_translations([r for rs in seen.values() for r in rs])
    rep.empty = sorted(n for n, t in translations.items() if not t.strip())
    rep.matched = len([n for n, t in translations.items() if t.strip()])
    rep.unchanged = sorted(
        n for n, t in translations.items()
        if t.strip() and t.strip() == units[n]["text"].strip() and re.search(r"[А-Яа-яЁё]", t)
    )

    if rep.mixed:
        rep.errors.append(
            "Яндекс перемешал слова между столбцами таблицы: в столбце «№» оказался текст "
            f"(номера: {_short(rep.mixed, 15)}). Переводы этих и соседних строк, скорее всего, "
            "испорчены. Выгрузите заново в формате Excel — там такого не бывает."
        )
    if rep.rows_in_doc != rep.expected:
        rep.warnings.append(
            f"Строк в таблице: {rep.rows_in_doc}, а в выгрузке было: {rep.expected}."
        )
    if rep.missing:
        rep.errors.append(f"Нет строк с номерами ({len(rep.missing)}): {_short(rep.missing)}.")
    if rep.empty:
        rep.errors.append(f"Пустой перевод ({len(rep.empty)}): {_short(rep.empty)}.")
    if rep.unknown:
        rep.errors.append(
            f"Строки с неизвестным или нечисловым номером ({len(rep.unknown)}): "
            + "; ".join(rep.unknown[:10]) + (" …" if len(rep.unknown) > 10 else "")
        )
    dup_same = [n for n in rep.duplicates if len({r.text.strip() for r in seen[n] if r.text.strip()}) <= 1]
    if dup_same:
        rep.warnings.append(f"Повторяющиеся номера с одинаковым текстом: {_short(dup_same)}.")
    if rep.unchanged:
        rep.warnings.append(
            f"Текст совпадает с оригиналом — возможно, не переведён ({len(rep.unchanged)}): "
            f"{_short(rep.unchanged)}."
        )
    return rep


# --------------------------------------------------------------------------- #
# Сборка переведённого .po
# --------------------------------------------------------------------------- #

@dataclass
class ApplyStats:
    from_word: int = 0
    from_existing: int = 0
    whitespace_only: int = 0
    left_empty: int = 0


def apply_translations(source_po: polib.POFile, map_data: dict, rows: list[Row], lang: str, *,
                       existing: dict[str, dict] | None = None,
                       add_header: bool = True, project: str = "") -> tuple[polib.POFile, ApplyStats]:
    """Возвращает НОВЫЙ объект .po с переводами; исходный не меняется.

    existing — ранее сделанный перевод на этот язык (ключ → перевод); им
    заполняются записи, которых не было в выгрузке.
    """
    po = copy.deepcopy(source_po)
    existing = existing or {}
    stats = ApplyStats()

    translations = collect_translations(rows)
    # ключ → {"msgid": перевод, "msgid_plural": перевод}
    by_key: dict[str, dict[str, str]] = {}
    for unit in map_data["units"]:
        text = translations.get(unit["n"], "")
        if not text.strip():
            continue
        for ref in unit["keys"]:
            by_key.setdefault(ref["key"], {})[ref["field"]] = text

    n_forms = nplurals(lang)
    for entry in translatable_entries(po):
        key = entry_key(entry)
        tr = by_key.get(key)
        if entry.msgid_plural:
            if tr and "msgid" in tr:
                singular = with_source_edges(entry.msgid, tr["msgid"])
                plural = with_source_edges(entry.msgid_plural, tr.get("msgid_plural", tr["msgid"]))
                entry.msgstr_plural = {0: singular, **{i: plural for i in range(1, n_forms)}}
                stats.from_word += 1
            elif key in existing:
                entry.msgstr_plural = dict(existing[key]["msgstr_plural"])
                stats.from_existing += 1
            elif not entry.msgid.strip():
                entry.msgstr_plural = {i: (entry.msgid if i == 0 else entry.msgid_plural)
                                       for i in range(n_forms)}
                stats.whitespace_only += 1
            else:
                stats.left_empty += 1
            continue

        if tr and "msgid" in tr:
            entry.msgstr = with_source_edges(entry.msgid, tr["msgid"])
            stats.from_word += 1
        elif key in existing:
            entry.msgstr = existing[key]["msgstr"]
            stats.from_existing += 1
        elif not entry.msgid.strip():
            entry.msgstr = entry.msgid  # строка из одних пробелов
            stats.whitespace_only += 1
        else:
            stats.left_empty += 1

    if add_header:
        set_language_header(po, lang, project)
    return po, stats


def keys_in_map(map_data: dict) -> set[str]:
    return {ref["key"] for u in map_data["units"] for ref in u["keys"]}


__all__ = [
    "Unit", "Row", "ImportReport", "ApplyStats", "DocxReadError",
    "build_units", "export_docx", "save_map", "load_map", "read_docx_rows",
    "analyze_import", "apply_translations", "split_edges", "with_source_edges",
    "split_key", "keys_in_map",
]
