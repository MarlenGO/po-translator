"""Этап 3: раздел «Данные» — дерево папок, разделы, версии выгрузок и переводы.

Дерево: папки любой вложенности, в папках — разделы (лист дерева).
Раздел: версии выгрузки ELMA365 (русский оригинал) и переводы к каждой версии.
Новая версия сравнивается с предыдущей, и переводы переносятся сами:
без изменений — как есть, изменённые — черновиком (fuzzy), новые — пустые.

Все загруженные файлы хранятся копиями в data/sections/ и не меняются.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import polib

from .checker import Checker
from .converter import Converter, UserError, safe_filename
from .languages import DEFAULT_TARGETS, normalize_lang
from .po_diff import Diff, carry_translation, diff_po
from .po_io import (PoReadError, entry_key, is_translated, load_po, parse_po_text, po_to_string,
                    translatable_entries)

DEFAULT_TEMPLATE = "{папка}_{раздел}_{язык}_{дата}_v{версия}.po"
TEMPLATE_FIELDS = ["папка", "путь", "раздел", "язык", "дата", "версия"]


class DataService:
    def __init__(self, conv: Converter, checker: Checker):
        self.conv = conv
        self.checker = checker
        self.db = conv.db
        self.root = conv.data_dir / "sections"

    # ============================================================== настройки
    def setting(self, key: str, default: str = "") -> str:
        rows = self.db.query("SELECT value FROM settings WHERE key = ?", key)
        return rows[0]["value"] if rows else default

    def set_setting(self, key: str, value: str) -> None:
        with self.db.connect() as conn:
            conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    def template(self) -> str:
        return self.setting("filename_template", DEFAULT_TEMPLATE)

    def set_template(self, template: str) -> None:
        template = template.strip() or DEFAULT_TEMPLATE
        unknown = [f for f in re.findall(r"\{([^}]*)\}", template) if f not in TEMPLATE_FIELDS]
        if unknown:
            raise UserError("Неизвестные поля в шаблоне: " + ", ".join("{" + f + "}" for f in unknown)
                            + ". Можно: " + ", ".join("{" + f + "}" for f in TEMPLATE_FIELDS) + ".")
        self.set_setting("filename_template", template)

    def filename(self, version_id: int, lang: str) -> str:
        v = self.version(version_id)
        section = self.node(v["section_id"])
        parents = self.path(section["id"])[:-1]
        values = {
            "папка": parents[-1]["name"] if parents else "",
            "путь": "_".join(p["name"] for p in parents),
            "раздел": section["name"],
            "язык": lang,
            "дата": v["created_at"][:10],
            "версия": str(v["number"]),
        }
        name = self.template()
        for k, val in values.items():
            name = name.replace("{" + k + "}", val)
        name = re.sub(r"_{2,}", "_", name).strip("_ ")
        name = safe_filename(name, f"{section['name']}_{lang}.po")
        return name if name.lower().endswith(".po") else name + ".po"

    # ================================================================ дерево
    def node(self, node_id: int):
        row = self.db.get("nodes", node_id)
        if row is None:
            raise UserError("Папка или раздел не найдены.")
        return row

    def nodes(self):
        return self.db.query("SELECT * FROM nodes ORDER BY kind DESC, name COLLATE NOCASE")

    def children(self, node_id: int | None):
        if node_id is None:
            return self.db.query("SELECT * FROM nodes WHERE parent_id IS NULL ORDER BY kind DESC, name COLLATE NOCASE")
        return self.db.query("SELECT * FROM nodes WHERE parent_id = ? ORDER BY kind DESC, name COLLATE NOCASE", node_id)

    def path(self, node_id: int) -> list:
        """Путь от корня до узла включительно."""
        out = []
        current = self.node(node_id)
        while current is not None:
            out.append(current)
            current = self.db.get("nodes", current["parent_id"]) if current["parent_id"] else None
        return out[::-1]

    def path_text(self, node_id: int) -> str:
        return " / ".join(n["name"] for n in self.path(node_id))

    def tree(self) -> list[dict]:
        """Вложенный список для бокового дерева."""
        rows = self.nodes()
        latest = {r["section_id"]: r["number"] for r in self.db.query(
            "SELECT section_id, MAX(number) AS number FROM versions GROUP BY section_id")}
        by_parent: dict = {}
        for r in rows:
            by_parent.setdefault(r["parent_id"], []).append(r)

        def build(parent):
            return [{"node": r, "version": latest.get(r["id"]), "children": build(r["id"])}
                    for r in by_parent.get(parent, [])]
        return build(None)

    def _check_name(self, parent_id: int | None, name: str, exclude: int | None = None) -> str:
        name = " ".join((name or "").split())[:120]
        if not name:
            raise UserError("Введите название.")
        if "/" in name:
            raise UserError("В названии нельзя использовать «/».")
        siblings = self.children(parent_id)
        if any(s["name"].lower() == name.lower() and s["id"] != exclude for s in siblings):
            raise UserError(f"Здесь уже есть «{name}».")
        return name

    def _check_parent(self, parent_id: int | None) -> None:
        if parent_id is not None and self.node(parent_id)["kind"] != "folder":
            raise UserError("Внутри раздела не может быть других папок и разделов.")

    def create_node(self, parent_id: int | None, name: str, kind: str) -> int:
        if kind not in ("folder", "section"):
            raise UserError("Можно создать папку или раздел.")
        self._check_parent(parent_id)
        name = self._check_name(parent_id, name)
        return self.db.insert("nodes", parent_id=parent_id, name=name, kind=kind,
                              targets=",".join(DEFAULT_TARGETS))

    def ensure_path(self, names: list[str]) -> int | None:
        """Папки по пути (создаются, если их нет). Возвращает id последней."""
        parent = None
        for name in names:
            name = " ".join(name.split())
            if not name:
                continue
            found = [c for c in self.children(parent) if c["name"].lower() == name.lower() and c["kind"] == "folder"]
            parent = found[0]["id"] if found else self.create_node(parent, name, "folder")
        return parent

    def rename(self, node_id: int, name: str) -> None:
        node = self.node(node_id)
        self.db.update("nodes", node_id, name=self._check_name(node["parent_id"], name, exclude=node_id))

    def descendants(self, node_id: int) -> list[int]:
        out, todo = [], [node_id]
        while todo:
            current = todo.pop()
            out.append(current)
            todo += [c["id"] for c in self.children(current)]
        return out

    def move(self, node_id: int, parent_id: int | None) -> None:
        node = self.node(node_id)
        self._check_parent(parent_id)
        if parent_id is not None and parent_id in self.descendants(node_id):
            raise UserError("Нельзя переместить папку внутрь самой себя.")
        self._check_name(parent_id, node["name"], exclude=node_id)
        self.db.update("nodes", node_id, parent_id=parent_id)

    def delete_summary(self, node_id: int) -> dict:
        ids = self.descendants(node_id)
        marks = ",".join("?" * len(ids))
        nodes = self.db.query(f"SELECT kind FROM nodes WHERE id IN ({marks})", *ids)
        versions = self.db.query(f"SELECT COUNT(*) AS n FROM versions WHERE section_id IN ({marks})", *ids)[0]["n"]
        return {"folders": sum(1 for n in nodes if n["kind"] == "folder") - (self.node(node_id)["kind"] == "folder"),
                "sections": sum(1 for n in nodes if n["kind"] == "section"), "versions": versions}

    def delete(self, node_id: int) -> int | None:
        node = self.node(node_id)
        ids = self.descendants(node_id)
        self.db.delete("nodes", node_id)          # остальное удалится каскадом
        for i in ids:
            shutil.rmtree(self.root / str(i), ignore_errors=True)
        return node["parent_id"]

    def set_targets(self, node_id: int, targets: list[str]) -> None:
        if self.node(node_id)["kind"] != "section":
            raise UserError("Языки задаются у раздела.")
        try:
            targets = list(dict.fromkeys(normalize_lang(t) for t in targets if t.strip()))
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        if not targets:
            raise UserError("Выберите хотя бы один язык.")
        self.db.update("nodes", node_id, targets=",".join(targets))

    # =============================================================== версии
    def version(self, version_id: int):
        row = self.db.get("versions", version_id)
        if row is None:
            raise UserError("Версия не найдена.")
        return row

    def versions(self, section_id: int):
        return self.db.query("SELECT * FROM versions WHERE section_id = ? ORDER BY number DESC", section_id)

    def latest_version(self, section_id: int):
        rows = self.versions(section_id)
        return rows[0] if rows else None

    def previous_version(self, version_id: int):
        v = self.version(version_id)
        rows = self.db.query("SELECT * FROM versions WHERE section_id = ? AND number < ? ORDER BY number DESC LIMIT 1",
                             v["section_id"], v["number"])
        return rows[0] if rows else None

    def version_dir(self, version_id: int) -> Path:
        v = self.version(version_id)
        return self.root / str(v["section_id"]) / f"v{v['number']}"

    def add_version(self, section_id: int, filename: str, content: bytes, comment: str = "") -> int:
        section = self.node(section_id)
        if section["kind"] != "section":
            raise UserError("Выгрузку можно загрузить только в раздел.")
        filename = safe_filename(filename, "source.po")
        if not filename.lower().endswith(".po"):
            raise UserError("Нужен файл с расширением .po.")
        po = self._parse(content, filename)
        entries = sum(1 for _ in translatable_entries(po))
        if not entries:
            raise UserError("В файле нет ни одной строки для перевода.")
        prev = self.latest_version(section_id)
        number = (prev["number"] + 1) if prev else 1
        vid = self.db.insert("versions", section_id=section_id, number=number, comment=comment.strip(),
                             source_filename=filename, path="", entries=entries)
        folder = self.root / str(section_id) / f"v{number}"
        (folder / "source").mkdir(parents=True, exist_ok=True)
        path = folder / "source" / filename
        path.write_bytes(content)                  # копия, больше не меняется
        self.db.update("versions", vid, path=str(path))

        if prev is not None:
            d = diff_po(load_po(prev["path"]), po)
            carried = {}
            for lang, row in self.current_translations(prev["id"]).items():
                new_tr, stats = carry_translation(po, load_po(row["path"]), d)
                self._store_translation(vid, lang, po_to_string(new_tr, wrap_msgstr=False).encode("utf-8"),
                                        f"Перенесено из версии {prev['number']}")
                carried[lang] = stats.__dict__
            self.db.update("versions", vid, diff_json=json.dumps(
                {"prev": prev["number"], **d.counts(), "carried": carried}, ensure_ascii=False))
        return vid

    def _parse(self, content: bytes, filename: str) -> polib.POFile:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UserError(f"«{filename}»: файл не в кодировке UTF-8.") from exc
        try:
            return parse_po_text(text)
        except PoReadError as exc:
            raise UserError(f"«{filename}»: {exc} Если файл повреждён, откройте его в разделе «Проверка» — "
                            "там кавычки чинятся автоматически.") from exc

    def diff(self, old_version_id: int, new_version_id: int) -> Diff:
        return diff_po(load_po(self.version(old_version_id)["path"]), load_po(self.version(new_version_id)["path"]))

    def translation_texts(self, version_id: int) -> dict[str, dict[str, str]]:
        """Язык → {ключ → перевод (первая форма)} по текущим переводам версии."""
        out = {}
        for lang, row in self.current_translations(version_id).items():
            texts = {}
            for e in translatable_entries(load_po(row["path"])):
                texts[entry_key(e)] = e.msgstr_plural.get(0, "") if e.msgid_plural else e.msgstr
            out[lang] = texts
        return out

    # ============================================================== переводы
    def translations(self, version_id: int):
        return self.db.query("SELECT * FROM section_translations WHERE version_id = ? ORDER BY id DESC", version_id)

    def translation(self, tid: int):
        row = self.db.get("section_translations", tid)
        if row is None:
            raise UserError("Перевод не найден.")
        return row

    def current_translations(self, version_id: int) -> dict:
        out = {}
        for row in self.translations(version_id):   # от новых к старым
            out.setdefault(row["lang"], row)
        return out

    def add_translation(self, version_id: int, lang: str, filename: str, content: bytes, note: str = "") -> int:
        self.version(version_id)
        try:
            lang = normalize_lang(lang)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        self._parse(content, filename)
        return self._store_translation(version_id, lang, content, note or safe_filename(filename))

    def _store_translation(self, version_id: int, lang: str, content: bytes, note: str) -> int:
        tid = self.db.insert("section_translations", version_id=version_id, lang=lang, path="", note=note)
        folder = self.version_dir(version_id) / "translations"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{tid}_{lang}.po"
        path.write_bytes(content)
        translated, fuzzy = self._count(version_id, path)
        self.db.update("section_translations", tid, path=str(path), translated=translated, fuzzy=fuzzy)
        return tid

    def _count(self, version_id: int, path: Path) -> tuple[int, int]:
        keys = {entry_key(e) for e in translatable_entries(load_po(self.version(version_id)["path"]))}
        translated = fuzzy = 0
        for e in translatable_entries(load_po(path)):
            if entry_key(e) not in keys:
                continue
            if "fuzzy" in e.flags and (e.msgstr or any(e.msgstr_plural.values())):
                fuzzy += 1
            elif is_translated(e):
                translated += 1
        return translated, fuzzy

    # ==================================================== связь с этапами 1–2
    def start_job(self, version_id: int) -> int:
        """Задание на перевод из версии: с уже готовыми переводами (в выгрузку пойдут только новые)."""
        v = self.version(version_id)
        section = self.node(v["section_id"])
        parents = self.path(section["id"])[:-1]
        job_id = self.conv.create_job(v["source_filename"], Path(v["path"]).read_bytes(),
                                      name=f"{section['name']} v{v['number']}",
                                      folder=" / ".join(p["name"] for p in parents))
        self.db.update("jobs", job_id, version_id=version_id)
        for lang, row in sorted(self.current_translations(version_id).items()):
            self.conv.add_translation(job_id, lang, Path(row["path"]).name, Path(row["path"]).read_bytes(),
                                      source_note=f"Из раздела, версия {v['number']}")
        return job_id

    def jobs_for_version(self, version_id: int):
        return self.db.query("SELECT * FROM jobs WHERE version_id = ? ORDER BY id DESC", version_id)

    def sync_job(self, job_id: int) -> list[str]:
        """Переводы задания → в его версию раздела (если задание открыто из раздела)."""
        job = self.conv.job(job_id)
        if not job["version_id"] or self.db.get("versions", job["version_id"]) is None:
            return []
        current = self.current_translations(job["version_id"])
        updated = []
        latest: dict = {}
        for row in self.conv.translations(job_id):
            latest.setdefault(row["lang"], row)
        for lang, row in latest.items():
            content = Path(row["path"]).read_bytes()
            have = current.get(lang)
            if have is not None and Path(have["path"]).read_bytes() == content:
                continue
            if row["filename"].startswith("Из раздела"):
                continue   # это переводы, которые мы сами положили в задание
            self._store_translation(job["version_id"], lang, content, f"Из задания «{job['name']}»")
            updated.append(lang)
        return updated

    def start_check(self, version_id: int) -> int:
        v = self.version(version_id)
        section = self.node(v["section_id"])
        current = self.current_translations(version_id)
        if not current:
            raise UserError("У этой версии ещё нет переводов.")
        check_id = self.db.insert("checks", name=f"{section['name']} v{v['number']}", job_id=None,
                                  version_id=version_id)
        for lang, row in sorted(current.items()):
            self.checker._add_file(check_id, self.filename(version_id, lang),
                                   Path(row["path"]).read_bytes(), lang, force_lang=True)
        return check_id

    def save_check_file(self, file_id: int) -> int:
        f = self.checker.file(file_id)
        chk = self.checker.check_row(f["check_id"])
        if not chk["version_id"]:
            raise UserError("Эта проверка не связана с разделом.")
        return self._store_translation(chk["version_id"], f["lang"], Path(f["work_path"]).read_bytes(),
                                       f"Проверка №{chk['id']}")

    # ================================================================ сводка
    def section_info(self, section_id: int) -> dict:
        section = self.node(section_id)
        v = self.latest_version(section_id)
        targets = section["targets"].split(",")
        langs = []
        if v is not None:
            current = self.current_translations(v["id"])
            for lang in list(dict.fromkeys(targets + sorted(current))):
                row = current.get(lang)
                langs.append({"lang": lang, "row": row, "target": lang in targets,
                              "translated": row["translated"] if row else 0,
                              "fuzzy": row["fuzzy"] if row else 0,
                              "total": v["entries"]})
        return {"section": section, "version": v, "langs": langs}


def now_date() -> str:
    return datetime.now().strftime("%Y-%m-%d")
