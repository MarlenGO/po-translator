"""Запуск PO Translator как обычной программы Windows — в собственном окне, без браузера.

Внутри программа поднимает свой сервер на свободном порту только для этого компьютера
и показывает интерфейс в окне (движок WebView2, он есть в каждой Windows 10/11).
Закрыли окно — программа завершилась.

- если программа уже запущена — второе окно не открывается, а всплывает первое;
- в установленной версии (без консоли) журнал пишется в data/logs/app.log;
- раз в запуск тихо проверяется, есть ли новая версия на GitHub (значок у «Настроек»).

PO_TRANSLATOR_NO_WINDOW=1 — только сервер, без окна (для проверок сборки);
PO_TRANSLATOR_PORT — постоянный порт вместо свободного.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

HOST = "127.0.0.1"
FROZEN = bool(getattr(sys, "frozen", False))
TITLE = "PO Translator"


def message(text: str) -> None:
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x40)
    else:
        print(text)


def free_port() -> int:
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def call_running(port: int, path: str, method: str = "GET") -> dict | None:
    """Обращение к уже запущенной копии программы. None — её нет."""
    try:
        req = urllib.request.Request(f"http://{HOST}:{port}{path}", method=method)
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — порт свободен или там не мы
        return None


def setup_log(data_dir: Path) -> None:
    """В .exe без консоли sys.stdout = None — пишем журнал в файл."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "app.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    log.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} запуск ===\n")
    sys.stdout = sys.stderr = log


def main() -> None:
    from app.main import default_data_dir

    data_dir = default_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    instance_file = data_dir / "instance.json"

    # Программа уже открыта — показываем её окно и выходим
    try:
        old_port = json.loads(instance_file.read_text(encoding="utf-8"))["port"]
    except Exception:  # noqa: BLE001 — файла нет или он испорчен
        old_port = None
    if old_port:
        health = call_running(old_port, "/api/health")
        if health and health.get("app") == TITLE:
            call_running(old_port, "/api/show", "POST")
            return

    import uvicorn

    from app import updater
    from app.main import create_app

    setup_log(data_dir)
    port = int(os.environ.get("PO_TRANSLATOR_PORT") or free_port())
    url = f"http://{HOST}:{port}/"
    app = create_app(data_dir)
    config = uvicorn.Config(app, host=HOST, port=port, log_level="warning",
                            log_config=None if FROZEN else uvicorn.config.LOGGING_CONFIG)
    server = uvicorn.Server(config)
    instance_file.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")

    def check_updates() -> None:
        try:
            rel = updater.check()
            if updater.is_newer(rel.version):
                app.state.update_info = rel.to_dict()
        except Exception:  # noqa: BLE001 — нет интернета и т.п.: молча
            pass

    threading.Thread(target=check_updates, daemon=True).start()

    if os.environ.get("PO_TRANSLATOR_NO_WINDOW"):
        app.state.shutdown = lambda: setattr(server, "should_exit", True)
        print(f"PO Translator (без окна): {url}")
        server.run()
        return

    import webview

    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):                      # ждём, пока сервер поднимется
        if server.started:
            break
        time.sleep(0.05)

    webview.settings["ALLOW_DOWNLOADS"] = True              # «Скачать» → окно «Сохранить как»
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True  # Яндекс Переводчик, GitHub — в браузере
    window = webview.create_window(TITLE, url, width=1360, height=860, min_size=(960, 620),
                                   text_select=True)

    def show_window() -> None:
        window.restore()
        window.show()
        window.on_top = True                  # поднять поверх остальных окон и вернуть как было
        window.on_top = False

    app.state.show_window = show_window
    app.state.shutdown = window.destroy        # «Закрыть программу» и обновление закрывают окно

    # private_mode=False — окно помнит свои настройки (фильтры, свёрнутые блоки) между запусками
    webview.start(private_mode=False, storage_path=str(data_dir / "window"))

    server.should_exit = True                 # окно закрыли — останавливаем сервер
    try:
        instance_file.unlink()
    except OSError:
        pass
    time.sleep(0.5)
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 — в программе без консоли ошибку иначе не увидеть
        if sys.stderr is not None:
            import traceback
            traceback.print_exc()
        message(f"PO Translator не смог запуститься:\n{exc}")
        raise
