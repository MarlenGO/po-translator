"""Сквозной сценарий через веб-интерфейс."""
import re

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.po_io import parse_po_text
from conftest import DATA, fake_translate, translate_docx, translate_xlsx


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "data"))


def upload_job(client, path):
    r = client.post("/jobs", files={"file": (path.name, path.read_bytes())}, data={"name": "Тест"},
                    follow_redirects=False)
    assert r.status_code == 303
    return int(r.headers["location"].rsplit("/", 1)[1])


@pytest.mark.parametrize("fmt", ["xlsx", "docx"])
def test_full_flow(client, tmp_path, fmt):
    src = DATA / "elma_like.po"
    job_id = upload_job(client, src)
    assert "elma_like.po" in client.get(f"/jobs/{job_id}").text

    r = client.post(f"/jobs/{job_id}/exports", data={"targets": ["en", "kk"], "fmt": fmt},
                    follow_redirects=False)
    export_id = int(re.search(r"export=(\d+)", r.headers["location"]).group(1))
    exported = client.get(f"/exports/{export_id}/file")
    assert exported.status_code == 200
    (tmp_path / f"e.{fmt}").write_bytes(exported.content)
    translate = translate_xlsx if fmt == "xlsx" else translate_docx

    for lang in ("en", "kk"):
        translate(tmp_path / f"e.{fmt}", tmp_path / f"{lang}.{fmt}", lang=lang, shuffle=True)
        r = client.post(f"/jobs/{job_id}/imports",
                        data={"lang": lang, "add_header": "1", "export_id": export_id},
                        files={"file": (f"{lang}.{fmt}", (tmp_path / f"{lang}.{fmt}").read_bytes())},
                        follow_redirects=False)
        import_url = r.headers["location"]
        page = client.get(import_url).text
        assert "Все строки на месте" in page
        r = client.post(import_url + "/apply", follow_redirects=False)
        assert r.status_code == 303
        page = client.get(import_url).text
        assert "ошибок формата нет" in page
        po_resp = client.get(import_url + "/po", params={"filename": f"Тест_{lang}"})
        assert "filename*=utf-8''" in po_resp.headers["content-disposition"].lower()
        po = parse_po_text(po_resp.content.decode("utf-8"))
        assert po.metadata["Language"] == lang
        assert {e.msgid: e.msgstr for e in po}["Dashboard"] == "Dashboard"
        assert {e.msgid: e.msgstr for e in po}["Исполнитель 1"] == f"{lang.upper()}_Исполнитель 1"

    # копия исходника не изменилась
    assert client.get(f"/jobs/{job_id}/source").content == src.read_bytes()
    # переводы стали «имеющимися»: повторная выгрузка непереведённых — нечего выгружать
    r = client.post(f"/jobs/{job_id}/exports",
                    data={"targets": ["en", "kk"], "only_untranslated": "1"})
    assert r.status_code == 400
    assert "уже переведены" in r.text


def test_problem_import_requires_confirmation(client, tmp_path):
    job_id = upload_job(client, DATA / "elma_like.po")
    r = client.post(f"/jobs/{job_id}/exports", data={"targets": ["en"], "fmt": "docx"},
                    follow_redirects=False)
    export_id = int(re.search(r"export=(\d+)", r.headers["location"]).group(1))
    (tmp_path / "e.docx").write_bytes(client.get(f"/exports/{export_id}/file").content)
    translate_docx(tmp_path / "e.docx", tmp_path / "bad.docx", edit=lambda n, t: None if n == 1 else t)
    r = client.post(f"/exports/{export_id}/imports", data={"lang": "en", "add_header": "1"},
                    files={"file": ("bad.docx", (tmp_path / "bad.docx").read_bytes())},
                    follow_redirects=False)
    url = r.headers["location"]
    page = client.get(url).text
    assert "Нет строк с номерами" in page
    assert "Строки с этим номером нет в файле" in page   # подсветка в предпросмотре
    assert client.post(url + "/apply").status_code == 400          # молча не применяем
    assert client.post(url + "/apply", data={"force": "1"}).status_code == 200


def test_errors_are_in_russian(client):
    r = client.post("/jobs", files={"file": ("x.txt", b"hello")})
    assert r.status_code == 400
    assert "расширением .po" in r.text
    r = client.post("/jobs", files={"file": ("x.po", "не po \"".encode("cp1251"))})
    assert r.status_code == 400
    assert "UTF-8" in r.text


def test_old_database_is_migrated(tmp_path):
    """База первой версии (столбцы docx_path) открывается без потери данных."""
    import sqlite3
    db = tmp_path / "data" / "app.db"
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.executescript("""
    CREATE TABLE exports (id INTEGER PRIMARY KEY, job_id INTEGER, targets TEXT, only_untranslated INTEGER,
        units INTEGER, entries INTEGER, docx_path TEXT, map_path TEXT, created_at TEXT);
    CREATE TABLE imports (id INTEGER PRIMARY KEY, export_id INTEGER, lang TEXT, docx_filename TEXT,
        docx_path TEXT, report_json TEXT, status TEXT, add_header INTEGER, result_path TEXT,
        result_json TEXT, created_at TEXT);
    INSERT INTO exports VALUES (1, 1, 'en', 0, 1, 1, 'a.docx', 'm.json', 'x');
    """)
    conn.commit()
    conn.close()
    app = create_app(tmp_path / "data")
    row = app.state.conv.db.get("exports", 1)
    assert row["file_path"] == "a.docx" and row["format"] == "docx"
    cols = {r["name"] for r in app.state.conv.db.query("PRAGMA table_info(imports)")}
    assert {"file_name", "file_path"} <= cols and "docx_path" not in cols


def _export(client, job_id, fmt="xlsx", targets=("en",)):
    r = client.post(f"/jobs/{job_id}/exports", data={"targets": list(targets), "fmt": fmt},
                    follow_redirects=False)
    return int(re.search(r"export=(\d+)", r.headers["location"]).group(1))


def test_result_po_writes_translations_on_one_line(client, tmp_path):
    job_id = upload_job(client, DATA / "elma_like.po")
    export_id = _export(client, job_id)
    (tmp_path / "e.xlsx").write_bytes(client.get(f"/exports/{export_id}/file").content)
    translate_xlsx(tmp_path / "e.xlsx", tmp_path / "en.xlsx", lang="en")
    url = client.post(f"/exports/{export_id}/imports", data={"lang": "en", "add_header": "1"},
                      files={"file": ("en.xlsx", (tmp_path / "en.xlsx").read_bytes())},
                      follow_redirects=False).headers["location"]
    client.post(url + "/apply")
    text = client.get(url + "/po").content.decode("utf-8")
    # msgid остался как в исходнике (с переносами), а перевод — одной строкой
    assert 'msgid ""\n"Закрытие заявки по сроку -> Закрытие "\n"заявки по инициативе клиента"\n' in text
    expected = fake_translate("Закрытие заявки по сроку -> Закрытие заявки по инициативе клиента", "en")
    assert len(expected.encode("utf-8")) > 80
    assert f'msgstr ""\n"{expected}"\n' in text
    assert "ошибок формата нет" in client.get(url).text


def test_edit_problem_row_in_preview(client, tmp_path):
    job_id = upload_job(client, DATA / "elma_like.po")
    export_id = _export(client, job_id)
    (tmp_path / "e.xlsx").write_bytes(client.get(f"/exports/{export_id}/file").content)
    translate_xlsx(tmp_path / "e.xlsx", tmp_path / "bad.xlsx", lang="en",
                   edit=lambda n, t: None if n == 1 else t)
    bad_bytes = (tmp_path / "bad.xlsx").read_bytes()
    url = client.post(f"/exports/{export_id}/imports", data={"lang": "en", "add_header": "1"},
                      files={"file": ("bad.xlsx", bad_bytes)}, follow_redirects=False).headers["location"]
    assert "Нет строк с номерами" in client.get(url).text

    # исправляем строку №1 прямо в предпросмотре
    r = client.post(url + "/rows/1", data={"text": "  Fixed by hand  "})
    assert r.json() == {"ok": True}
    page = client.get(url).text
    assert "Все строки на месте" in page and "исправлено вручную" in page
    assert client.post(url + "/apply", follow_redirects=False).status_code == 303   # без «всё равно»
    assert "Fixed by hand" in client.get(url + "/po").content.decode("utf-8")
    # загруженный файл не изменился
    assert client.get(url + "/file").content == bad_bytes

    # правка после сборки сбрасывает готовый .po — его нужно собрать заново
    client.post(url + "/rows/2", data={"text": "Second"})
    assert "Собрать готовый .po" in client.get(url).text
    # «как в файле» — правка убирается, проблема возвращается
    client.post(url + "/rows/1", data={"revert": "1"})
    assert "Нет строк с номерами" in client.get(url).text

    r = client.post(url + "/rows/9999", data={"text": "x"})
    assert r.status_code == 400 and "нет в выгрузке" in r.json()["error"]
    r = client.post(url + "/rows/3", data={"text": "   "})
    assert r.status_code == 400


def test_folders_and_history(client):
    src = DATA / "elma_like.po"
    r = client.post("/jobs", files={"file": (src.name, src.read_bytes())},
                    data={"folder": "  Ромашка  "}, follow_redirects=False)
    job_a = int(r.headers["location"].rsplit("/", 1)[1])
    job_b = upload_job(client, src)                       # без папки
    page = client.get("/history").text
    assert "Ромашка" in page and "Без папки" in page
    assert page.index("Ромашка") < page.index("Без папки")   # «Без папки» — в конце
    assert f"/jobs/{job_a}/source" in page and f"/jobs/{job_b}/source" in page
    # папку можно сменить; подсказка с папками есть в форме загрузки
    client.post(f"/jobs/{job_b}/folder", data={"folder": "Ромашка"})
    assert "Без папки" not in client.get("/history").text
    assert '<option value="Ромашка">' in client.get("/").text


def test_client_excel_from_history(client, tmp_path):
    """В Истории у готового .po есть кнопка Excel: № | Русский | язык перевода."""
    import io
    from openpyxl import load_workbook
    job_id = upload_job(client, DATA / "elma_like.po")
    export_id = _export(client, job_id)
    (tmp_path / "e.xlsx").write_bytes(client.get(f"/exports/{export_id}/file").content)
    translate_xlsx(tmp_path / "e.xlsx", tmp_path / "en.xlsx", lang="en")
    url = client.post(f"/exports/{export_id}/imports", data={"lang": "en", "add_header": "1"},
                      files={"file": ("en.xlsx", (tmp_path / "en.xlsx").read_bytes())},
                      follow_redirects=False).headers["location"]
    client.post(url + "/apply")
    assert f"{url}/xlsx" in client.get("/history").text
    r = client.get(url + "/xlsx")
    assert r.status_code == 200 and ".xlsx" in r.headers["content-disposition"]
    ws = load_workbook(io.BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == ("№", "Русский", "English")
    assert ws.freeze_panes == "A2"
    po = parse_po_text(client.get(url + "/po").content.decode("utf-8"))
    expected = [(e.msgid, e.msgstr) for e in po if e.msgid and not e.msgid_plural]
    got = {(r[1], r[2]) for r in rows[1:]}
    assert all(pair in got for pair in expected)
    assert [r[0] for r in rows[1:]] == list(range(1, len(rows)))
    assert "Excel для заказчика" not in client.get("/").text
