"""Формальная проверка .po-файла (аналог `msgfmt --check`).

Если в системе есть msgfmt (например, из Git for Windows) — используем его.
Если нет — работает встроенная проверка синтаксиса.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import polib

from .po_io import entry_key, parse_po_text

_GIT_MSGFMT = [
    r"C:\Program Files\Git\usr\bin\msgfmt.exe",
    r"C:\Program Files (x86)\Git\usr\bin\msgfmt.exe",
]


def find_msgfmt() -> str | None:
    found = shutil.which("msgfmt")
    if found:
        return found
    for candidate in _GIT_MSGFMT:
        if os.path.exists(candidate):
            return candidate
    return None


@dataclass
class ValidationResult:
    tool: str                       # "msgfmt" или "встроенная проверка"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_with_msgfmt(path: str | Path, msgfmt: str) -> ValidationResult:
    res = ValidationResult(tool="msgfmt --check")
    proc = subprocess.run(
        [msgfmt, "--check", "-o", os.devnull, str(path)],
        capture_output=True, timeout=60,
    )
    output = proc.stderr.decode("utf-8", "replace")
    name = str(path)
    for line in output.splitlines():
        line = line.replace(name, "файл").strip()
        if not line:
            continue
        if "warning" in line.lower():
            # Отсутствующие необязательные поля заголовка — не проблема для ELMA365.
            if "header field" in line and "missing" in line:
                continue
            res.warnings.append(line)
        else:
            res.errors.append(line)
    if proc.returncode != 0 and not res.errors:
        res.errors.append(f"msgfmt завершился с кодом {proc.returncode}")
    return res


# --- встроенная проверка ---------------------------------------------------- #

_KEYWORD_RE = re.compile(
    r'^(?:#~ )?(msgctxt|msgid|msgid_plural|msgstr|msgstr\[\d+\])\s+(".*")\s*$'
)
_CONT_RE = re.compile(r'^(?:#~ )?(".*")\s*$')
_VALID_STRING_RE = re.compile(r'^"(?:[^"\\]|\\[\\"ntrabfv]|\\[0-7]{1,3}|\\x[0-9A-Fa-f]+)*"$')


def _check_syntax(text: str) -> list[str]:
    errors = []
    for no, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or (stripped.startswith("#") and not stripped.startswith("#~")):
            continue
        m = _KEYWORD_RE.match(stripped) or _CONT_RE.match(stripped)
        if not m:
            errors.append(f"Строка {no}: непонятная строка: {stripped[:80]}")
            continue
        quoted = m.groups()[-1]
        if not _VALID_STRING_RE.match(quoted):
            errors.append(
                f"Строка {no}: непарные или неэкранированные кавычки / неверная "
                f"escape-последовательность: {stripped[:80]}"
            )
    return errors


def _check_entries(po: polib.POFile) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    seen: set[str] = set()
    for entry in po:
        if entry.obsolete:
            continue
        key = entry_key(entry)
        if key in seen:
            errors.append(f"Повторяющаяся запись: msgid «{entry.msgid[:60]}»")
        seen.add(key)
        if entry.msgid == "":
            continue
        values = list(entry.msgstr_plural.values()) if entry.msgid_plural else [entry.msgstr]
        for value in values:
            if not value:
                continue
            if entry.msgid.startswith("\n") != value.startswith("\n"):
                errors.append(f"«{entry.msgid[:60]}»: перевод и оригинал по-разному начинаются с \\n")
            if entry.msgid.endswith("\n") != value.endswith("\n"):
                errors.append(f"«{entry.msgid[:60]}»: перевод и оригинал по-разному заканчиваются на \\n")
    return errors, warnings


def validate_builtin(path: str | Path) -> ValidationResult:
    res = ValidationResult(tool="встроенная проверка")
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        res.errors.append("Файл не в кодировке UTF-8.")
        return res
    res.errors += _check_syntax(text)
    try:
        po = parse_po_text(text)
    except Exception as exc:  # noqa: BLE001
        res.errors.append(f"Файл не разбирается как .po: {exc}")
        return res
    if not text.isascii():
        ct = po.metadata.get("Content-Type", "")
        if "charset=utf-8" not in ct.lower().replace(" ", ""):
            res.errors.append(
                "В файле есть не-ASCII символы, но в заголовке не указана кодировка "
                "(Content-Type: text/plain; charset=UTF-8)."
            )
    errs, warns = _check_entries(po)
    res.errors += errs
    res.warnings += warns
    return res


def validate_po(path: str | Path, use_msgfmt: bool = True) -> ValidationResult:
    msgfmt = find_msgfmt() if use_msgfmt else None
    if msgfmt:
        return validate_with_msgfmt(path, msgfmt)
    return validate_builtin(path)
