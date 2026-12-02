@echo off
rem Build installer: dist\PO-Translator-Setup-<version>.exe  (see README)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first - it creates .venv
    exit /b 1
)
".venv\Scripts\python.exe" packaging\build.py %*
