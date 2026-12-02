"""Сценарии этапа 1: задание → выгрузка (Excel/Word) → импорт перевода → готовый .po.

Все загруженные пользователем файлы сохраняются копиями в data/ и больше
никогда не изменяются: результаты пишутся в новые файлы.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict
from pathlib import Path

from .db import Database
from .languages import DEFAULT_TARGETS, normalize_lang
from .po_io import (PoReadError, entry_key, existing_translations, load_po, save_po,
                    translatable_entries)
from .po_validate import validate_po
from .word_io import (DocxReadError, Row, analyze_import, apply_translations, build_units,
                      export_docx, load_map, read_docx_rows, save_map)
from .xlsx_io import export_xlsx, read_xlsx_rows

FORMATS = {"xlsx": "Excel", "docx": "Word"}
NO_FOLDER = "Без папки"


def read_translated_rows(path: str | Path):
    """Строки переведённого файла — по расширению .xlsx или .docx."""
    if str(path).lower().endswith(".xlsx"):
        return read_xlsx_rows(path)
    return read_docx_rows(path)


class UserError(Exception):
    """Ошибка, которую нужно показать пользователю как есть."""


_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_filename(name: str, default: str = "file") -> str:
    name = _BAD_CHARS.sub("_", (name or "").strip()).strip(" .")
    return name[:150] or default


class Converter:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(self.data_dir / "app.db")

    # ------------------------------------------------------------------ пути
    def job_dir(self, job_id: int) -> Path:
        return self.data_dir / "jobs" / str(job_id)

    def export_dir(self, job_id: int, export_id: int) -> Path:
        return self.job_dir(job_id) / "exports" / str(export_id)

    # --------------------------------------------------------------- задания
    def create_job(self, filename: str, content: bytes, name: str = "", folder: str = "") -> int:
        filename = safe_filename(filename, "source.po")
        if not filename.lower().endswith(".po"):
            raise UserError("Нужен файл с расширением .po.")
        tmp = self.data_dir / "tmp_upload.po"
        tmp.write_bytes(content)
        try:
            po = load_po(tmp)
        except PoReadError as exc:
            raise UserError(str(exc)) from exc
        finally:
            tmp.unlink(missing_ok=True)
        entries = sum(1 for _ in translatable_entries(po))
        if entries == 0:
            raise UserError("В файле нет ни одной строки для перевода.")

        job_id = self.db.insert("jobs", name=name.strip() or Path(filename).stem,
                                folder=clean_folder(folder),
                                source_filename=filename, source_path="", entries=entries)
        path = self.job_dir(job_id) / "source" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)  # копия исходника, дальше только читается
        self.db.update("jobs", job_id, source_path=str(path))
        return job_id

    def job(self, job_id: int):
        job = self.db.get("jobs", job_id)
        if job is None:
            raise UserError("Задание не найдено.")
        return job

    def jobs(self):
        return self.db.query("SELECT * FROM jobs ORDER BY id DESC")

    def folders(self) -> list[str]:
        """Названия папок, которые уже есть (без «Без папки»)."""
        rows = self.db.query("SELECT DISTINCT folder FROM jobs WHERE folder != '' ORDER BY folder COLLATE NOCASE")
        return [r["folder"] for r in rows]

    def set_folder(self, job_id: int, folder: str) -> None:
        self.job(job_id)
        self.db.update("jobs", job_id, folder=clean_folder(folder))

    def history(self) -> list[dict]:
        """Папки → задания → их файлы. «Без папки» — в конце."""
        exports_by_job: dict[int, list] = {}
        for e in self.db.query("SELECT * FROM exports ORDER BY id DESC"):
            exports_by_job.setdefault(e["job_id"], []).append(
                {"row": e, "imports": self.imports(e["id"])})
        trans_by_job: dict[int, list] = {}
        for t in self.db.query("SELECT * FROM translations ORDER BY id DESC"):
            trans_by_job.setdefault(t["job_id"], []).append(t)
        folders: dict[str, list] = {}
        for job in self.jobs():
            folders.setdefault(job["folder"], []).append({
                "job": job,
                "exports": exports_by_job.get(job["id"], []),
                "translations": trans_by_job.get(job["id"], []),
            })
        names = sorted((f for f in folders if f), key=str.lower)
        if "" in folders:
            names.append("")
        return [{"name": f or NO_FOLDER, "folder": f, "jobs": folders[f]} for f in names]

    def delete_job(self, job_id: int) -> None:
        self.job(job_id)
        self.db.delete("jobs", job_id)
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)

    def source_po(self, job_id: int):
        return load_po(self.job(job_id)["source_path"])

    # ---------------------------------------------------- имеющиеся переводы
    def add_translation(self, job_id: int, lang: str, filename: str, content: bytes,
                        source_note: str = "") -> int:
        self.job(job_id)
        try:
            lang = normalize_lang(lang)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        tid = self.db.insert("translations", job_id=job_id, lang=lang,
                             filename=source_note or safe_filename(filename, "translation.po"),
                             path="", translated=0)
        path = self.job_dir(job_id) / "translations" / f"{tid}_{lang}.po"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        try:
            po = load_po(path)
        except PoReadError as exc:
            self.db.delete("translations", tid)
            path.unlink(missing_ok=True)
            raise UserError(str(exc)) from exc
        source_keys = self._source_keys(job_id)
        translated = sum(1 for k in existing_translations(po) if k in source_keys)
        self.db.update("translations", tid, path=str(path), translated=translated)
        return tid

    def _source_keys(self, job_id: int) -> set[str]:
        return {entry_key(e) for e in translatable_entries(self.source_po(job_id))}

    def translations(self, job_id: int):
        return self.db.query("SELECT * FROM translations WHERE job_id = ? ORDER BY id DESC", job_id)

    def latest_translations(self, job_id: int) -> dict[str, dict]:
        """Язык → {ключ → перевод} по последнему загруженному файлу каждого языка."""
        result: dict[str, dict] = {}
        for row in self.translations(job_id):  # от новых к старым
            if row["lang"] not in result:
                result[row["lang"]] = existing_translations(load_po(row["path"]))
        return result

    # --------------------------------------------------- выгрузка для перевода
    def create_export(self, job_id: int, targets: list[str], only_untranslated: bool,
                      fmt: str = "xlsx") -> int:
        job = self.job(job_id)
        if fmt not in FORMATS:
            raise UserError("Формат выгрузки: Excel или Word.")
        try:
            targets = [normalize_lang(t) for t in targets if t.strip()]
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        if not targets:
            raise UserError("Выберите хотя бы один целевой язык.")
        po = self.source_po(job_id)
        existing = self.latest_translations(job_id)
        units = build_units(po, targets=targets, existing=existing,
                            only_untranslated=only_untranslated)
        if not units:
            raise UserError("Все строки уже переведены на выбранные языки — выгружать нечего.")
        entries = len({ref["key"] for u in units for ref in u.keys})
        export_id = self.db.insert("exports", job_id=job_id, targets=",".join(targets),
                                   only_untranslated=int(only_untranslated), units=len(units),
                                   entries=entries, format=fmt, file_path="", map_path="")
        folder = self.export_dir(job_id, export_id)
        file_path = folder / f"{safe_filename(Path(job['source_filename']).stem)}_для_перевода.{fmt}"
        map_path = folder / "map.json"
        (export_xlsx if fmt == "xlsx" else export_docx)(units, file_path)
        save_map(units, map_path, source_name=job["source_filename"], targets=targets,
                 only_untranslated=only_untranslated)
        self.db.update("exports", export_id, file_path=str(file_path), map_path=str(map_path))
        return export_id

    def export(self, export_id: int):
        row = self.db.get("exports", export_id)
        if row is None:
            raise UserError("Выгрузка не найдена.")
        return row

    def exports(self, job_id: int):
        return self.db.query("SELECT * FROM exports WHERE job_id = ? ORDER BY id DESC", job_id)

    # ------------------------------------------------- импорт готового перевода
    def create_import(self, export_id: int, lang: str, filename: str, content: bytes,
                      add_header: bool = True, one_line: bool = True) -> int:
        exp = self.export(export_id)
        try:
            lang = normalize_lang(lang)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        ext = Path(filename).suffix.lower()
        if ext not in (".xlsx", ".docx"):
            raise UserError("Нужен переведённый файл Excel (.xlsx) или Word (.docx).")
        import_id = self.db.insert("imports", export_id=export_id, lang=lang,
                                   file_name=safe_filename(filename, "translated" + ext),
                                   file_path="", report_json="{}", status="checked",
                                   add_header=int(add_header), one_line=int(one_line))
        folder = self.export_dir(exp["job_id"], export_id) / "imports" / str(import_id)
        folder.mkdir(parents=True, exist_ok=True)
        file_path = folder / f"translated{ext}"
        file_path.write_bytes(content)
        try:
            rows = read_translated_rows(file_path)
        except DocxReadError as exc:
            self.db.delete("imports", import_id)
            shutil.rmtree(folder, ignore_errors=True)
            raise UserError(str(exc)) from exc
        report = analyze_import(load_map(exp["map_path"]), rows)
        self.db.update("imports", import_id, file_path=str(file_path),
                       report_json=json.dumps(report.to_dict(), ensure_ascii=False))
        return import_id

    def import_(self, import_id: int):
        row = self.db.get("imports", import_id)
        if row is None:
            raise UserError("Импорт не найден.")
        return row

    def imports(self, export_id: int):
        return self.db.query("SELECT * FROM imports WHERE export_id = ? ORDER BY id DESC", export_id)

    # ------------------------------------------- правки строк в предпросмотре
    @staticmethod
    def import_edits(imp) -> dict[int, str]:
        return {int(n): t for n, t in json.loads(imp["edits_json"] or "{}").items()}

    def import_rows(self, imp) -> list[Row]:
        """Строки переведённого файла с учётом правок из предпросмотра.

        Сам загруженный файл не меняется: правки хранятся в базе и
        подставляются вместо всех строк файла с тем же номером.
        """
        rows = read_translated_rows(imp["file_path"])
        edits = self.import_edits(imp)
        if not edits:
            return rows
        rows = [r for r in rows if r.number not in edits]
        for n, text in sorted(edits.items()):
            rows.append(Row(position=len(rows) + 1, number_raw=str(n), number=n, text=text))
        return rows

    def edit_import_row(self, import_id: int, number: int, text: str | None) -> None:
        """Исправить перевод строки №number (text=None — вернуть как в файле)."""
        imp = self.import_(import_id)
        exp = self.export(imp["export_id"])
        map_data = load_map(exp["map_path"])
        if number not in {u["n"] for u in map_data["units"]}:
            raise UserError(f"Строки №{number} нет в выгрузке.")
        edits = self.import_edits(imp)
        if text is None:
            edits.pop(number, None)
        else:
            text = text.replace("\r\n", "\n").strip()
            if not text:
                raise UserError("Перевод не может быть пустым.")
            edits[number] = text
        edits_json = json.dumps({str(n): t for n, t in sorted(edits.items())}, ensure_ascii=False)
        self.db.update("imports", import_id, edits_json=edits_json)
        report = analyze_import(map_data, self.import_rows(self.import_(import_id)))
        # Собранный ранее .po правкам уже не соответствует — его нужно собрать заново.
        self.db.update("imports", import_id, status="checked", result_json=None,
                       report_json=json.dumps(report.to_dict(), ensure_ascii=False))

    def apply_import(self, import_id: int, force: bool = False) -> dict:
        imp = self.import_(import_id)
        report = json.loads(imp["report_json"])
        if not report.get("ok") and not force:
            raise UserError("В отчёте есть ошибки. Подтвердите применение несмотря на них.")
        exp = self.export(imp["export_id"])
        job = self.job(exp["job_id"])
        po = load_po(job["source_path"])
        rows = self.import_rows(imp)
        existing = self.latest_translations(job["id"]).get(imp["lang"], {})
        result_po, stats = apply_translations(
            po, load_map(exp["map_path"]), rows, imp["lang"], existing=existing,
            add_header=bool(imp["add_header"]), project=Path(job["source_filename"]).stem,
        )
        out = Path(imp["file_path"]).parent / "result.po"
        save_po(result_po, out, wrap_msgstr=not imp["one_line"])
        validation = validate_po(out) if imp["add_header"] else None
        result = {
            "stats": asdict(stats),
            "validation": None if validation is None else {
                "tool": validation.tool, "ok": validation.ok,
                "errors": validation.errors, "warnings": validation.warnings,
            },
        }
        self.db.update("imports", import_id, status="applied", result_path=str(out),
                       result_json=json.dumps(result, ensure_ascii=False))
        # Готовый перевод становится «имеющимся» — следующая выгрузка
        # с галочкой «только непереведённые» его учтёт.
        self.add_translation(job["id"], imp["lang"], "result.po", out.read_bytes(),
                             source_note=f"Импорт №{import_id} (выгрузка №{exp['id']})")
        return result

    def default_result_name(self, import_id: int) -> str:
        imp = self.import_(import_id)
        job = self.job(self.export(imp["export_id"])["job_id"])
        return f"{safe_filename(Path(job['source_filename']).stem)}_{imp['lang']}.po"

    # ---------------------------------------------------------- предпросмотр
    def job_preview(self, job_id: int) -> dict:
        """Строки файла (уникальные тексты) и имеющиеся переводы по языкам."""
        po = self.source_po(job_id)
        units = build_units(po)
        existing = self.latest_translations(job_id)
        langs = list(dict.fromkeys(DEFAULT_TARGETS + sorted(existing)))
        rows = []
        for unit in units:
            ref = unit.keys[0]
            tr = {lang: _translation_text(existing.get(lang, {}), ref) for lang in langs}
            rows.append({"n": unit.number, "text": unit.text, "tr": tr,
                         "missing": any(not tr[lang] for lang in langs)})
        done = {lang: sum(1 for r in rows if r["tr"][lang]) for lang in langs}
        return {"rows": rows, "langs": langs, "done": done}

    def import_preview(self, import_id: int) -> list[dict]:
        """Оригинал ↔ перевод из загруженного файла, с пометкой проблемных строк."""
        imp = self.import_(import_id)
        exp = self.export(imp["export_id"])
        map_data = load_map(exp["map_path"])
        try:
            rows = self.import_rows(imp)
        except DocxReadError:
            return []
        edits = self.import_edits(imp)
        by_number: dict[int, list] = {}
        for row in rows:
            if row.number is not None:
                by_number.setdefault(row.number, []).append(row)
        result = []
        for unit in map_data["units"]:
            n = unit["n"]
            found = by_number.get(n, [])
            texts = [r.text.strip() for r in found if r.text.strip()]
            text = texts[0] if texts else ""
            level, why = "", ""
            if not found:
                level, why = "bad", "Строки с этим номером нет в файле"
            elif any(r.mixed for r in found):
                level, why = "bad", "Слова попали в столбец «№» — перевод, скорее всего, испорчен"
            elif not text:
                level, why = "bad", "Пустой перевод"
            elif len(set(texts)) > 1:
                level, why = "bad", "Номер встречается несколько раз с разными переводами"
            elif text == unit["text"].strip() and any("а" <= ch.lower() <= "я" for ch in text):
                level, why = "warn", "Совпадает с оригиналом — возможно, не переведено"
            result.append({"n": n, "text": unit["text"], "tr": text, "level": level, "why": why,
                           "edited": n in edits})
        known = {u["n"] for u in map_data["units"]}
        for row in rows:
            if row.number is None or row.number not in known:
                result.append({"n": row.number_raw or "?", "text": "", "tr": row.text.strip(),
                               "level": "bad", "why": "Неизвестный номер — такой строки не было в выгрузке",
                               "edited": False, "unknown": True})
        return result


def clean_folder(folder: str) -> str:
    folder = " ".join((folder or "").split())[:100]
    return "" if folder.lower() == NO_FOLDER.lower() else folder


def _translation_text(existing: dict, ref: dict) -> str:
    """Перевод записи для показа: для множественных форм — нужная форма."""
    value = existing.get(ref["key"])
    if not value:
        return ""
    if value["msgstr_plural"]:
        return (value["msgstr_plural"].get(0 if ref["field"] == "msgid" else 1) or "").strip()
    return value["msgstr"].strip()
