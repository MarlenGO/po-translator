"""Этап 2: починка кавычек и экран проверки (правки, массовое исправление, отмена)."""
import re

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.po_io import parse_po_text
from app.po_repair import repair_po_text
from conftest import DATA, translate_xlsx

BROKEN = '''msgid "Кнопка \\"OK\\""
msgstr "Button "OK""

msgid ""
"Длинный текст "
"продолжение"
msgstr ""
"Long text "
continuation"

msgid "Без кавычки"
msgstr "No quote
'''

TRANSLATED = '''msgid ""
msgstr ""
"Language: en\\n"
"Content-Type: text/plain; charset=UTF-8\\n"

msgid "Оплата: {$PaymentType.nameRU}"
msgstr "Payment: {$PaymentType. nameRU}"

msgid "Город: {$city.name}"
msgstr "City: {$city. name}"

msgid "Регистрация документа "
msgstr "Document registration"

msgid "Сотрудник {$employee}"
msgstr "Employee"

msgid "Пустая строка"
msgstr ""

msgctxt "button"
msgid "Сохранить"
msgstr "Save"

#, fuzzy
msgid "Черновик"
msgstr "Draft"
'''


# ------------------------------------------------------------------ починка
def test_repair_quotes():
    fixed, repairs = repair_po_text(BROKEN)
    assert [r.line for r in repairs] == [2, 9, 12]
    po = parse_po_text(fixed)
    assert [(e.msgid, e.msgstr) for e in po] == [
        ('Кнопка "OK"', 'Button "OK"'),
        ("Длинный текст продолжение", "Long text continuation"),
        ("Без кавычки", "No quote"),
    ]


def test_repair_leaves_good_file_alone():
    text = (DATA / "edge_cases.po").read_text(encoding="utf-8")
    fixed, repairs = repair_po_text(text)
    assert repairs == [] and fixed == text


# --------------------------------------------------------------------- API
@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "data"))


def upload(client, text, name="ru_en.po", lang=""):
    r = client.post("/checks", files=[("files", (name, text.encode("utf-8")))], data={"lang": lang},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def file_id(client, url):
    return int(re.search(r"/check-files/(\d+)/po", client.get(url).text).group(1))


def test_check_page_shows_issues(client):
    url = upload(client, TRANSLATED)
    page = client.get(url).text
    assert "Переменная изменена: {$PaymentType. nameRU}" in page
    assert "Потеряна переменная: {$employee}" in page
    assert "Перевод пустой." in page
    assert "Помечено как черновик" in page
    assert "Пробелы по краям" in page
    assert "Формат файла в порядке" in page or "msgfmt" in page


def test_language_detected_from_header_and_letters(client):
    upload(client, TRANSLATED)
    kk = 'msgid "Описание задачи"\nmsgstr "Тапсырманың сипаттамасы және қосымша ақпарат үшін өріс"\n'
    url = upload(client, kk, "x.po")
    assert "Қазақша" in client.get(url).text
    r = client.post("/checks", files=[("files", ("y.po", 'msgid "А"\nmsgstr ""\n'.encode()))])
    assert r.status_code == 400 and "язык" in r.text


def test_edit_fix_rule_and_undo(client, tmp_path):
    original = TRANSLATED.encode("utf-8")
    url = upload(client, TRANSLATED)
    fid = file_id(client, url)

    # предпросмотр массового исправления: было → стало, файл пока не меняется
    page = client.get(f"/check-files/{fid}/fix/variables").text
    assert "Исправить 2 строки" in page and "{$PaymentType.nameRU}" in page
    assert "Payment: {$PaymentType. nameRU}" in client.get(f"/check-files/{fid}/po").text

    client.post(f"/check-files/{fid}/fix/variables")
    po_text = client.get(f"/check-files/{fid}/po").text
    assert 'msgstr "Payment: {$PaymentType.nameRU}"' in po_text
    assert 'msgstr "City: {$city.name}"' in po_text
    assert "Отменить: Исправить все: Переменные (2)" in client.get(url).text

    # исправление одной строки (пробел в конце из оригинала)
    rows = {e.msgid: i for i, e in enumerate(e for e in parse_po_text(po_text) if e.msgid)}
    r = client.post(f"/check-files/{fid}/rows/{rows['Регистрация документа ']}/-1/fix")
    assert r.json() == {"ok": True}
    assert 'msgstr "Document registration "' in client.get(f"/check-files/{fid}/po").text

    # ручная правка снимает fuzzy
    r = client.post(f"/check-files/{fid}/rows/{rows['Черновик']}/-1", data={"text": "Draft version"})
    assert r.json() == {"ok": True}
    po = parse_po_text(client.get(f"/check-files/{fid}/po").text)
    draft = next(e for e in po if e.msgid == "Черновик")
    assert draft.msgstr == "Draft version" and "fuzzy" not in draft.flags

    # отмена по шагам: правка, затем исправление строки, затем «исправить все»
    client.post(f"/check-files/{fid}/undo")
    draft = next(e for e in parse_po_text(client.get(f"/check-files/{fid}/po").text) if e.msgid == "Черновик")
    assert draft.msgstr == "Draft" and "fuzzy" in draft.flags
    client.post(f"/check-files/{fid}/undo")
    client.post(f"/check-files/{fid}/undo")
    assert "{$PaymentType. nameRU}" in client.get(f"/check-files/{fid}/po").text

    # загруженный файл не изменился, ошибки в номерах строк — понятным текстом
    assert client.get(f"/check-files/{fid}/original").content == original
    assert client.post(f"/check-files/{fid}/rows/999/-1", data={"text": "x"}).status_code == 400
    # имя файла при скачивании можно поменять
    r = client.get(f"/check-files/{fid}/po", params={"filename": "Готово_en"})
    assert "filename*=utf-8''" in r.headers["content-disposition"].lower()


def test_broken_file_is_repaired_on_upload(client):
    url = upload(client, BROKEN, lang="en")
    page = client.get(url).text
    assert "Починено при загрузке: 3" in page
    fid = file_id(client, url)
    assert client.get(f"/check-files/{fid}/original").content == BROKEN.encode("utf-8")
    assert 'msgstr "Button \\"OK\\""' in client.get(f"/check-files/{fid}/po").text


def test_header_can_be_added(client):
    url = upload(client, 'msgid "Текст"\nmsgstr "Text"\n', lang="en")
    fid = file_id(client, url)
    assert "нет заголовка" in client.get(url).text
    client.post(f"/check-files/{fid}/header")
    assert "Language: en" in client.get(f"/check-files/{fid}/po").text
    assert "нет заголовка" not in client.get(url).text


def test_check_from_job_and_save_back(client, tmp_path):
    src = DATA / "elma_like.po"
    r = client.post("/jobs", files={"file": (src.name, src.read_bytes())}, follow_redirects=False)
    job_id = int(r.headers["location"].rsplit("/", 1)[1])
    assert client.post(f"/jobs/{job_id}/check").status_code == 400      # переводов ещё нет
    r = client.post(f"/jobs/{job_id}/exports", data={"targets": ["en"], "fmt": "xlsx"}, follow_redirects=False)
    export_id = int(re.search(r"export=(\d+)", r.headers["location"]).group(1))
    (tmp_path / "e.xlsx").write_bytes(client.get(f"/exports/{export_id}/file").content)
    translate_xlsx(tmp_path / "e.xlsx", tmp_path / "en.xlsx", lang="en")
    url = client.post(f"/exports/{export_id}/imports", data={"lang": "en", "add_header": "1"},
                      files={"file": ("en.xlsx", (tmp_path / "en.xlsx").read_bytes())},
                      follow_redirects=False).headers["location"]
    client.post(url + "/apply")
    assert "Проверить переводы" in client.get(url).text

    r = client.post(f"/jobs/{job_id}/check", follow_redirects=False)
    check_url = r.headers["location"]
    page = client.get(check_url).text
    assert "English" in page and f"/jobs/{job_id}" in page
    fid = file_id(client, check_url)
    before = len(client.app.state.conv.translations(job_id))
    r = client.post(f"/check-files/{fid}/save-to-job", follow_redirects=False)
    assert r.headers["location"] == f"/jobs/{job_id}"
    assert len(client.app.state.conv.translations(job_id)) == before + 1
    assert "Проверка №" in client.get(f"/jobs/{job_id}").text
    assert "Проверки" in client.get("/checks").text
