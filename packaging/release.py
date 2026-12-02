"""Выпуск новой версии на GitHub (после этого программы у всех предложат обновиться).

    1. поменяйте __version__ в app/version.py (например, 1.0.1);
    2. .venv\\Scripts\\python packaging\\release.py "Что нового: ..."

Скрипт проверит, что всё закоммичено, соберёт установщик (с тестами), отправит код
на GitHub и создаст выпуск v<версия> с файлом PO-Translator-Setup-<версия>.exe.
Нужен вход в GitHub CLI: gh auth login.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str, capture: bool = False) -> str:
    print("»", " ".join(args), flush=True)
    res = subprocess.run(args, cwd=ROOT, check=True, text=True, encoding="utf-8",
                         capture_output=capture)
    return res.stdout if capture else ""


def main() -> None:
    sys.path.insert(0, str(ROOT))
    from app.version import GITHUB_REPO, __version__ as version
    tag = f"v{version}"
    notes = sys.argv[1] if len(sys.argv) > 1 else f"PO Translator {version}"

    if run("git", "status", "--porcelain", capture=True).strip():
        sys.exit("Есть незакоммиченные изменения — сначала сделайте коммит.")
    tags = run("gh", "release", "list", "--repo", GITHUB_REPO, "--json", "tagName", "--jq", ".[].tagName",
               capture=True).split()
    if tag in tags:
        sys.exit(f"Выпуск {tag} уже есть. Увеличьте __version__ в app/version.py.")

    run(sys.executable, "packaging/build.py")
    setup = ROOT / "dist" / f"PO-Translator-Setup-{version}.exe"
    run("git", "push", "origin", "HEAD")
    run("gh", "release", "create", tag, str(setup), "--repo", GITHUB_REPO,
        "--title", f"PO Translator {version}", "--notes", notes)
    print(f"\nГотово: https://github.com/{GITHUB_REPO}/releases/tag/{tag}")


if __name__ == "__main__":
    main()
