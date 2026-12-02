"""SQLite-база. Сами файлы лежат в папке data/, в базе — пути и служебные данные.

Этап 1:
  jobs          — загруженный исходный .po (задание на перевод);
  translations  — ранее сделанные переводы, загруженные к заданию (по языку);
  exports       — выгрузки для перевода (Excel или Word + карта выгрузки map.json);
  imports       — загруженные переведённые файлы, отчёт и итоговый .po.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT '',   -- папка в истории ('' — «Без папки»)
    source_filename TEXT NOT NULL,
    source_path TEXT NOT NULL,
    entries INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS translations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    filename TEXT NOT NULL,
    path TEXT NOT NULL,
    translated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    targets TEXT NOT NULL,
    only_untranslated INTEGER NOT NULL,
    units INTEGER NOT NULL,
    entries INTEGER NOT NULL,
    format TEXT NOT NULL DEFAULT 'xlsx',   -- xlsx | docx
    file_path TEXT NOT NULL,
    map_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    export_id INTEGER NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    report_json TEXT NOT NULL,
    status TEXT NOT NULL,              -- checked | applied
    add_header INTEGER NOT NULL DEFAULT 1,
    result_path TEXT,
    result_json TEXT,
    edits_json TEXT,                   -- правки строк из предпросмотра: {"№": "перевод"}
    one_line INTEGER NOT NULL DEFAULT 1,  -- переводы в .po одной строкой, без переносов
    created_at TEXT NOT NULL
);

-- Этап 3: дерево «Данные», версии выгрузок ELMA365 и переводы к ним
CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,                -- folder | section
    targets TEXT NOT NULL DEFAULT 'en,kk',  -- языки перевода раздела
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    source_filename TEXT NOT NULL,
    path TEXT NOT NULL,                -- копия выгрузки, не меняется
    entries INTEGER NOT NULL DEFAULT 0,
    diff_json TEXT,                    -- сводка сравнения с предыдущей версией
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS section_translations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    path TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    translated INTEGER NOT NULL DEFAULT 0,
    fuzzy INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Этап 2: проверка переводов
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,  -- если открыта из задания
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS check_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    check_id INTEGER NOT NULL REFERENCES checks(id) ON DELETE CASCADE,
    lang TEXT NOT NULL,
    filename TEXT NOT NULL,
    orig_path TEXT NOT NULL,          -- копия загруженного файла, не меняется
    work_path TEXT NOT NULL,          -- рабочая копия, в неё пишутся исправления
    repairs_json TEXT,                -- починка синтаксиса при загрузке (было → стало)
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS check_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id INTEGER NOT NULL REFERENCES check_files(id) ON DELETE CASCADE,
    batch INTEGER NOT NULL,           -- одно действие пользователя = одна пачка (для отмены)
    label TEXT NOT NULL,
    idx INTEGER NOT NULL,             -- номер записи среди переводимых
    form INTEGER NOT NULL,            -- -1 — msgstr, иначе номер msgstr[n]
    old TEXT NOT NULL,
    new TEXT NOT NULL,
    old_fuzzy INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)

    @staticmethod
    def _migrate(conn) -> None:
        """Обновление базы прежних версий: переименования и новые столбцы."""
        def columns(table):
            return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if "docx_path" in columns("exports"):
            conn.execute("ALTER TABLE exports RENAME COLUMN docx_path TO file_path")
        if "format" not in columns("exports"):
            conn.execute("ALTER TABLE exports ADD COLUMN format TEXT NOT NULL DEFAULT 'docx'")
        if "docx_path" in columns("imports"):
            conn.execute("ALTER TABLE imports RENAME COLUMN docx_path TO file_path")
            conn.execute("ALTER TABLE imports RENAME COLUMN docx_filename TO file_name")
        if "folder" not in columns("jobs"):
            conn.execute("ALTER TABLE jobs ADD COLUMN folder TEXT NOT NULL DEFAULT ''")
        if "edits_json" not in columns("imports"):
            conn.execute("ALTER TABLE imports ADD COLUMN edits_json TEXT")
        if "one_line" not in columns("imports"):
            conn.execute("ALTER TABLE imports ADD COLUMN one_line INTEGER NOT NULL DEFAULT 1")
        # этап 3: задание и проверка могут быть открыты из версии раздела «Данные»
        if "version_id" not in columns("jobs"):
            conn.execute("ALTER TABLE jobs ADD COLUMN version_id INTEGER")
        if "version_id" not in columns("checks"):
            conn.execute("ALTER TABLE checks ADD COLUMN version_id INTEGER")

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def insert(self, table: str, **values) -> int:
        values.setdefault("created_at", now())
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with self.connect() as conn:
            cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))
            return cur.lastrowid

    def update(self, table: str, row_id: int, **values) -> None:
        sets = ", ".join(f"{k} = ?" for k in values)
        with self.connect() as conn:
            conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*values.values(), row_id))

    def get(self, table: str, row_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()

    def query(self, sql: str, *params) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(sql, params).fetchall()

    def delete(self, table: str, row_id: int) -> None:
        with self.connect() as conn:
            conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
