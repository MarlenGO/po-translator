"""Этап 2: проверка и редактор переводов.

Проверка — набор переведённых .po (по одному на язык) с общим оригиналом
(в .po ELMA365 оригинал — это msgid). Загруженные файлы хранятся копией и не
меняются; все исправления пишутся в рабочую копию и журналируются пачками,
поэтому любое действие можно отменить.
"""
from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import polib

from .converter import Converter, UserError, safe_filename
from .languages import normalize_lang
from .po_io import (PoReadError, load_po, nplurals, parse_po_text, save_po, set_language_header,
                    translatable_entries)
from .po_repair import repair_po_text
from .po_validate import validate_po
from .rules import ERROR, RULES, Context, Issue, check, fix_all


@dataclass
class CheckRow:
    idx: int            # номер записи среди переводимых (стабилен: порядок записей не меняется)
    form: int           # -1 — msgstr, иначе msgstr[form]
    n: int              # номер строки для показа (1…)
    ctx: str | None
    source: str
    tr: str
    fuzzy: bool
    issues: list[Issue]

    @property
    def level(self) -> str:
        levels = {i.level for i in self.issues}
        return "error" if ERROR in levels else ("warning" if levels else "")

    @property
    def fixable(self) -> bool:
        return any(i.fix is not None for i in self.issues)

    @property
    def rule_ids(self) -> list[str]:
        return list(dict.fromkeys(i.rule for i in self.issues))


_KK_RE = re.compile(r"[ӘәҒғҚқҢңӨөҰұҮүҺһІі]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_CYR_RE = re.compile(r"[А-Яа-яЁё]")


def guess_lang(po: polib.POFile) -> str | None:
    """Язык перевода: из заголовка Language, иначе по буквам в msgstr."""
    lang = (po.metadata.get("Language") or "").strip()
    if lang:
        try:
            return normalize_lang(lang)
        except ValueError:
            pass
    text = " ".join(e.msgstr or " ".join(e.msgstr_plural.values()) for e in translatable_entries(po))
    if not text.strip():
        return None
    if len(_KK_RE.findall(text)) > 5:
        return "kk"
    if len(_LATIN_RE.findall(text)) > len(_CYR_RE.findall(text)):
        return "en"
    return None


def _get(entry: polib.POEntry, form: int) -> str:
    return entry.msgstr if form < 0 else entry.msgstr_plural.get(form, "")


def _set(entry: polib.POEntry, form: int, value: str) -> None:
    if form < 0:
        entry.msgstr = value
    else:
        entry.msgstr_plural[form] = value


def count_rule_errors(path: str | Path | None, lang: str) -> int:
    """Сколько переведённых строк файла с ошибками (уровень «ошибка», без пустых)."""
    if not path or not Path(path).exists():
        return 0
    n = 0
    for entry in translatable_entries(load_po(path)):
        ctx = Context(lang=lang, fuzzy="fuzzy" in entry.flags)
        pairs = ([(entry.msgid if int(k) == 0 else entry.msgid_plural, v) for k, v in entry.msgstr_plural.items()]
                 if entry.msgid_plural else [(entry.msgid, entry.msgstr)])
        if any(i.level == ERROR and i.rule != "empty" for s, t in pairs if t for i in check(s, t, ctx)):
            n += 1
    return n


class Checker:
    def __init__(self, conv: Converter):
        self.conv = conv
        self.db = conv.db
        self.root = conv.data_dir / "checks"

    # ------------------------------------------------------------- создание
    def create(self, files: list[tuple[str, bytes]], lang: str = "", name: str = "",
               job_id: int | None = None) -> int:
        """files — [(имя, содержимое)]. lang — язык, если его не удалось определить по файлу."""
        if not files:
            raise UserError("Выберите хотя бы один переведённый .po.")
        for filename, _ in files:
            if not filename.lower().endswith(".po"):
                raise UserError(f"«{filename}»: нужен файл с расширением .po.")
        check_id = self.db.insert("checks", name=name.strip() or Path(files[0][0]).stem, job_id=job_id)
        try:
            for filename, content in files:
                self._add_file(check_id, filename, content, lang)
        except UserError:
            self.delete(check_id)
            raise
        return check_id

    def create_from_job(self, job_id: int) -> int:
        """Проверка последних переводов задания (по одному на язык)."""
        job = self.conv.job(job_id)
        latest: dict[str, polib.POFile] = {}
        for row in self.conv.translations(job_id):  # от новых к старым
            latest.setdefault(row["lang"], row)
        if not latest:
            raise UserError("У задания ещё нет переводов — сначала соберите .po или загрузите готовый.")
        stem = safe_filename(Path(job["source_filename"]).stem)
        files = [(f"{stem}_{lang}.po", Path(row["path"]).read_bytes()) for lang, row in sorted(latest.items())]
        check_id = self.db.insert("checks", name=job["name"], job_id=job_id)
        for (filename, content), lang in zip(files, sorted(latest)):
            self._add_file(check_id, filename, content, lang, force_lang=True)
        return check_id

    def _add_file(self, check_id: int, filename: str, content: bytes, lang: str,
                  force_lang: bool = False) -> int:
        filename = safe_filename(filename, "translation.po")
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UserError(f"«{filename}»: файл не в кодировке UTF-8.") from exc
        repairs = []
        try:
            po = parse_po_text(text)
        except PoReadError:
            fixed, repairs = repair_po_text(text)
            try:
                po = parse_po_text(fixed)
            except PoReadError as exc:
                raise UserError(f"«{filename}»: файл повреждён и починить его автоматически не удалось. {exc}") from exc
            text = fixed
        if not any(True for _ in translatable_entries(po)):
            raise UserError(f"«{filename}»: в файле нет строк для перевода.")
        if not force_lang:
            detected = guess_lang(po)
            lang = detected or lang
        if not lang:
            raise UserError(f"«{filename}»: не удалось определить язык — выберите его вручную.")
        try:
            lang = normalize_lang(lang)
        except ValueError as exc:
            raise UserError(str(exc)) from exc

        file_id = self.db.insert("check_files", check_id=check_id, lang=lang, filename=filename,
                                 orig_path="", work_path="",
                                 repairs_json=json.dumps([r.__dict__ for r in repairs], ensure_ascii=False))
        folder = self.root / str(check_id) / str(file_id)
        folder.mkdir(parents=True, exist_ok=True)
        orig = folder / ("original_" + filename)
        orig.write_bytes(content)                     # копия, больше не меняется
        work = folder / filename
        work.write_text(text, encoding="utf-8", newline="\n")
        self.db.update("check_files", file_id, orig_path=str(orig), work_path=str(work))
        return file_id

    # --------------------------------------------------------------- чтение
    def check_row(self, check_id: int):
        row = self.db.get("checks", check_id)
        if row is None:
            raise UserError("Проверка не найдена.")
        return row

    def checks(self):
        return self.db.query(
            "SELECT c.*, (SELECT group_concat(lang, ', ') FROM check_files f WHERE f.check_id = c.id) AS langs "
            "FROM checks c ORDER BY c.id DESC")

    def checks_for_job(self, job_id: int):
        return self.db.query("SELECT * FROM checks WHERE job_id = ? ORDER BY id DESC", job_id)

    def files(self, check_id: int):
        return self.db.query("SELECT * FROM check_files WHERE check_id = ? ORDER BY lang", check_id)

    def file(self, file_id: int):
        row = self.db.get("check_files", file_id)
        if row is None:
            raise UserError("Файл проверки не найден.")
        return row

    def delete(self, check_id: int) -> None:
        self.db.delete("checks", check_id)
        shutil.rmtree(self.root / str(check_id), ignore_errors=True)

    def _po(self, file_row) -> polib.POFile:
        return load_po(file_row["work_path"])

    def _save(self, file_row, po: polib.POFile) -> None:
        save_po(po, file_row["work_path"], wrap_msgstr=False)

    def rows(self, file_id: int) -> list[CheckRow]:
        f = self.file(file_id)
        po = self._po(f)
        n_forms = nplurals(f["lang"])
        result: list[CheckRow] = []
        n = 0
        for idx, entry in enumerate(translatable_entries(po)):
            fuzzy = "fuzzy" in entry.flags
            ctx = Context(lang=f["lang"], fuzzy=fuzzy)
            if entry.msgid_plural:
                forms = sorted(set(range(n_forms)) | {int(k) for k in entry.msgstr_plural})
                for form in forms:
                    source = entry.msgid if form == 0 else entry.msgid_plural
                    tr = entry.msgstr_plural.get(form, "")
                    n += 1
                    result.append(CheckRow(idx, form, n, entry.msgctxt, source, tr, fuzzy, check(source, tr, ctx)))
            else:
                n += 1
                result.append(CheckRow(idx, -1, n, entry.msgctxt, entry.msgid, entry.msgstr, fuzzy,
                                       check(entry.msgid, entry.msgstr, ctx)))
        return result

    @staticmethod
    def summary(rows: list[CheckRow]) -> list[dict]:
        """По каждому правилу: сколько строк с ошибкой и сколько из них исправляется само."""
        count, fixable, levels = Counter(), Counter(), {}
        for r in rows:
            seen = set()
            for i in r.issues:
                if i.rule in seen:
                    continue
                seen.add(i.rule)
                count[i.rule] += 1
                levels[i.rule] = ERROR if ERROR in (levels.get(i.rule), i.level) else i.level
                if any(x.fix is not None for x in r.issues if x.rule == i.rule):
                    fixable[i.rule] += 1
        return [{"id": rid, "title": RULES[rid].title, "level": levels[rid], "count": count[rid],
                 "fixable": fixable[rid]}
                for rid in sorted(count, key=lambda r: (levels[r] != ERROR, RULES[r].order))]

    def validation(self, file_id: int):
        return validate_po(self.file(file_id)["work_path"])

    # ------------------------------------------------------------ изменения
    def _next_batch(self, file_id: int) -> int:
        row = self.db.query("SELECT COALESCE(MAX(batch), 0) AS b FROM check_changes WHERE file_id = ?", file_id)
        return row[0]["b"] + 1

    def _apply(self, file_id: int, changes: list[tuple[int, int, str]], label: str,
               clear_fuzzy: bool = False) -> int:
        """changes — [(idx, form, новый текст)]. Возвращает число изменённых строк."""
        f = self.file(file_id)
        po = self._po(f)
        entries = list(translatable_entries(po))
        batch = self._next_batch(file_id)
        done = 0
        for idx, form, new in changes:
            if not 0 <= idx < len(entries):
                raise UserError("Строка не найдена — обновите страницу.")
            entry = entries[idx]
            if form >= 0 and not entry.msgid_plural:
                raise UserError("Строка не найдена — обновите страницу.")
            old = _get(entry, form)
            was_fuzzy = "fuzzy" in entry.flags
            if old == new and not (clear_fuzzy and was_fuzzy):
                continue
            _set(entry, form, new)
            if clear_fuzzy and was_fuzzy:
                entry.flags.remove("fuzzy")
            self.db.insert("check_changes", file_id=file_id, batch=batch, label=label, idx=idx, form=form,
                           old=old, new=new, old_fuzzy=int(was_fuzzy))
            done += 1
        if done:
            self._save(f, po)
        return done

    def edit(self, file_id: int, idx: int, form: int, text: str) -> None:
        text = text.replace("\r\n", "\n")
        self._apply(file_id, [(idx, form, text)], "Правка вручную", clear_fuzzy=True)

    def _row(self, file_id: int, idx: int, form: int) -> CheckRow:
        for r in self.rows(file_id):
            if r.idx == idx and r.form == form:
                return r
        raise UserError("Строка не найдена — обновите страницу.")

    def fix_row(self, file_id: int, idx: int, form: int) -> int:
        f = self.file(file_id)
        r = self._row(file_id, idx, form)
        new = fix_all(r.source, r.tr, Context(f["lang"], r.fuzzy))
        return self._apply(file_id, [(idx, form, new)], f"Исправить строку {r.n}")

    def preview_rule_fix(self, file_id: int, rule_id: str) -> list[tuple[CheckRow, str]]:
        """Что изменит «Исправить все ошибки этого типа»: [(строка, новый перевод)]."""
        if rule_id not in RULES:
            raise UserError("Неизвестная проверка.")
        f = self.file(file_id)
        out = []
        for r in self.rows(file_id):
            if any(i.rule == rule_id and i.fix is not None for i in r.issues):
                new = fix_all(r.source, r.tr, Context(f["lang"], r.fuzzy), only=rule_id)
                if new != r.tr:
                    out.append((r, new))
        return out

    def fix_rule(self, file_id: int, rule_id: str) -> int:
        changes = [(r.idx, r.form, new) for r, new in self.preview_rule_fix(file_id, rule_id)]
        return self._apply(file_id, changes, f"Исправить все: {RULES[rule_id].title}")

    def last_batch(self, file_id: int) -> dict | None:
        rows = self.db.query(
            "SELECT batch, label, COUNT(*) AS n FROM check_changes WHERE file_id = ? "
            "GROUP BY batch ORDER BY batch DESC LIMIT 1", file_id)
        return dict(rows[0]) if rows else None

    def history(self, file_id: int) -> list[dict]:
        return [dict(r) for r in self.db.query(
            "SELECT batch, label, COUNT(*) AS n, MIN(created_at) AS at FROM check_changes "
            "WHERE file_id = ? GROUP BY batch ORDER BY batch DESC LIMIT 20", file_id)]

    def undo(self, file_id: int) -> str | None:
        """Отменить последнее действие. Возвращает его название."""
        last = self.last_batch(file_id)
        if not last:
            return None
        f = self.file(file_id)
        po = self._po(f)
        entries = list(translatable_entries(po))
        changes = self.db.query("SELECT * FROM check_changes WHERE file_id = ? AND batch = ? ORDER BY id DESC",
                                file_id, last["batch"])
        for ch in changes:
            entry = entries[ch["idx"]]
            _set(entry, ch["form"], ch["old"])
            if ch["old_fuzzy"] and "fuzzy" not in entry.flags:
                entry.flags.append("fuzzy")
        self._save(f, po)
        with self.db.connect() as conn:
            conn.execute("DELETE FROM check_changes WHERE file_id = ? AND batch = ?", (file_id, last["batch"]))
        return last["label"]

    def changed_count(self, file_id: int) -> int:
        row = self.db.query("SELECT COUNT(DISTINCT idx || ':' || form) AS n FROM check_changes WHERE file_id = ?",
                            file_id)
        return row[0]["n"]

    def has_header(self, file_id: int) -> bool:
        return bool(self._po(self.file(file_id)).metadata)

    def add_header(self, file_id: int) -> None:
        """Заголовок с языком и кодировкой — без него msgfmt не принимает русский текст."""
        f = self.file(file_id)
        po = self._po(f)
        set_language_header(po, f["lang"], Path(f["filename"]).stem)
        self._save(f, po)

    # --------------------------------------------------------------- выдача
    def save_to_job(self, file_id: int) -> int:
        f = self.file(file_id)
        chk = self.check_row(f["check_id"])
        if not chk["job_id"]:
            raise UserError("Эта проверка не связана с заданием.")
        return self.conv.add_translation(chk["job_id"], f["lang"], f["filename"],
                                         Path(f["work_path"]).read_bytes(),
                                         source_note=f"Проверка №{chk['id']}")

