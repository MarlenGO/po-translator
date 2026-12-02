"""Сравнение двух версий выгрузки ELMA365 и перенос переводов на новую версию.

Строки сопоставляются по ключу msgctxt + msgid. В выгрузках ELMA365 msgctxt
обычно нет, и ключ — сам русский текст: если текст поправили в ELMA365, по
ключу это выглядит как «удалена старая + добавлена новая». Поэтому оставшиеся
пары сопоставляются ещё раз: по msgctxt (если он есть) и по похожести текста.
Такие строки считаются «изменёнными»: старый перевод подставляется черновиком
(fuzzy) на проверку.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import polib

from .po_io import entry_key, translatable_entries

SIMILAR = 0.75          # насколько текст должен быть похож, чтобы считаться изменённым
MAX_PAIRING = 400       # больше — сопоставление по похожести слишком долгое, пропускаем


@dataclass
class Item:
    key: str
    msgctxt: str | None
    msgid: str
    msgid_plural: str = ""


@dataclass
class Changed:
    old: Item
    new: Item
    similarity: float     # 1.0 — совпал msgctxt
    by: str               # "msgctxt" | "похожий текст"


@dataclass
class Diff:
    new: list[Item] = field(default_factory=list)
    changed: list[Changed] = field(default_factory=list)
    same: list[Item] = field(default_factory=list)
    removed: list[Item] = field(default_factory=list)

    def counts(self) -> dict:
        return {"new": len(self.new), "changed": len(self.changed),
                "same": len(self.same), "removed": len(self.removed)}


def _item(e: polib.POEntry) -> Item:
    return Item(entry_key(e), e.msgctxt, e.msgid, e.msgid_plural or "")


def _similarity(old: str, new: str) -> float:
    """Похожесть текстов 0…1. Если короткий текст целиком входит в длинный
    («Тип номера» → «Тип номера в гостинице») — тоже считаем изменением."""
    a, b = old.strip().lower(), new.strip().lower()
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 6 and short in long_:
        return max(SIMILAR, SequenceMatcher(None, a, b, autojunk=False).ratio())
    sm = SequenceMatcher(None, a, b, autojunk=False)
    if sm.real_quick_ratio() < SIMILAR or sm.quick_ratio() < SIMILAR:
        return 0.0
    return sm.ratio()


def diff_po(old: polib.POFile, new: polib.POFile) -> Diff:
    old_items = {i.key: i for i in map(_item, translatable_entries(old))}
    new_items = [_item(e) for e in translatable_entries(new)]
    d = Diff()
    left_new: list[Item] = []
    for it in new_items:
        prev = old_items.get(it.key)
        if prev is None:
            left_new.append(it)
        elif prev.msgid_plural != it.msgid_plural:
            d.changed.append(Changed(prev, it, 1.0, "msgctxt" if it.msgctxt else "похожий текст"))
        else:
            d.same.append(it)
    seen = {i.key for i in new_items}
    left_old = [i for k, i in old_items.items() if k not in seen]

    # 1) тот же msgctxt, другой текст
    by_ctx = {i.msgctxt: i for i in left_old if i.msgctxt}
    rest_new = []
    for it in left_new:
        prev = by_ctx.pop(it.msgctxt, None) if it.msgctxt else None
        if prev is not None:
            d.changed.append(Changed(prev, it, 1.0, "msgctxt"))
            left_old.remove(prev)
        else:
            rest_new.append(it)

    # 2) похожий текст (жадно: сначала самые похожие пары)
    if rest_new and left_old and len(rest_new) * len(left_old) <= MAX_PAIRING * MAX_PAIRING:
        candidates = []
        for a in rest_new:
            for b in left_old:
                if (a.msgctxt or None) != (b.msgctxt or None):
                    continue
                ratio = _similarity(b.msgid, a.msgid)
                if ratio >= SIMILAR:
                    candidates.append((ratio, a.key, b.key, a, b))
        candidates.sort(key=lambda c: -c[0])
        used_new, used_old = set(), set()
        for ratio, ak, bk, a, b in candidates:
            if ak in used_new or bk in used_old:
                continue
            used_new.add(ak)
            used_old.add(bk)
            d.changed.append(Changed(b, a, round(ratio, 2), "похожий текст"))
        rest_new = [a for a in rest_new if a.key not in used_new]
        left_old = [b for b in left_old if b.key not in used_old]

    d.new = rest_new
    d.removed = left_old
    order = {it.key: n for n, it in enumerate(new_items)}
    d.changed.sort(key=lambda c: order.get(c.new.key, 0))
    return d


@dataclass
class CarryStats:
    kept: int = 0        # без изменений — перевод перенесён
    fuzzy: int = 0       # изменённые — старый перевод как черновик
    empty: int = 0       # новые и непереведённые


def carry_translation(new_source: polib.POFile, old_translation: polib.POFile, d: Diff) -> tuple[polib.POFile, CarryStats]:
    """Перевод для новой версии: из перевода прежней версии по сравнению d.

    Возвращает новый объект .po (исходники не меняются).
    """
    po = copy.deepcopy(new_source)
    if old_translation.metadata:
        po.metadata = dict(old_translation.metadata)
        po.header = old_translation.header
    old_by_key = {entry_key(e): e for e in translatable_entries(old_translation)}
    changed = {c.new.key: c.old for c in d.changed}
    stats = CarryStats()
    for entry in translatable_entries(po):
        key = entry_key(entry)
        src_old = changed.get(key)
        old = old_by_key.get(src_old.key if src_old else key)
        has = old is not None and (any(old.msgstr_plural.values()) if old.msgid_plural else bool(old.msgstr))
        if not has:
            stats.empty += 1
            continue
        if entry.msgid_plural:
            entry.msgstr_plural = dict(old.msgstr_plural) if old.msgid_plural else {0: old.msgstr}
        else:
            entry.msgstr = old.msgstr if not old.msgid_plural else old.msgstr_plural.get(0, "")
        if src_old is not None:
            if "fuzzy" not in entry.flags:
                entry.flags.append("fuzzy")
            entry.previous_msgid = src_old.msgid      # #| msgid "…" — что было в оригинале
            stats.fuzzy += 1
        else:
            if "fuzzy" in old.flags and "fuzzy" not in entry.flags:
                entry.flags.append("fuzzy")
                stats.fuzzy += 1
            else:
                stats.kept += 1
    return po, stats


@dataclass
class FileCompare:
    missing: list[Item] = field(default_factory=list)       # есть в оригинале, нет в переводе
    untranslated: list[Item] = field(default_factory=list)  # есть, но пусто
    fuzzy: list[Item] = field(default_factory=list)         # черновик
    extra: list[Item] = field(default_factory=list)         # есть в переводе, нет в оригинале
    translated: int = 0
    total: int = 0


def compare_files(original: polib.POFile, translated: polib.POFile) -> FileCompare:
    """Инструмент «Сравнить оригинал и переведённый файл»."""
    tr = {entry_key(e): e for e in translatable_entries(translated)}
    res = FileCompare()
    keys = set()
    for e in translatable_entries(original):
        key = entry_key(e)
        keys.add(key)
        res.total += 1
        t = tr.get(key)
        if t is None:
            res.missing.append(_item(e))
        elif not (all(t.msgstr_plural.values()) and t.msgstr_plural if t.msgid_plural else t.msgstr):
            res.untranslated.append(_item(e))
        elif "fuzzy" in t.flags:
            res.fuzzy.append(_item(e))
        else:
            res.translated += 1
    res.extra = [_item(e) for k, e in tr.items() if k not in keys]
    return res
