"""Чтение/запись .po: сохранение всего, что не меняем."""
import shutil

import pytest

from app.po_io import (entry_key, existing_translations, format_string, load_po, make_key,
                       po_to_string, save_po, set_language_header, split_key,
                       translatable_entries)
from app.po_validate import find_msgfmt, validate_po
from conftest import DATA, SAMPLE


def test_roundtrip_is_byte_identical(po_files, tmp_path):
    for path in po_files:
        out = tmp_path / path.name
        save_po(load_po(path), out)
        assert out.read_bytes() == path.read_bytes(), path.name


def test_escapes_and_multiline_are_parsed():
    po = load_po(DATA / "edge_cases.po")
    ids = [e.msgid for e in translatable_entries(po)]
    assert "Первая строка\nВторая строка\n" in ids
    assert "Колонка\tзначение" in ids
    assert "Путь C:\\Users\\{$user}" in ids
    elma = load_po(DATA / "elma_like.po")
    assert 'Запуск "Приём заявки"' in [e.msgid for e in elma]
    assert any(e.msgid == "Закрытие заявки по сроку -> Закрытие заявки по инициативе клиента"
               for e in elma)


def test_keys_use_context():
    po = load_po(DATA / "edge_cases.po")
    keys = [entry_key(e) for e in translatable_entries(po)]
    assert make_key("кнопка", "Открыть") in keys
    assert make_key("статус", "Открыть") in keys
    assert len(keys) == len(set(keys))
    assert split_key(make_key("кнопка", "Открыть")) == ("кнопка", "Открыть")
    assert split_key("Открыть") == (None, "Открыть")


def test_header_comments_flags_and_obsolete_preserved(tmp_path):
    po = load_po(DATA / "edge_cases.po")
    text = po_to_string(po)
    assert "#. Комментарий разработчика" in text
    assert "#: form/request.ts:12 form/request.ts:40" in text
    assert "#, python-format" in text
    assert '#~ msgid "Старая строка"' in text
    assert text.index('msgid "Заявка"') < text.index('msgid "Готово"')  # порядок записей


def test_long_lines_wrap_by_utf8_bytes():
    lines = format_string("msgid", "Очень длинная строка " * 6)
    assert lines[0] == 'msgid ""'
    assert all(len(line.encode("utf-8")) <= 80 for line in lines)


def test_newline_breaks_line():
    assert format_string("msgid", "a\nb") == ['msgid ""', '"a\\n"', '"b"']


def test_language_header_added_to_headerless_file(tmp_path):
    po = load_po(DATA / "elma_like.po")
    assert not po.metadata
    set_language_header(po, "kk")
    assert po.metadata["Language"] == "kk"
    assert "charset=UTF-8" in po.metadata["Content-Type"]
    assert "nplurals=2" in po.metadata["Plural-Forms"]
    for e in translatable_entries(po):
        e.msgstr = e.msgid
    out = tmp_path / "kk.po"
    save_po(po, out)
    assert validate_po(out).ok


def test_language_header_updates_existing_header():
    po = load_po(DATA / "edge_cases.po")
    set_language_header(po, "en")
    assert po.metadata["Language"] == "en"
    assert po.metadata["Project-Id-Version"] == "Test"
    assert po.metadata["Plural-Forms"].startswith("nplurals=2")


def test_existing_translations_skip_fuzzy_and_empty():
    tr = existing_translations(load_po(DATA / "edge_cases.po"))
    assert tr == {"Готово": {"msgstr": "Done", "msgstr_plural": {}}}


@pytest.mark.skipif(not SAMPLE.exists(), reason="нет samples/elma_sample.po")
def test_sample_is_readable():
    po = load_po(SAMPLE)
    assert sum(1 for _ in translatable_entries(po)) > 100


@pytest.mark.skipif(find_msgfmt() is None, reason="msgfmt не установлен")
def test_msgfmt_accepts_edge_cases(tmp_path):
    out = tmp_path / "x.po"
    shutil.copy(DATA / "edge_cases.po", out)
    assert validate_po(out).ok


def test_one_line_msgstr_without_wrapping():
    """Перевод одной строкой: `msgstr ""` и весь текст целиком — ELMA365 так читает."""
    text = "Startup parameters of the element in the context of which the process was started"
    assert format_string("msgstr", text, wrap=False) == ['msgstr ""', f'"{text}"']
    assert format_string("msgstr", "short", wrap=False) == ['msgstr "short"']
    assert format_string("msgstr", "a\nb", wrap=False) == ['msgstr ""', r'"a\n"', '"b"']
