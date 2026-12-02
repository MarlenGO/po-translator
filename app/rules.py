"""Правила проверки перевода (этап 2).

Каждое правило — функция `(source, translation, ctx) -> list[Issue]`,
зарегистрированная декоратором @rule. Чтобы добавить проверку, достаточно
написать новую функцию с декоратором — экран проверки подхватит её сам.

Issue.fix — исправленный перевод, если ошибку можно исправить надёжно
(автоматически), иначе None. Исправление касается только своей проблемы.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

ERROR = "error"
WARNING = "warning"


@dataclass
class Issue:
    rule: str
    level: str
    message: str
    fix: str | None = None


@dataclass
class Context:
    lang: str = ""
    fuzzy: bool = False


@dataclass
class Rule:
    id: str
    title: str          # короткое название для фильтра и сводки
    level: str          # уровень по умолчанию
    func: Callable
    order: int = 0


RULES: dict[str, Rule] = {}


def rule(rule_id: str, title: str, level: str):
    def wrap(func):
        RULES[rule_id] = Rule(rule_id, title, level, func, order=len(RULES))
        return func
    return wrap


# --------------------------------------------------------------------------- #
# Разбор переменных, тегов, скобок
# --------------------------------------------------------------------------- #

_PRINTF_RE = re.compile(r"%(?:\([A-Za-z_]\w*\))?(?:\d+\$)?[-+0#]*\d*(?:\.\d+)?[sdifuxXeEgGc]")
_TAG_RE = re.compile(r"<\s*/?\s*[A-Za-z][\w:-]*(?:\s[^<>]*?)?\s*/?\s*>")


def _matching_brace(text: str, start: int) -> int:
    """Индекс закрывающей «}» для «{» в позиции start (с учётом вложенности) или -1."""
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    return -1


def placeholders(text: str) -> list[tuple[int, int, str]]:
    """Переменные в тексте: {$x}, {{x}}, ${x}, {DateTime(...)}, %s, %(name)s …

    Возвращает (начало, конец, текст) по порядку. Вложенные фигурные скобки
    считаются одной переменной: {DateTime("DD.MM",{$date})}.
    """
    found: list[tuple[int, int, str]] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "{" or (ch == "$" and text[i + 1:i + 2] == "{"):
            brace = i if ch == "{" else i + 1
            end = _matching_brace(text, brace)
            if end != -1:
                inner = text[brace + 1:end].strip()
                # «{ }» или обычный текст в скобках вроде «{пример}» с пробелами — тоже
                # переменная: в ELMA365 фигурные скобки служат только для подстановок.
                if inner:
                    found.append((i, end + 1, text[i:end + 1]))
                i = end + 1
                continue
        if ch == "%":
            m = _PRINTF_RE.match(text, i)
            if m:
                found.append((m.start(), m.end(), m.group(0)))
                i = m.end()
                continue
            if text[i + 1:i + 2] == "%":
                i += 2
                continue
        i += 1
    return found


def tags(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(0)) for m in _TAG_RE.finditer(text)]


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _tag_norm(tag: str) -> str:
    """<br/>, <br />, < br>, <BR> — один и тот же тег."""
    m = re.match(r"<\s*(/?)\s*([A-Za-z][\w:-]*)", tag)
    name = (m.group(2) if m else tag).lower()
    return ("/" if m and m.group(1) else "") + name


def _compare_tokens(src: list[str], tr: list[str], norm) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Сравнить списки: (потеряны, лишние, пары «изменена»: (как в оригинале, как в переводе))."""
    missing = list((Counter(src) - Counter(tr)).elements())
    extra = list((Counter(tr) - Counter(src)).elements())
    pairs: list[tuple[str, str]] = []
    # 1) отличаются только пробелами/регистром тега — точно та же переменная
    for m in list(missing):
        for e in extra:
            if norm(m) == norm(e):
                pairs.append((m, e))
                missing.remove(m)
                extra.remove(e)
                break
    # 2) осталась ровно одна пропавшая и одна лишняя — переменную «перевели»
    if len(missing) == 1 and len(extra) == 1:
        pairs.append((missing.pop(), extra.pop()))
    # порядок пар — как в переводе
    order = {tok: tr.index(tok) for _, tok in pairs if tok in tr}
    pairs.sort(key=lambda p: order.get(p[1], 0))
    return missing, extra, pairs


def _replace_tokens(translation: str, spans: list[tuple[int, int, str]], pairs: list[tuple[str, str]]) -> str:
    """Заменить в переводе каждую изменённую переменную на оригинальную."""
    todo = [(src, bad) for src, bad in pairs]
    out, last = [], 0
    for start, end, tok in spans:
        for k, (src, bad) in enumerate(todo):
            if tok == bad:
                out.append(translation[last:start])
                out.append(src)
                last = end
                del todo[k]
                break
    out.append(translation[last:])
    return "".join(out)


def _fmt(items: list[str]) -> str:
    return ", ".join(items)


# --------------------------------------------------------------------------- #
# Правила
# --------------------------------------------------------------------------- #

@rule("empty", "Нет перевода", ERROR)
def check_empty(source: str, tr: str, ctx: Context) -> list[Issue]:
    if not tr and source.strip():
        return [Issue("empty", ERROR, "Перевод пустой.")]
    return []


@rule("fuzzy", "Черновик (fuzzy)", WARNING)
def check_fuzzy(source: str, tr: str, ctx: Context) -> list[Issue]:
    if ctx.fuzzy:
        return [Issue("fuzzy", WARNING,
                      "Помечено как черновик (fuzzy) — ELMA365 его не покажет. "
                      "Проверьте перевод и сохраните его, пометка снимется.")]
    return []


@rule("variables", "Переменные", ERROR)
def check_variables(source: str, tr: str, ctx: Context) -> list[Issue]:
    src_spans, tr_spans = placeholders(source), placeholders(tr)
    src, trl = [s[2] for s in src_spans], [s[2] for s in tr_spans]
    if Counter(src) == Counter(trl):
        return []
    missing, extra, pairs = _compare_tokens(src, trl, _squash)
    issues = []
    fix = _replace_tokens(tr, tr_spans, pairs) if pairs and not missing and not extra else None
    for orig, bad in pairs:
        issues.append(Issue("variables", ERROR, f"Переменная изменена: {bad} — в оригинале {orig}", fix))
    if missing:
        issues.append(Issue("variables", ERROR, f"Потеряна переменная: {_fmt(missing)}"))
    if extra:
        issues.append(Issue("variables", ERROR, f"Лишняя переменная: {_fmt(extra)}"))
    return issues


@rule("tags", "HTML-теги", ERROR)
def check_tags(source: str, tr: str, ctx: Context) -> list[Issue]:
    src_spans, tr_spans = tags(source), tags(tr)
    src, trl = [s[2] for s in src_spans], [s[2] for s in tr_spans]
    if Counter(src) == Counter(trl):
        return []
    missing, extra, pairs = _compare_tokens(src, trl, _tag_norm)
    # пара «одна потерялась, одна лишняя» для тегов разных имён — это не «изменён»
    real_pairs = [(a, b) for a, b in pairs if _tag_norm(a) == _tag_norm(b)]
    for a, b in pairs:
        if (a, b) not in real_pairs:
            missing.append(a)
            extra.append(b)
    issues = []
    fix = _replace_tokens(tr, tr_spans, real_pairs) if real_pairs and not missing and not extra else None
    for orig, bad in real_pairs:
        issues.append(Issue("tags", ERROR, f"Тег записан иначе: {bad} — в оригинале {orig}", fix))
    if missing:
        issues.append(Issue("tags", ERROR, f"Потерян тег: {_fmt(missing)}"))
    if extra:
        issues.append(Issue("tags", ERROR, f"Лишний тег: {_fmt(extra)}"))
    return issues


_PAIRS = {")": "(", "]": "[", "}": "{"}


def _unbalanced(text: str) -> list[str]:
    """Непарные скобки в тексте (без учёта скобок внутри кавычек не обойтись — считаем все)."""
    stack: list[str] = []
    bad: list[str] = []
    for ch in text:
        if ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            if stack and stack[-1] == _PAIRS[ch]:
                stack.pop()
            else:
                bad.append(ch)
    return bad + stack


@rule("brackets", "Непарные скобки", ERROR)
def check_brackets(source: str, tr: str, ctx: Context) -> list[Issue]:
    bad = _unbalanced(tr)
    if bad and Counter(bad) != Counter(_unbalanced(source)):
        return [Issue("brackets", ERROR, f"Непарная скобка: {' '.join(dict.fromkeys(bad))}")]
    return []


@rule("quotes", "Непарные кавычки", ERROR)
def check_quotes(source: str, tr: str, ctx: Context) -> list[Issue]:
    issues = []
    if tr.count('"') % 2 and not source.count('"') % 2:
        issues.append(Issue("quotes", ERROR, 'Непарная кавычка " — проверьте, не потерялась ли вторая.'))
    if tr.count("«") != tr.count("»") and source.count("«") == source.count("»"):
        issues.append(Issue("quotes", ERROR, "Непарные кавычки « »."))
    return issues


def _edges(text: str) -> tuple[str, str]:
    core = text.strip()
    if not core:
        return text, ""
    start = text.index(core)
    return text[:start], text[start + len(core):]


def _with_edges(source: str, tr: str) -> str:
    lead, trail = _edges(source)
    return lead + tr.strip() + trail


def _show_ws(s: str) -> str:
    if not s:
        return "ничего"
    return "«" + s.replace("\n", "\\n").replace("\t", "\\t").replace(" ", "␣") + "»"


@rule("edges", "Пробелы и переносы по краям", WARNING)
def check_edges(source: str, tr: str, ctx: Context) -> list[Issue]:
    if not tr.strip() or not source.strip():
        return []
    s_lead, s_trail = _edges(source)
    t_lead, t_trail = _edges(tr)
    if (s_lead, s_trail) == (t_lead, t_trail):
        return []
    parts = []
    if s_lead != t_lead:
        parts.append(f"в начале {_show_ws(t_lead)}, в оригинале {_show_ws(s_lead)}")
    if s_trail != t_trail:
        parts.append(f"в конце {_show_ws(t_trail)}, в оригинале {_show_ws(s_trail)}")
    level = ERROR if ("\n" in s_lead + s_trail) != ("\n" in t_lead + t_trail) else WARNING
    return [Issue("edges", level, "Пробелы по краям не как в оригинале: " + "; ".join(parts),
                  _with_edges(source, tr))]


_DOUBLE_RE = re.compile(r"(?<=\S)[ \u00a0]{2,}(?=\S)")


@rule("double_spaces", "Двойные пробелы", WARNING)
def check_double_spaces(source: str, tr: str, ctx: Context) -> list[Issue]:
    if _DOUBLE_RE.search(tr) and not _DOUBLE_RE.search(source):
        return [Issue("double_spaces", WARNING, "Двойной пробел внутри текста.", _DOUBLE_RE.sub(" ", tr))]
    return []


@rule("newlines", "Переносы строк \\n", WARNING)
def check_newlines(source: str, tr: str, ctx: Context) -> list[Issue]:
    s, t = source.count("\n"), tr.count("\n")
    if s != t and tr:
        return [Issue("newlines", WARNING, f"Переносов строк (\\n): в переводе {t}, в оригинале {s}.")]
    return []


_END_RE = re.compile(r"(\.\.\.|…|[.:?!;])$")


def _ending(text: str) -> str:
    m = _END_RE.search(text.rstrip())
    if not m:
        return ""
    return "…" if m.group(1) == "..." else m.group(1)


@rule("punctuation", "Знак в конце", WARNING)
def check_punctuation(source: str, tr: str, ctx: Context) -> list[Issue]:
    if not tr.strip():
        return []
    s, t = _ending(source), _ending(tr)
    if s == t:
        return []
    # «?» и «;» в разных языках могут меняться законно — но это всё равно стоит посмотреть
    show = lambda x: f"«{x}»" if x else "нет знака"  # noqa: E731
    return [Issue("punctuation", WARNING, f"В конце {show(t)}, в оригинале {show(s)}.")]


_CYR_RE = re.compile(r"[А-Яа-яЁё]")
_LETTER_RE = re.compile(r"[^\W\d_]")
LATIN_LANGS = {"en", "de", "fr", "es", "tr", "uz", "it", "pt", "pl", "nl"}


def _outside_placeholders(text: str) -> str:
    out, last = [], 0
    for start, end, _ in sorted(placeholders(text) + tags(text)):
        if start >= last:
            out.append(text[last:start])
            last = end
    out.append(text[last:])
    return "".join(out)


@rule("untranslated", "Не переведено", WARNING)
def check_untranslated(source: str, tr: str, ctx: Context) -> list[Issue]:
    if not tr.strip():
        return []
    plain = _outside_placeholders(tr)
    if tr.strip() == source.strip() and _CYR_RE.search(plain):
        return [Issue("untranslated", WARNING, "Перевод совпадает с оригиналом — возможно, не переведено.")]
    base = ctx.lang.split("_")[0].lower()
    if base in LATIN_LANGS:
        words = re.findall(r"[А-Яа-яЁё]+", plain)
        if words:
            return [Issue("untranslated", WARNING,
                          f"Русские слова в переводе: {', '.join(dict.fromkeys(words[:5]))}")]
    return []


# --------------------------------------------------------------------------- #

def check(source: str, tr: str, ctx: Context | None = None) -> list[Issue]:
    """Все проблемы пары оригинал/перевод. Пустой перевод проверяется только на пустоту."""
    ctx = ctx or Context()
    if not tr:
        return check_empty(source, tr, ctx) + check_fuzzy(source, tr, ctx)
    issues: list[Issue] = []
    for r in RULES.values():
        if r.id == "empty":
            continue
        issues += r.func(source, tr, ctx)
    return issues


def fix_all(source: str, tr: str, ctx: Context | None = None, only: str | None = None) -> str:
    """Применить все надёжные исправления (или только правила `only`) — по одному, с перепроверкой."""
    for _ in range(10):
        fixes = [i for i in check(source, tr, ctx) if i.fix is not None and (only is None or i.rule == only)]
        if not fixes or fixes[0].fix == tr:
            return tr
        tr = fixes[0].fix
    return tr
