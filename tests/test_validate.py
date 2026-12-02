"""Формальная проверка .po (встроенная и через msgfmt)."""
import pytest

from app.po_validate import find_msgfmt, validate_builtin, validate_po

GOOD = '''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: en\\n"

msgid "Привет \\"мир\\""
msgstr "Hello \\"world\\""
'''


def write(tmp_path, text, name="f.po"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def test_builtin_ok(tmp_path):
    assert validate_builtin(write(tmp_path, GOOD)).ok


def test_builtin_unescaped_quote(tmp_path):
    bad = GOOD.replace('msgstr "Hello \\"world\\""', 'msgstr "Hello "world""')
    res = validate_builtin(write(tmp_path, bad))
    assert not res.ok
    assert any("кавычки" in e for e in res.errors)


def test_builtin_missing_charset(tmp_path):
    res = validate_builtin(write(tmp_path, 'msgid "Привет"\nmsgstr "Hi"\n'))
    assert any("кодировка" in e for e in res.errors)


def test_builtin_newline_mismatch(tmp_path):
    bad = GOOD + '\nmsgid "Строка\\n"\nmsgstr "Line"\n'
    res = validate_builtin(write(tmp_path, bad))
    assert any("\\n" in e for e in res.errors)


def test_builtin_duplicate(tmp_path):
    bad = GOOD + '\nmsgid "Привет \\"мир\\""\nmsgstr "x"\n'
    res = validate_builtin(write(tmp_path, bad))
    assert not res.ok


@pytest.mark.skipif(find_msgfmt() is None, reason="msgfmt не установлен")
def test_msgfmt(tmp_path):
    assert validate_po(write(tmp_path, GOOD)).ok
    bad = GOOD.replace('msgstr "Hello \\"world\\""', 'msgstr "Hello "world""')
    res = validate_po(write(tmp_path, bad, "bad.po"))
    assert not res.ok
