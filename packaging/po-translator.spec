# -*- mode: python ; coding: utf-8 -*-
# Сборка PO Translator.exe (папка dist/PO Translator). Запуск: build.bat
from PyInstaller.utils.hooks import collect_submodules

ROOT = SPECPATH + "/.."

a = Analysis(
    [ROOT + "/run.py"],
    pathex=[ROOT],
    datas=[
        (ROOT + "/app/templates", "app/templates"),
        (ROOT + "/app/static", "app/static"),
    ],
    hiddenimports=collect_submodules("uvicorn") + collect_submodules("app") + ["multipart", "python_multipart", "webview.platforms.edgechromium", "webview.platforms.winforms", "clr"],
    excludes=["tkinter", "pytest", "PIL", "PyInstaller", "IPython", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PO Translator",
    console=False,               # без чёрного окна — у программы своё окно
    icon=SPECPATH + "/icon.ico",
    version=SPECPATH + "/version_info.txt",
)
coll = COLLECT(exe, a.binaries, a.datas, name="PO Translator")
