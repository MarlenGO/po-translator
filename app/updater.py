"""Автообновление через GitHub Releases.

1. check()   — спрашивает GitHub о последнем выпуске и сравнивает его версию с нашей;
2. download() — скачивает установщик PO-Translator-Setup-<версия>.exe во временную папку
               и сверяет размер и SHA-256 (если GitHub его сообщает);
3. run_installer() — запускает установщик в тихом режиме. Он сам закрывает программу,
               заменяет файлы и запускает новую версию. Данные (папка data) не трогаются.

Обновление работает только в установленной программе (.exe). При запуске из
исходников (run.bat) кнопка лишь сообщает о новой версии.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from .version import GITHUB_REPO, __version__

USER_AGENT = "PO-Translator-Updater"
TIMEOUT = 15


class UpdateError(Exception):
    """Понятная пользователю ошибка обновления."""


@dataclass
class Release:
    version: str
    tag: str
    notes: str
    published: str
    page_url: str
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    sha256: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.10' → (1, 2, 10). Нечисловые хвосты («-beta») отбрасываются."""
    nums = re.findall(r"\d+", (text or "").split("-")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def is_installed() -> bool:
    """Запущена установленная программа (собранный .exe), а не исходники."""
    return bool(getattr(sys, "frozen", False))


def releases_url() -> str:
    # PO_TRANSLATOR_UPDATE_URL — для проверки обновления на тестовом сервере
    return os.environ.get("PO_TRANSLATOR_UPDATE_URL") or \
        f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 — только https GitHub
        return resp.read()


def parse_release(data: dict) -> Release:
    tag = data.get("tag_name") or ""
    rel = Release(version=".".join(map(str, parse_version(tag))), tag=tag,
                  notes=(data.get("body") or "").strip(), published=(data.get("published_at") or "")[:10],
                  page_url=data.get("html_url") or "")
    for asset in data.get("assets") or []:
        name = asset.get("name") or ""
        if name.lower().endswith(".exe") and "setup" in name.lower():
            rel.asset_name = name
            rel.asset_url = asset.get("browser_download_url") or ""
            rel.asset_size = int(asset.get("size") or 0)
            digest = asset.get("digest") or ""
            rel.sha256 = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
            break
    return rel


def check() -> Release:
    try:
        data = json.loads(_get(releases_url()).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("На GitHub ещё нет ни одного выпуска.") from exc
        raise UpdateError(f"GitHub ответил ошибкой {exc.code}. Попробуйте позже.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError("Нет связи с GitHub. Проверьте интернет и попробуйте ещё раз.") from exc
    except ValueError as exc:
        raise UpdateError("GitHub прислал непонятный ответ.") from exc
    return parse_release(data)


def download(rel: Release, folder: Path | None = None) -> Path:
    if not rel.asset_url:
        raise UpdateError("В выпуске нет установщика (PO-Translator-Setup-….exe).")
    folder = Path(folder or Path(tempfile.gettempdir()) / "po-translator-update")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / re.sub(r"[^\w.\-]", "_", rel.asset_name or "setup.exe")
    part = target.with_suffix(target.suffix + ".part")
    part.unlink(missing_ok=True)
    _download_resumable(rel.asset_url, part, rel.asset_size)
    content = part.read_bytes()
    if rel.asset_size and len(content) != rel.asset_size:
        part.unlink(missing_ok=True)
        raise UpdateError("Установщик скачался не полностью. Попробуйте ещё раз.")
    if rel.sha256 and hashlib.sha256(content).hexdigest().lower() != rel.sha256.lower():
        part.unlink(missing_ok=True)
        raise UpdateError("Контрольная сумма установщика не совпала — обновление отменено.")
    part.replace(target)
    return target


DOWNLOAD_ATTEMPTS = 6
CHUNK = 256 * 1024


def _download_resumable(url: str, part: Path, size: int) -> None:
    """Скачивание частями: при обрыве связи продолжаем с того же места (HTTP Range).

    Корпоративные сети и прокси нередко рвут длинные загрузки — без докачки
    17-мегабайтный установщик может не скачаться никогда.
    """
    last_error: Exception | None = None
    for _ in range(DOWNLOAD_ATTEMPTS):
        have = part.stat().st_size if part.exists() else 0
        if size and have >= size:
            return
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
                # сервер без поддержки Range прислал файл целиком — начинаем заново
                mode = "ab" if have and resp.status == 206 else "wb"
                with open(part, mode) as fh:
                    while True:
                        chunk = resp.read(CHUNK)
                        if not chunk:
                            break
                        fh.write(chunk)
            if not size or part.stat().st_size >= size:
                return
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            last_error = exc
    raise UpdateError("Не удалось скачать обновление: связь всё время обрывается. Проверьте интернет "
                      "или скачайте установщик вручную со страницы выпуска.") from last_error


def run_installer(path: Path) -> None:
    """Тихая установка поверх. Установщик закроет программу и запустит новую версию."""
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                      "/SP-"], creationflags=flags, close_fds=True)
