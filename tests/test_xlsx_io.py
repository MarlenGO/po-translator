"""Выгрузка в Excel и импорт переведённого Excel, а также поломка таблицы Word."""
import pytest
from docx import Document
from openpyxl import load_workbook

from app.po_io import load_po, save_po, translatable_entries
from app.po_validate import validate_po
from app.word_io import (analyze_import, apply_translations, build_units, export_docx,
                         load_map, parse_number, read_docx_rows, save_map, with_source_edges)
from app.xlsx_io import export_xlsx, read_xlsx_rows
from conftest import DATA, fake_translate, translate_docx, translate_xlsx


def export(po_path, tmp_path, writer=export_xlsx, ext="xlsx"):
    po = load_po(po_path)
    units = build_units(po)
    out = tmp_path / f"out.{ext}"
    writer(units, out)
    save_map(units, tmp_path / "map.json", source_name=po_path.name, targets=["en"],
             only_untranslated=False)
    return po, units, out, load_map(tmp_path / "map.json")


def test_xlsx_structure(tmp_path):
    _, units, xlsx, _ = export(DATA / "edge_cases.po", tmp_path)
    ws = load_workbook(str(xlsx)).active
    assert (ws["A1"].value, ws["B1"].value) == ("№", "Текст")
    assert ws.max_row == len(units) + 1
    assert isinstance(ws["A2"].value, int)   # номер — число, Яндекс его не переводит
    assert ws.freeze_panes == "A2"


def test_xlsx_uses_shared_strings_like_excel(tmp_path):
    """Яндекс переводит только общую таблицу строк — inline-строк быть не должно."""
    import zipfile
    _, units, xlsx, _ = export(DATA / "elma_like.po", tmp_path)
    with zipfile.ZipFile(xlsx) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        sst = z.read("xl/sharedStrings.xml").decode("utf-8")
        assert "sharedStrings.xml" in z.read("[Content_Types].xml").decode("utf-8")
        assert "sharedStrings.xml" in z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    assert "inlineStr" not in sheet
    assert 't="s"' in sheet
    assert "Проверить остатки {$warehouse}" in sst
    assert "Текст" in sst


def test_reads_yandex_style_shared_strings(tmp_path):
    """Яндекс возвращает sharedStrings.xml с префиксами ns0: — читаем и такой файл."""
    import zipfile
    from app.word_io import Unit
    export_xlsx([Unit(1, "Дата заселения"), Unit(2, "Тип номера")], tmp_path / "e.xlsx")
    yandex_sst = ('<ns0:sst xmlns:ns0="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                  'count="4" uniqueCount="4"><ns0:si><ns0:t>&#8470;</ns0:t></ns0:si>'
                  '<ns0:si><ns0:t>Text</ns0:t></ns0:si><ns0:si><ns0:t>Check-in date</ns0:t></ns0:si>'
                  '<ns0:si><ns0:t>Room type</ns0:t></ns0:si></ns0:sst>')
    with zipfile.ZipFile(tmp_path / "e.xlsx") as zin, \
            zipfile.ZipFile(tmp_path / "t.xlsx", "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = yandex_sst.encode() if info.filename == "xl/sharedStrings.xml" else zin.read(info.filename)
            zout.writestr(info.filename, data)
    rows = read_xlsx_rows(tmp_path / "t.xlsx")
    assert [(r.number, r.text) for r in rows] == [(1, "Check-in date"), (2, "Room type")]


def test_xlsx_reads_back_exactly(tmp_path, po_files):
    for po_path in po_files:
        _, units, xlsx, _ = export(po_path, tmp_path)
        rows = read_xlsx_rows(xlsx)
        assert [(r.number, r.text) for r in rows] == [(u.number, u.text) for u in units]


def test_formula_like_text_stays_text(tmp_path):
    from app.word_io import Unit
    units = [Unit(1, "=СУММ(A1)"), Unit(2, "+7 700 000"), Unit(3, "123")]
    export_xlsx(units, tmp_path / "f.xlsx")
    rows = read_xlsx_rows(tmp_path / "f.xlsx")
    assert [r.text for r in rows] == ["=СУММ(A1)", "+7 700 000", "123"]


@pytest.mark.parametrize("lang", ["en", "kk"])
def test_xlsx_full_roundtrip(tmp_path, po_files, lang):
    for po_path in po_files:
        source_bytes = po_path.read_bytes()
        po, units, xlsx, map_data = export(po_path, tmp_path)
        translate_xlsx(xlsx, tmp_path / "t.xlsx", lang=lang, shuffle=True)
        rows = read_xlsx_rows(tmp_path / "t.xlsx")
        rep = analyze_import(map_data, rows)
        assert rep.ok, rep.errors
        result, stats = apply_translations(po, map_data, rows, lang)
        assert stats.left_empty == 0
        for src, res in zip(translatable_entries(po), translatable_entries(result)):
            if not src.msgid_plural and src.msgid.strip():
                assert res.msgstr == with_source_edges(src.msgid, fake_translate(src.msgid.strip(), lang))
        out = tmp_path / "r.po"
        save_po(result, out)
        assert validate_po(out).ok
        assert po_path.read_bytes() == source_bytes


def test_xlsx_report_problems(tmp_path):
    _, _, xlsx, map_data = export(DATA / "elma_like.po", tmp_path)
    translate_xlsx(xlsx, tmp_path / "t.xlsx",
                   edit=lambda n, t: None if n == 1 else ("" if n == 2 else t))
    rep = analyze_import(map_data, read_xlsx_rows(tmp_path / "t.xlsx"))
    assert rep.missing == [1] and rep.empty == [2] and not rep.ok


# ---------------------------------------------- поломка таблицы Word (скриншот)

def test_parse_number():
    assert parse_number("149") == (149, False)
    assert parse_number(" 12. ") == (12, False)
    assert parse_number("area 149") == (149, True)
    assert parse_number("-in Time\n151") == (151, True)
    assert parse_number("Check") == (None, False)


def test_word_words_moved_into_number_column(tmp_path):
    """Яндекс перенёс слова перевода в столбец «№» — это должно быть ошибкой."""
    _, _, docx, map_data = export(DATA / "elma_like.po", tmp_path, export_docx, "docx")
    translate_docx(docx, tmp_path / "t.docx")
    doc = Document(str(tmp_path / "t.docx"))
    rows = doc.tables[0].rows
    rows[3].cells[0].text = "area 3"
    rows[4].cells[0].text = "4\nCheck"
    rows[5].cells[0].text = "-in Time"
    doc.save(str(tmp_path / "broken.docx"))

    rep = analyze_import(map_data, read_docx_rows(tmp_path / "broken.docx"))
    assert not rep.ok
    assert len(rep.mixed) == 2
    assert any("перемешал слова" in e and "Excel" in e for e in rep.errors)
