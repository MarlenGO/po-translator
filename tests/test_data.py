"""Этап 3: сравнение версий, перенос переводов, дерево «Данные», связь с заданиями и проверкой."""
import re

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.po_diff import carry_translation, compare_files, diff_po
from app.po_io import parse_po_text, po_to_string
from conftest import DATA, translate_xlsx

V1 = '''msgid "Дата заселения"
msgstr ""

msgid "Тип номера"
msgstr ""

msgid "Причина изменения времени заселения"
msgstr ""

msgid "Старое поле"
msgstr ""

msgctxt "button"
msgid "Сохранить"
msgstr ""
'''

V2 = '''msgid "Дата заселения"
msgstr ""

msgid "Тип номера"
msgstr ""

msgid "Причина изменения времени заселения гостя"
msgstr ""

msgid "Новое поле"
msgstr ""

msgctxt "button"
msgid "Сохранить изменения"
msgstr ""
'''

TR1 = '''msgid ""
msgstr ""
"Language: en\\n"
"Content-Type: text/plain; charset=UTF-8\\n"

msgid "Дата заселения"
msgstr "Check-in date"

msgid "Тип номера"
msgstr "Room type"

msgid "Причина изменения времени заселения"
msgstr "Reason for changing the check-in time"

msgid "Старое поле"
msgstr "Old field"

msgctxt "button"
msgid "Сохранить"
msgstr "Save"
'''


# ------------------------------------------------------------ сравнение версий
def test_diff_versions():
    d = diff_po(parse_po_text(V1), parse_po_text(V2))
    assert [i.msgid for i in d.same] == ["Дата заселения", "Тип номера"]
    # короткий текст, дописанный в конце, — тоже «изменён»
    d2 = diff_po(parse_po_text('msgid "Тип номера"\nmsgstr ""\n'),
                 parse_po_text('msgid "Тип номера в гостинице"\nmsgstr ""\n'))
    assert len(d2.changed) == 1 and not d2.new
    assert [i.msgid for i in d.new] == ["Новое поле"]
    assert [i.msgid for i in d.removed] == ["Старое поле"]
    changed = {(c.old.msgid, c.new.msgid, c.by) for c in d.changed}
    assert ("Причина изменения времени заселения", "Причина изменения времени заселения гостя",
            "похожий текст") in changed
    assert ("Сохранить", "Сохранить изменения", "msgctxt") in changed


def test_carry_translation():
    d = diff_po(parse_po_text(V1), parse_po_text(V2))
    new_tr, stats = carry_translation(parse_po_text(V2), parse_po_text(TR1), d)
    assert (stats.kept, stats.fuzzy, stats.empty) == (2, 2, 1)
    by = {e.msgid: e for e in new_tr if e.msgid}
    assert by["Дата заселения"].msgstr == "Check-in date" and "fuzzy" not in by["Дата заселения"].flags
    changed = by["Причина изменения времени заселения гостя"]
    assert changed.msgstr == "Reason for changing the check-in time" and "fuzzy" in changed.flags
    assert changed.previous_msgid == "Причина изменения времени заселения"
    assert by["Новое поле"].msgstr == ""
    assert new_tr.metadata["Language"] == "en"
    text = po_to_string(new_tr)
    assert '#| msgid "Причина изменения времени заселения"' in text
    parse_po_text(text)   # файл корректный


def test_compare_files():
    tr = TR1.replace('msgstr "Room type"', 'msgstr ""').replace(
        'msgid "Старое поле"\nmsgstr "Old field"', '#, fuzzy\nmsgid "Старое поле"\nmsgstr "Old field"')
    tr = tr.replace('msgctxt "button"\nmsgid "Сохранить"\nmsgstr "Save"\n', 'msgid "Лишнее"\nmsgstr "Extra"\n')
    r = compare_files(parse_po_text(V1), parse_po_text(tr))
    assert [i.msgid for i in r.missing] == ["Сохранить"]
    assert [i.msgid for i in r.untranslated] == ["Тип номера"]
    assert [i.msgid for i in r.fuzzy] == ["Старое поле"]
    assert [i.msgid for i in r.extra] == ["Лишнее"]
    assert (r.translated, r.total) == (2, 5)


# ------------------------------------------------------------------ API
@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "data"))


def mk(client, name, kind="folder", parent=""):
    r = client.post("/data/nodes", data={"parent_id": parent, "name": name, "kind": kind}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def test_tree_create_rename_move_delete(client):
    star = mk(client, "Ромашка")
    crm = mk(client, "CRM", parent=star)
    sec = mk(client, "Заявки", "section", crm)
    page = client.get(f"/data/{sec}").text
    assert "Ромашка" in page and "CRM" in page and "Загрузите выгрузку из ELMA365" in page

    assert client.post("/data/nodes", data={"parent_id": crm, "name": "заявки", "kind": "folder"}).status_code == 400
    assert client.post("/data/nodes", data={"parent_id": sec, "name": "X", "kind": "folder"}).status_code == 400
    assert client.post(f"/data/nodes/{star}/move", data={"parent_id": crm}).status_code == 400   # в самого себя

    client.post(f"/data/nodes/{crm}/rename", data={"name": "ERP"})
    other = mk(client, "Другая")
    client.post(f"/data/nodes/{crm}/move", data={"parent_id": other})
    data = client.app.state.data
    assert data.path_text(sec) == "Другая / ERP / Заявки"
    client.post(f"/data/nodes/{crm}/move", data={"parent_id": ""})
    assert data.path_text(sec) == "ERP / Заявки"

    assert "разделов: 1" in client.get(f"/data/{crm}").text   # подтверждение удаления
    r = client.post(f"/data/nodes/{crm}/delete", follow_redirects=False)
    assert r.headers["location"] == "/data"
    assert client.get(f"/data/{sec}").status_code == 400


def add_version(client, sec, text, comment=""):
    r = client.post(f"/data/nodes/{sec}/versions", data={"comment": comment},
                    files={"file": ("hotel.po", text.encode("utf-8"))}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def test_versions_carry_translations(client):
    folder = mk(client, "CRM")
    sec = mk(client, "Гостиница", "section", folder)
    v1 = add_version(client, sec, V1, "первая")
    client.post(f"/versions/{v1}/translations", data={"lang": "en"},
                files={"file": ("en.po", TR1.encode("utf-8"))})
    page = client.get(f"/data/{sec}").text
    assert "переведено полностью" in page and "нет перевода" in page    # en готов, kk нет

    v2 = add_version(client, sec, V2, "после доработки")
    page = client.get(f"/versions/{v2}").text
    assert "Новое поле" in page and "Старое поле" in page
    assert "черновиков на проверку 2" in page
    data = client.app.state.data
    en = data.current_translations(v2)["en"]
    assert (en["translated"], en["fuzzy"]) == (2, 2)
    # сравнить любые две версии, в обратную сторону тоже
    assert "Старое поле" in client.get(f"/versions/{v1}", params={"base": v2}).text
    # исходники версий не меняются
    assert client.get(f"/versions/{v1}/source").content == V1.encode("utf-8")


def test_filename_template(client):
    folder = mk(client, "CRM")
    sec = mk(client, "Заявки", "section", folder)
    v1 = add_version(client, sec, V1)
    r = client.get(f"/versions/{v1}/source")
    name = re.search(r"filename\*=utf-8''(.+)", r.headers["content-disposition"]).group(1)
    from urllib.parse import unquote
    assert re.fullmatch(r"CRM_Заявки_ru_\d{4}-\d\d-\d\d_v1\.po", unquote(name))
    assert client.post("/settings", data={"filename_template": "{раздел}-{язык}"}).status_code == 200
    assert "Заявки-ru.po" in unquote(client.get(f"/versions/{v1}/source").headers["content-disposition"])
    assert client.post("/settings", data={"filename_template": "{проект}"}).status_code == 400
    r = client.get(f"/versions/{v1}/source", params={"filename": "своё имя"})
    assert "своё имя.po" in unquote(r.headers["content-disposition"])


def test_section_job_roundtrip_and_check(client, tmp_path):
    """Раздел → «Перевести» → Яндекс → готовый перевод сам возвращается в раздел; проверка → сохранить в раздел."""
    sec = mk(client, "Кадры", "section", mk(client, "Компания"))
    v1 = add_version(client, sec, (DATA / "elma_like.po").read_text(encoding="utf-8"))
    r = client.post(f"/versions/{v1}/job", follow_redirects=False)
    job_id = int(r.headers["location"].rsplit("/", 1)[1])
    assert f"/data/{sec}" in client.get(f"/jobs/{job_id}").text

    r = client.post(f"/jobs/{job_id}/exports", data={"targets": ["en"], "fmt": "xlsx"}, follow_redirects=False)
    export_id = int(re.search(r"export=(\d+)", r.headers["location"]).group(1))
    (tmp_path / "e.xlsx").write_bytes(client.get(f"/exports/{export_id}/file").content)
    translate_xlsx(tmp_path / "e.xlsx", tmp_path / "en.xlsx", lang="en")
    url = client.post(f"/exports/{export_id}/imports", data={"lang": "en", "add_header": "1"},
                      files={"file": ("en.xlsx", (tmp_path / "en.xlsx").read_bytes())},
                      follow_redirects=False).headers["location"]
    client.post(url + "/apply")
    data = client.app.state.data
    en = data.current_translations(v1)["en"]
    assert en["translated"] > 0 and "Из задания" in en["note"]

    r = client.post(f"/versions/{v1}/check", follow_redirects=False)
    check_url = r.headers["location"]
    page = client.get(check_url).text
    assert "Сохранить в раздел" in page
    fid = int(re.search(r"/check-files/(\d+)/po", page).group(1))
    r = client.post(f"/check-files/{fid}/save-to-job", follow_redirects=False)
    assert r.headers["location"] == f"/data/{sec}"
    assert data.current_translations(v1)["en"]["note"].startswith("Проверка №")


def test_compare_page(client):
    r = client.post("/compare", files={"original": ("ru.po", V1.encode()), "translated": ("en.po", TR1.encode())})
    assert r.status_code == 200 and "Всё переведено" in r.text
    r = client.post("/compare", files={"original": ("ru.po", V2.encode()), "translated": ("en.po", TR1.encode())})
    assert "Нет в переведённом файле" in r.text and "Новое поле" in r.text
