"""Сборка установщика: dist/PO-Translator-Setup-<версия>.exe

    .venv\\Scripts\\python packaging\\build.py           — тесты, .exe, установщик
    .venv\\Scripts\\python packaging\\build.py --no-tests

Нужны: Inno Setup 6 или 7 (https://jrsoftware.org/isdl.php), pyinstaller и pillow
(ставятся сами в .venv).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def run(*args: str) -> None:
    print("»", " ".join(args), flush=True)
    subprocess.run(args, cwd=ROOT, check=True)


def find_iscc() -> str:
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(local) / "Programs/Inno Setup 7/ISCC.exe",
        Path(local) / "Programs/Inno Setup 6/ISCC.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 7/ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6/ISCC.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    sys.exit("Не найден Inno Setup (ISCC.exe). Установите его: https://jrsoftware.org/isdl.php")


def main() -> None:
    sys.path.insert(0, str(ROOT))
    from app.version import __version__ as version
    print(f"=== PO Translator {version} ===")
    run(PY, "-m", "pip", "install", "-q", "pyinstaller", "pillow")
    if "--no-tests" not in sys.argv:
        run(PY, "-m", "pytest", "-q")
    run(PY, "packaging/make_icon.py")
    run(PY, "packaging/make_version_info.py", version)
    run(PY, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", "dist", "--workpath", "build",
        "packaging/po-translator.spec")
    run(find_iscc(), "/Qp", f"/DAppVersion={version}", "packaging/installer.iss")
    setup = ROOT / "dist" / f"PO-Translator-Setup-{version}.exe"
    print(f"\nГотово: {setup} ({setup.stat().st_size / 1024 / 1024:.1f} МБ)")


if __name__ == "__main__":
    main()
