"""Починка синтаксиса .po: кавычки и экранирование.

То, что раньше искалось регулярками в Sublime Text: неэкранированные кавычки
внутри строки, потерянная закрывающая или открывающая кавычка, одиночный
обратный слеш. Чиним только то, что однозначно, и возвращаем список
изменений «было → стало» по номерам строк.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_KEYWORD = r"(?:msgctxt|msgid_plural|msgid|msgstr\[\d+\]|msgstr)"
_LINE_RE = re.compile(rf'^(?P<prefix>(?:#~\s*|#\|\s*)?(?:{_KEYWORD}\s+)?)(?P<rest>.*?)\s*$')
_VALID_STRING_RE = re.compile(r'^"(?:[^"\\]|\\[\\"ntrabfv]|\\[0-7]{1,3}|\\x[0-9A-Fa-f]+)*"$')
_VALID_ESC = set('\\"ntrabfv01234567x')


@dataclass
class Repair:
    line: int
    old: str
    new: str
    why: str


def _escape_inner(inner: str) -> str:
    """Экранировать " и одиночные \\ внутри содержимого строки."""
    out = []
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == "\\":
            nxt = inner[i + 1:i + 2]
            if nxt and nxt in _VALID_ESC:
                out.append(inner[i:i + 2])
                i += 2
                continue
            out.append("\\\\")
            i += 1
            continue
        if ch == '"':
            out.append('\\"')
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _is_string_context(prefix: str, rest: str, in_string: bool) -> bool:
    return bool(prefix.strip()) or (in_string and rest.startswith('"')) or in_string


def repair_po_text(text: str) -> tuple[str, list[Repair]]:
    lines = text.split("\n")
    repairs: list[Repair] = []
    in_string = False  # предыдущая строка — часть msgid/msgstr (значит, может идти продолжение)
    for no, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            in_string = False
            continue
        if stripped.startswith("#") and not stripped.startswith(("#~", "#|")):
            in_string = False
            continue
        m = _LINE_RE.match(line)
        prefix, rest = m.group("prefix"), m.group("rest")
        has_keyword = bool(re.search(_KEYWORD, prefix))
        if not has_keyword and not in_string:
            continue  # непонятная строка вне записи — не трогаем, покажет проверка
        if not has_keyword and not rest.startswith('"') and not rest.endswith('"'):
            continue  # голый текст без кавычек — неоднозначно
        in_string = True
        if _VALID_STRING_RE.match(rest):
            continue
        why = []
        body = rest
        if not body.startswith('"'):
            body = '"' + body
            why.append("добавлена открывающая кавычка")
        if len(body) < 2 or not body.endswith('"') or body.endswith('\\"') and not body.endswith('\\\\"'):
            body = body + '"'
            why.append("добавлена закрывающая кавычка")
        inner = body[1:-1]
        fixed_inner = _escape_inner(inner)
        if fixed_inner != inner:
            why.append("экранированы кавычки или обратный слеш внутри строки")
        new_line = prefix + '"' + fixed_inner + '"'
        if new_line != line and _VALID_STRING_RE.match('"' + fixed_inner + '"'):
            lines[no - 1] = new_line
            repairs.append(Repair(no, line, new_line, ", ".join(why) or "исправлены кавычки"))
    return "\n".join(lines), repairs
