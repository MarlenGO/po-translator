"""Конвертер .po ↔ Word, включая полный «круг» без потерь."""
import hashlib

import pytest
from docx import Document

from app.po_io import (entry_key, load_po, make_key, po_to_string, save_po,
                       translatable_entries)
from app.po_validate import validate_po
from app.word_io import (analyze_import, apply_translations, build_units, export_docx,
                         load_map, read_docx_rows, save_map, split_edges, with_source_edges)
from conftest import DATA, fake_translate, translate_docx


def export(po_path, tmp_path, **kw):
    po = load_po(po_path)
    units = build_units(po, **kw)
    docx = tmp_path / "out.docx"
    map_path = tmp_path / "map.json"
    export_docx(units, docx)
    save_map(units, map_path, source_name=po_path.name, targets=kw.get("targets", ["en"]),
             only_untranslated=kw.get("only_untranslated", False))
    return po, units, docx, load_map(map_path)


# ---------------------------------------------------------------- выгрузка

def test_dedup_and_edges():
    units = build_units(load_po(DATA / "elma_like.po"))
    by_text = {u.text: u for u in units}
    # «Регистрация документа» с пробелом и без — одна строка Word, две записи .po
    assert len(by_text["Регистрация документа"].keys) == 2
    assert len(by_text["Проверить остатки {$warehouse}"].keys) == 2
    assert "" not in by_text  # строка из одних пробелов не выгружается
    assert [u.number for u in units] == list(range(1, len(units) + 1))


def test_plural_exported_as_two_rows():
    units = build_units(load_po(DATA / "edge_cases.po"))
    fields = {(u.text, ref["field"]) for u in units for ref in u.keys}
    assert ("{n} файл", "msgid") in fields
    assert ("{n} файлов", "msgid_plural") in fields


def test_docx_structure(tmp_path):
    _, units, docx, _ = export(DATA / "edge_cases.po", tmp_path)
    doc = Document(str(docx))
    assert len(doc.tables) == 1
    table = doc.tables[0]
    assert [c.text for c in table.rows[0].cells] == ["№", "Текст"]
    assert len(table.rows) == len(units) + 1
    # Перенос строки — <w:br/> внутри одного абзаца, а не новый абзац
    multi = next(r for r in table.rows[1:] if "Первая строка" in r.cells[1].text)
    assert len(multi.cells[1].paragraphs) == 1
    assert multi.cells[1]._tc.xml.count("<w:br/>") == 1


def test_docx_reads_back_exactly(tmp_path, po_files):
    for po_path in po_files:
        _, units, docx, _ = export(po_path, tmp_path)
        rows = read_docx_rows(docx)
        assert [(r.number, r.text) for r in rows] == [(u.number, u.text) for u in units]


# ------------------------------------------------------------ полный круг

@pytest.mark.parametrize("lang", ["en", "kk"])
def test_full_roundtrip(tmp_path, po_files, lang):
    for po_path in po_files:
        source_bytes = po_path.read_bytes()
        po, units, docx, map_data = export(po_path, tmp_path)
        translated = tmp_path / f"tr_{lang}.docx"
        translate_docx(docx, translated, lang=lang, shuffle=True, split_paragraphs=True)

        rows = read_docx_rows(translated)
        report = analyze_import(map_data, rows)
        assert report.ok, report.errors
        assert report.matched == len(units)

        result, stats = apply_translations(po, map_data, rows, lang)
        assert stats.left_empty == 0
        src_entries = list(po)
        res_entries = list(result)
        assert len(src_entries) == len(res_entries)
        for src, res in zip(src_entries, res_entries):
            # всё, кроме msgstr, не изменилось
            assert (res.msgctxt, res.msgid, res.msgid_plural, res.flags, res.comment,
                    res.tcomment, res.occurrences, res.obsolete) == \
                   (src.msgctxt, src.msgid, src.msgid_plural, src.flags, src.comment,
                    src.tcomment, src.occurrences, src.obsolete)
            if src.obsolete or not src.msgid:
                continue
            if src.msgid_plural:
                assert res.msgstr_plural[0] == with_source_edges(src.msgid, fake_translate(src.msgid.strip(), lang))
                assert res.msgstr_plural[1] == with_source_edges(src.msgid_plural, fake_translate(src.msgid_plural.strip(), lang))
            elif src.msgid.strip():
                expected = with_source_edges(src.msgid, fake_translate(src.msgid.strip(), lang))
                assert res.msgstr == expected, src.msgid
            else:
                assert res.msgstr == src.msgid
        assert result.metadata["Language"] == lang
        out = tmp_path / f"result_{lang}.po"
        save_po(result, out)
        v = validate_po(out)
        assert v.ok, v.errors
        # исходный файл не тронут
        assert po_path.read_bytes() == source_bytes


def test_trailing_spaces_restored(tmp_path):
    po, _, docx, map_data = export(DATA / "elma_like.po", tmp_path)
    translate_docx(docx, tmp_path / "t.docx")
    result, _ = apply_translations(po, map_data, read_docx_rows(tmp_path / "t.docx"), "en")
    got = {e.msgid: e.msgstr for e in result}
    assert got["Регистрация документа "] == "EN_Регистрация EN_документа "
    assert got["Регистрация документа"] == "EN_Регистрация EN_документа"
    assert got["Проверить остатки {$warehouse}  "] == "EN_Проверить EN_остатки {$warehouse}  "
    assert got['Запуск "Приём заявки"'] == 'EN_Запуск "EN_Приём EN_заявки"'


def test_quotes_are_escaped_in_output(tmp_path):
    po, _, docx, map_data = export(DATA / "elma_like.po", tmp_path)
    translate_docx(docx, tmp_path / "t.docx")
    result, _ = apply_translations(po, map_data, read_docx_rows(tmp_path / "t.docx"), "en")
    assert 'msgstr "EN_Запуск \\"EN_Приём EN_заявки\\""' in po_to_string(result)


def test_plural_forms_filled_by_language(tmp_path):
    po, _, docx, map_data = export(DATA / "edge_cases.po", tmp_path)
    translate_docx(docx, tmp_path / "t.docx", lang="kk")
    result, _ = apply_translations(po, map_data, read_docx_rows(tmp_path / "t.docx"), "kk")
    entry = next(e for e in result if e.msgid_plural)
    # В исходнике (ru) три формы, а в казахском — две: файл получает
    # Plural-Forms казахского и ровно две формы msgstr[n].
    assert sorted(entry.msgstr_plural) == [0, 1]
    assert entry.msgstr_plural[0] == "{n} KK_файл"
    assert entry.msgstr_plural[1] == "{n} KK_файлов"


def test_source_object_not_modified(tmp_path):
    po, _, docx, map_data = export(DATA / "elma_like.po", tmp_path)
    before = po_to_string(po)
    translate_docx(docx, tmp_path / "t.docx")
    apply_translations(po, map_data, read_docx_rows(tmp_path / "t.docx"), "en")
    assert po_to_string(po) == before


# ------------------------------------------------- только непереведённые

def test_only_untranslated_uses_existing(tmp_path):
    po = load_po(DATA / "elma_like.po")
    key = make_key(None, "Dashboard")
    existing = {"en": {key: {"msgstr": "Dashboard", "msgstr_plural": {}}}}
    units = build_units(po, targets=["en"], existing=existing, only_untranslated=True)
    assert "Dashboard" not in {u.text for u in units}
    # если второй язык не переведён — строку всё равно нужно выгрузить
    units2 = build_units(po, targets=["en", "kk"], existing=existing, only_untranslated=True)
    assert "Dashboard" in {u.text for u in units2}

    docx, map_path = tmp_path / "o.docx", tmp_path / "m.json"
    export_docx(units, docx)
    save_map(units, map_path, source_name="x", targets=["en"], only_untranslated=True)
    translate_docx(docx, tmp_path / "t.docx")
    result, stats = apply_translations(po, load_map(map_path), read_docx_rows(tmp_path / "t.docx"),
                                       "en", existing=existing["en"])
    assert stats.from_existing == 1
    assert {e.msgid: e.msgstr for e in result}["Dashboard"] == "Dashboard"


# ------------------------------------------------------------ отчёт импорта

def test_report_detects_problems(tmp_path):
    po, units, docx, map_data = export(DATA / "elma_like.po", tmp_path)

    def spoil(n, text):
        if n == 2:
            return None          # строка удалена
        if n == 3:
            return ""            # пустой перевод
        return text

    translate_docx(docx, tmp_path / "t.docx", edit=spoil)
    doc = Document(str(tmp_path / "t.docx"))
    t = doc.tables[0]
    row = t.add_row().cells
    row[0].text, row[1].text = "4", "другой текст"     # дубль номера с другим текстом
    row = t.add_row().cells
    row[0].text, row[1].text = "999", "лишняя"          # номера нет в выгрузке
    row = t.add_row().cells
    row[0].text, row[1].text = "abc", "мусор"           # не число
    doc.save(str(tmp_path / "t2.docx"))

    rep = analyze_import(map_data, read_docx_rows(tmp_path / "t2.docx"))
    assert not rep.ok
    assert rep.missing == [2]
    assert rep.empty == [3]
    assert 4 in rep.duplicates
    assert len(rep.unknown) == 2
    text = " ".join(rep.errors)
    assert "Нет строк с номерами" in text and "Пустой перевод" in text
    assert "разными переводами" in text


def test_report_warns_untranslated_and_parses_number_formats(tmp_path):
    po, units, docx, map_data = export(DATA / "elma_like.po", tmp_path)
    translate_docx(docx, tmp_path / "t.docx", edit=lambda n, t: t.replace("EN_", "") if n == 1 else t)
    doc = Document(str(tmp_path / "t.docx"))
    doc.tables[0].rows[2].cells[0].text = " 2. "
    doc.save(str(tmp_path / "t2.docx"))
    rep = analyze_import(map_data, read_docx_rows(tmp_path / "t2.docx"))
    assert rep.ok
    assert rep.unchanged == [1]
    assert any("совпадает с оригиналом" in w for w in rep.warnings)


def test_split_edges():
    assert split_edges("  текст \n") == ("  ", "текст", " \n")
    assert with_source_edges(" a ", "b") == " b "
    assert with_source_edges("   ", "x") == "   "
