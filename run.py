"""Запуск PO Translator: поднимает локальный сервер и открывает браузер.

Работает и из исходников (run.bat), и как установленная программа (PO Translator.exe):
- если программа уже запущена — просто открывает её страницу в браузере;
- если порт занят чем-то другим — показывает понятное сообщение;
- в установленной версии (без консоли) пишет журнал в data/logs/app.log;
- раз в запуск тихо проверяет, есть ли новая версия на GitHub (значок у «Настроек»).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("PO_TRANSLATOR_PORT", "8765"))
URL = f"http://localhost:{PORT}"
FROZEN = bool(getattr(sys, "frozen", False))


def message(text: str, title: str = "PO Translator") -> None:
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    else:
        print(text)


def running_app() -> dict | None:
    """Что отвечает на нашем порту: {'app': 'PO Translator', ...} или None."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{PORT}/api/health", timeout=1.5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — порт свободен или там не мы
        return None


def port_busy() -> bool:
    import socket
    with socket.socket() as s:
        return s.connect_ex((HOST, PORT)) == 0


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
    other = running_app()
    if other and other.get("app") == "PO Translator":
        webbrowser.open(URL)          # уже запущена — просто показываем
        return
    if port_busy():
        message(f"Порт {PORT} занят другой программой, поэтому PO Translator не может запуститься.\n"
                "Закройте ту программу или перезагрузите компьютер.")
        return

    import uvicorn

    from app import updater
    from app.main import create_app, default_data_dir

    data_dir = default_data_dir()
    setup_log(data_dir)
    app = create_app(data_dir)
    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="warning",
                            log_config=None if FROZEN else uvicorn.config.LOGGING_CONFIG)
    server = uvicorn.Server(config)
    app.state.shutdown = lambda: setattr(server, "should_exit", True)

    def check_updates() -> None:
        try:
            rel = updater.check()
            if updater.is_newer(rel.version):
                app.state.update_info = rel.to_dict()
        except Exception:  # noqa: BLE001 — нет интернета и т.п.: молча
            pass

    threading.Thread(target=check_updates, daemon=True).start()
    if not os.environ.get("PO_TRANSLATOR_NO_BROWSER"):      # для проверок сборки
        threading.Timer(1.2, lambda: webbrowser.open(URL)).start()
    if not FROZEN:
        print(f"PO Translator запущен: {URL}")
        print("Чтобы остановить — закройте это окно или нажмите Ctrl+C.")
    server.run()


if __name__ == "__main__":
    main()
