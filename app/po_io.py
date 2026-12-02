"""Чтение и запись .po-файлов.

Чтение делает polib. Запись — собственная, потому что polib переносит
длинные строки по символам, а ELMA365 (как и GNU gettext) — по байтам UTF-8.
Свой «писатель» даёт байт-в-байт тот же файл для неизменённых записей,
поэтому в diff видны только реальные правки.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import polib

from .languages import plural_forms_for

# Ширина строки, при которой ELMA365 / GNU gettext переносит текст (в байтах UTF-8).
WRAP_WIDTH = 80

# Разделитель контекста и msgid в ключе (так же делает сам gettext).
CTX_SEP = "\x04"


# --------------------------------------------------------------------------- #
# Ключи записей
# --------------------------------------------------------------------------- #

def make_key(msgctxt: str | None, msgid: str) -> str:
    """Ключ строки = msgctxt + msgid. Без контекста — просто msgid."""
    return f"{msgctxt}{CTX_SEP}{msgid}" if msgctxt else msgid


def entry_key(entry: polib.POEntry) -> str:
    return make_key(entry.msgctxt, entry.msgid)


def split_key(key: str) -> tuple[str | None, str]:
    if CTX_SEP in key:
        ctx, msgid = key.split(CTX_SEP, 1)
        return ctx, msgid
    return None, key


def translatable_entries(po: polib.POFile):
    """Записи, которые переводятся: без заголовка и без устаревших (#~)."""
    for entry in po:
        if entry.obsolete or entry.msgid == "":
            continue
        yield entry


# --------------------------------------------------------------------------- #
# Чтение
# --------------------------------------------------------------------------- #

class PoReadError(Exception):
    """Файл не удалось прочитать как .po."""


def load_po(path: str | Path) -> polib.POFile:
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise PoReadError(f"Не удалось открыть файл: {exc}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PoReadError(
            "Файл не в кодировке UTF-8. ELMA365 выгружает .po в UTF-8 — "
            "проверьте, что загружен правильный файл."
        ) from exc
    return parse_po_text(text)


def parse_po_text(text: str) -> polib.POFile:
    try:
        # wrapwidth здесь не важен — запись делаем сами.
        return polib.pofile(text, encoding="utf-8")
    except (OSError, ValueError, IndexError) as exc:
        raise PoReadError(f"Файл не похож на корректный .po: {exc}") from exc


def has_header(po: polib.POFile) -> bool:
    return bool(po.metadata) or bool(po.header)


# --------------------------------------------------------------------------- #
# Заголовок
# --------------------------------------------------------------------------- #

def set_language_header(po: polib.POFile, lang: str, project: str = "") -> None:
    """Проставляет заголовок для перевода на язык `lang`.

    Если заголовок уже был — меняем только Language / Plural-Forms /
    PO-Revision-Date и при необходимости добавляем кодировку. Если заголовка
    не было (типичная выгрузка ELMA365) — создаём стандартный: без него
    msgfmt не принимает не-ASCII текст.
    """
    md = po.metadata
    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M%z")
    if not md:
        md["Project-Id-Version"] = project or "ELMA365"
        md["PO-Revision-Date"] = now
        md["Language"] = lang
        md["MIME-Version"] = "1.0"
        md["Content-Type"] = "text/plain; charset=UTF-8"
        md["Content-Transfer-Encoding"] = "8bit"
        pf = plural_forms_for(lang)
        if pf:
            md["Plural-Forms"] = pf
        md["X-Generator"] = "PO Translator"
        return
    md["Language"] = lang
    if "PO-Revision-Date" in md:
        md["PO-Revision-Date"] = now
    md.setdefault("MIME-Version", "1.0")
    ct = md.get("Content-Type", "")
    if "charset=" not in ct:
        md["Content-Type"] = "text/plain; charset=UTF-8"
    else:
        md["Content-Type"] = re.sub(r"charset=[^;\s]*", "charset=UTF-8", ct)
    md.setdefault("Content-Transfer-Encoding", "8bit")
    pf = plural_forms_for(lang)
    if pf:
        md["Plural-Forms"] = pf


def nplurals(lang: str) -> int:
    """Число форм множественного числа для языка перевода."""
    m = re.search(r"nplurals\s*=\s*(\d+)", plural_forms_for(lang))
    return int(m.group(1)) if m else 2


# --------------------------------------------------------------------------- #
# Запись
# --------------------------------------------------------------------------- #

def escape(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )


def _blen(s: str) -> int:
    return len(s.encode("utf-8"))


_TOKEN_RE = re.compile(r".*?(?:\\n| |$)")
_LINE_RE = re.compile(r".*?(?:\\n|$)")


def format_string(keyword: str, value: str, prefix: str = "", wrap: bool = True) -> list[str]:
    """Строки .po для `keyword "value"` с переносом как в ELMA365/gettext.

    wrap=False — длинный текст не делится по ширине 80: сначала `keyword ""`,
    затем весь текст одной строкой (делится только после "\\n"). ELMA365 так читает.
    """
    e = escape(value)
    # "\n" где-то кроме самого конца строки — всегда пишем в несколько строк
    has_inner_newline = "\\n" in (e[:-2] if e.endswith("\\n") else e)
    if _blen(prefix + keyword) + 3 + _blen(e) <= WRAP_WIDTH and not has_inner_newline:
        return [f'{prefix}{keyword} "{e}"']
    if not wrap:
        parts = [part for part in _LINE_RE.findall(e) if part]
        return [f'{prefix}{keyword} ""'] + [f'{prefix}"{part}"' for part in parts]
    tokens = [t for t in _TOKEN_RE.findall(e) if t]
    lines: list[str] = []
    cur = ""
    for tok in tokens:
        if cur and _blen(prefix) + _blen(cur) + _blen(tok) + 2 > WRAP_WIDTH:
            lines.append(cur)
            cur = ""
        cur += tok
        if tok.endswith("\\n"):
            lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    return [f'{prefix}{keyword} ""'] + [f'{prefix}"{line}"' for line in lines]


def _comment_lines(marker: str, text: str) -> list[str]:
    out = []
    for line in text.split("\n"):
        out.append(f"{marker} {line}" if line else marker)
    return out


def _occurrence_lines(occurrences) -> list[str]:
    refs = [f"{f}:{ln}" if ln else f for f, ln in occurrences]
    lines, cur = [], "#:"
    for ref in refs:
        if len(cur) > 2 and len(cur) + 1 + len(ref) > WRAP_WIDTH - 1:
            lines.append(cur)
            cur = "#:"
        cur += " " + ref
    if len(cur) > 2:
        lines.append(cur)
    return lines


def format_entry(entry: polib.POEntry, wrap_msgstr: bool = True) -> list[str]:
    out: list[str] = []
    if entry.tcomment:
        out += _comment_lines("#", entry.tcomment)
    if entry.comment:
        out += _comment_lines("#.", entry.comment)
    if entry.occurrences:
        out += _occurrence_lines(entry.occurrences)
    if entry.flags:
        out.append("#, " + ", ".join(entry.flags))
    if entry.previous_msgctxt is not None:
        out += format_string("msgctxt", entry.previous_msgctxt, "#| ")
    if entry.previous_msgid is not None:
        out += format_string("msgid", entry.previous_msgid, "#| ")
    if entry.previous_msgid_plural is not None:
        out += format_string("msgid_plural", entry.previous_msgid_plural, "#| ")

    p = "#~ " if entry.obsolete else ""
    if entry.msgctxt is not None:
        out += format_string("msgctxt", entry.msgctxt, p)
    out += format_string("msgid", entry.msgid, p)
    if entry.msgid_plural:
        out += format_string("msgid_plural", entry.msgid_plural, p)
        forms = entry.msgstr_plural or {0: "", 1: ""}
        for idx in sorted(forms, key=int):
            out += format_string(f"msgstr[{idx}]", forms[idx], p, wrap=wrap_msgstr)
    else:
        out += format_string("msgstr", entry.msgstr, p, wrap=wrap_msgstr)
    return out


def format_header(po: polib.POFile) -> list[str]:
    out: list[str] = []
    if po.header:
        out += _comment_lines("#", po.header)
    if po.metadata_is_fuzzy:
        out.append("#, fuzzy")
    out.append('msgid ""')
    meta = "".join(f"{k}: {v}\n" for k, v in po.metadata.items())
    out += format_string("msgstr", meta)
    return out


def po_to_string(po: polib.POFile, wrap_msgstr: bool = True) -> str:
    blocks: list[list[str]] = []
    if has_header(po):
        blocks.append(format_header(po))
    for entry in po:
        if entry.msgid == "" and not entry.obsolete and not entry.msgctxt:
            continue  # заголовок уже записан
        blocks.append(format_entry(entry, wrap_msgstr))
    return "\n\n".join("\n".join(b) for b in blocks) + "\n"


def save_po(po: polib.POFile, path: str | Path, wrap_msgstr: bool = True) -> None:
    """Сохраняет .po в UTF-8 с переводами строк LF (как у ELMA365).

    wrap_msgstr=False — переводы пишутся без переноса по ширине (одной строкой).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(po_to_string(po, wrap_msgstr))


# --------------------------------------------------------------------------- #
# Переводы из готовых .po
# --------------------------------------------------------------------------- #

def is_translated(entry: polib.POEntry) -> bool:
    if "fuzzy" in entry.flags:
        return False
    if entry.msgid_plural:
        return bool(entry.msgstr_plural) and all(v for v in entry.msgstr_plural.values())
    return bool(entry.msgstr)


def existing_translations(po: polib.POFile) -> dict[str, dict]:
    """Ключ → {"msgstr": ..., "msgstr_plural": {...}} для переведённых записей."""
    result = {}
    for entry in translatable_entries(po):
        if is_translated(entry):
            result[entry_key(entry)] = {
                "msgstr": entry.msgstr,
                "msgstr_plural": {int(k): v for k, v in entry.msgstr_plural.items()},
            }
    return result
