"""Автообновление: разбор выпуска GitHub, сравнение версий, скачивание и проверка суммы."""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app import updater
from app.main import create_app
from app.version import __version__

SETUP = b"MZ fake installer" * 100


def release_json(port: int, tag="v9.9.9", digest=True) -> dict:
    return {
        "tag_name": tag, "body": "Что нового:\n- исправления", "published_at": "2026-12-02T10:00:00Z",
        "html_url": "https://github.com/MarlenGO/po-translator/releases/tag/" + tag,
        "assets": [
            {"name": "notes.txt", "browser_download_url": "x", "size": 1},
            {"name": f"PO-Translator-Setup-{tag[1:]}.exe", "size": len(SETUP),
             "browser_download_url": f"http://127.0.0.1:{port}/setup.exe",
             **({"digest": "sha256:" + hashlib.sha256(SETUP).hexdigest()} if digest else {})},
        ],
    }


@pytest.fixture
def fake_github(monkeypatch):
    """Маленький сервер вместо GitHub: /latest — описание выпуска, /setup.exe — установщик."""
    state = {"release": None, "setup": SETUP, "cut": False, "ranges": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/latest":
                if state["release"] is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(state["release"]).encode()
            else:
                body = state["setup"]
                start = 0
                rng = self.headers.get("Range")
                if rng:                                   # докачка: bytes=N-
                    start = int(rng.split("=")[1].split("-")[0])
                    state["ranges"].append(start)
                if state["cut"] and not rng:              # первый раз обрываем на середине
                    state["cut"] = False
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body[:len(body) // 2])
                    self.wfile.flush()
                    self.connection.shutdown(2)
                    return
                if rng:
                    self.send_response(206)
                    self.send_header("Content-Length", str(len(body) - start))
                    self.end_headers()
                    self.wfile.write(body[start:])
                    return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("PO_TRANSLATOR_UPDATE_URL", f"http://127.0.0.1:{port}/latest")
    state["port"] = port
    yield state
    server.shutdown()


def test_versions():
    assert updater.parse_version("v1.2.10") == (1, 2, 10)
    assert updater.is_newer("v1.10.0", "1.9.9")
    assert not updater.is_newer("v1.0.0", "1.0.0")
    assert not updater.is_newer("1.0.0-beta", "1.0.0")


def test_check_and_download(fake_github, tmp_path):
    fake_github["release"] = release_json(fake_github["port"])
    rel = updater.check()
    assert rel.version == "9.9.9" and rel.asset_name == "PO-Translator-Setup-9.9.9.exe"
    assert "исправления" in rel.notes
    path = updater.download(rel, tmp_path)
    assert path.read_bytes() == SETUP

    fake_github["setup"] = SETUP[:-1] + b"X"          # подменённый файл
    with pytest.raises(updater.UpdateError, match="Контрольная сумма"):
        updater.download(rel, tmp_path)
    fake_github["setup"] = SETUP[:10]                  # оборванная загрузка
    with pytest.raises(updater.UpdateError, match="обрывается"):
        updater.download(rel, tmp_path)


def test_download_resumes_after_cut(fake_github, tmp_path):
    """Связь оборвалась на середине — скачивание продолжается с того же места."""
    fake_github["release"] = release_json(fake_github["port"])
    fake_github["cut"] = True
    path = updater.download(updater.check(), tmp_path)
    assert path.read_bytes() == SETUP
    assert fake_github["ranges"] and fake_github["ranges"][0] > 0
    assert not list(tmp_path.glob("*.part"))


def test_no_releases_and_no_network(fake_github, monkeypatch):
    with pytest.raises(updater.UpdateError, match="ещё нет"):
        updater.check()
    monkeypatch.setenv("PO_TRANSLATOR_UPDATE_URL", "http://127.0.0.1:1/latest")
    with pytest.raises(updater.UpdateError, match="Нет связи"):
        updater.check()


def test_settings_api(fake_github, tmp_path):
    client = TestClient(create_app(tmp_path / "data"))
    assert client.get("/api/health").json() == {"app": "PO Translator", "version": __version__}
    page = client.get("/settings").text
    assert f"Версия {__version__}" in page and "запущена из исходников" in page

    fake_github["release"] = release_json(fake_github["port"])
    res = client.get("/api/update/check").json()
    assert res["ok"] and res["newer"] and res["release"]["version"] == "9.9.9"
    assert "upd-dot" in client.get("/").text            # значок «есть обновление» у «Настроек»
    # из исходников ставить нельзя — только сообщить
    r = client.post("/api/update/install")
    assert r.status_code == 400 and "исходников" in r.json()["error"]

    fake_github["release"] = release_json(fake_github["port"], tag=f"v{__version__}")
    assert client.get("/api/update/check").json()["newer"] is False
    assert "upd-dot" not in client.get("/").text
    # закрыть можно только программу, запущенную через run.py
    assert client.post("/api/quit").status_code == 400
    # «показать окно» без окна ничего не ломает; с окном — вызывает его
    assert client.post("/api/show").json() == {"ok": True}
    shown = []
    client.app.state.show_window = lambda: shown.append(1)
    client.post("/api/show")
    assert shown == [1]
