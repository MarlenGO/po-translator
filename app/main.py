"""Веб-интерфейс PO Translator (FastAPI + шаблоны Jinja2, без сборки фронтенда)."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .checker import Checker, count_rule_errors
from .client_xlsx import export_client_xlsx
from .converter import FORMATS, Converter, UserError, safe_filename
from .data import TEMPLATE_FIELDS, DataService
from .po_diff import compare_files
from .languages import DEFAULT_TARGETS, LANGUAGES, language_name
from .po_validate import find_msgfmt
from .rules import RULES
from .ui import highlight, icon, plural, show_ws
from . import updater
from .version import APP_NAME, GITHUB_REPO, __version__
from .xlsx_io import use_shared_strings

APP_DIR = Path(__file__).resolve().parent
BASE_DIR = APP_DIR.parent
MAX_UPLOAD = 50 * 1024 * 1024  # 50 МБ
MEDIA = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def default_data_dir() -> Path:
    """Где хранятся данные.

    Установленная программа (.exe) — в %LOCALAPPDATA%\\PO Translator\\data: туда можно
    писать без прав администратора, и обновление/удаление программы данные не трогает.
    Запуск из исходников — в папке data/ рядом с кодом.
    """
    if os.environ.get("PO_TRANSLATOR_DATA"):
        return Path(os.environ["PO_TRANSLATOR_DATA"])
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME / "data"
    return BASE_DIR / "data"


def create_app(data_dir: Path | None = None) -> FastAPI:
    data_dir = Path(data_dir or default_data_dir())
    conv = Converter(data_dir)
    app = FastAPI(title="PO Translator")
    app.state.conv = conv
    checker = Checker(conv)
    app.state.checker = checker
    data = DataService(conv, checker)
    app.state.data = data
    app.state.update_info = None      # последняя найденная новая версия (для значка в меню)
    app.state.shutdown = None         # ставит run.py: закрыть программу
    app.state.show_window = None      # ставит run.py: показать окно программы
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=APP_DIR / "templates")
    def asset(name: str) -> str:
        """Ссылка на файл из static/ с меткой версии: после обновления программы
        браузер берёт свежий файл, а не старый из кэша."""
        path = APP_DIR / "static" / name
        stamp = int(path.stat().st_mtime) if path.exists() else 0
        return f"/static/{name}?v={__version__}-{stamp}"

    templates.env.globals["asset"] = asset
    templates.env.globals.update(LANGUAGES=LANGUAGES, language_name=language_name,
                                 DEFAULT_TARGETS=DEFAULT_TARGETS, FORMATS=FORMATS, icon=icon,
                                 RULES=RULES, APP_VERSION=__version__,
                                 update_info=lambda: app.state.update_info)
    templates.env.filters["fromjson"] = json.loads
    templates.env.filters["hl"] = highlight
    templates.env.filters["ws"] = show_ws
    templates.env.filters["plural"] = plural

    def render(request: Request, name: str, status: int = 200, **ctx):
        return templates.TemplateResponse(request, name, ctx, status_code=status)

    async def read_upload(upload: UploadFile) -> bytes:
        data = await upload.read()
        if not data:
            raise UserError("Файл не выбран или пустой.")
        if len(data) > MAX_UPLOAD:
            raise UserError("Файл слишком большой (больше 50 МБ).")
        return data

    def back(url: str) -> RedirectResponse:
        return RedirectResponse(url, status_code=303)

    def download(path: str, filename: str, media: str) -> FileResponse:
        if not path or not Path(path).exists():
            raise UserError("Файл не найден в папке data/.")
        return FileResponse(path, media_type=media, filename=filename)

    @app.exception_handler(UserError)
    async def user_error(request: Request, exc: UserError):
        return render(request, "error.html", status=400, message=str(exc),
                      back_url=request.headers.get("referer") or "/")

    # ------------------------------------------------------------- страницы
    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        return render(request, "index.html", folders=conv.folders(), msgfmt=find_msgfmt(),
                      recent=conv.jobs()[:3])

    @app.get("/history", response_class=HTMLResponse)
    async def history(request: Request):
        return render(request, "history.html", history=conv.history())

    @app.post("/jobs")
    async def create_job(file: UploadFile = File(...), name: str = Form(""), folder: str = Form("")):
        job_id = conv.create_job(file.filename or "source.po", await read_upload(file), name, folder)
        return back(f"/jobs/{job_id}")

    @app.post("/jobs/{job_id}/folder")
    async def set_folder(job_id: int, folder: str = Form("")):
        conv.set_folder(job_id, folder)
        return back(f"/jobs/{job_id}")

    @app.get("/jobs/{job_id}", response_class=HTMLResponse)
    async def job_page(request: Request, job_id: int, export: int | None = None):
        job = conv.job(job_id)
        exports = [
            {"row": e, "imports": conv.imports(e["id"])} for e in conv.exports(job_id)
        ]
        translations = conv.translations(job_id)
        # язык → последний загруженный перевод (из любой выгрузки задания)
        lang_imports: dict = {}
        for e in exports:
            for i in e["imports"]:
                lang_imports.setdefault(i["lang"], i)
        return render(request, "job.html", job=job, exports=exports, translations=translations,
                      lang_imports=lang_imports,
                      has_existing=bool(translations), preview=conv.job_preview(job_id),
                      just_exported=export, folders=conv.folders(),
                      checks=checker.checks_for_job(job_id),
                      section_id=data.version(job["version_id"])["section_id"]
                      if job["version_id"] and conv.db.get("versions", job["version_id"]) else None)

    @app.post("/jobs/{job_id}/delete")
    async def delete_job(job_id: int):
        conv.delete_job(job_id)
        return back("/")

    @app.post("/jobs/{job_id}/translations")
    async def add_translation(job_id: int, lang: str = Form(...), lang_other: str = Form(""),
                              file: UploadFile = File(...)):
        lang = lang_other.strip() if lang == "other" else lang
        conv.add_translation(job_id, lang, file.filename or "translation.po", await read_upload(file))
        return back(f"/jobs/{job_id}")

    @app.post("/jobs/{job_id}/exports")
    async def create_export(job_id: int, targets: list[str] = Form([]),
                            targets_other: str = Form(""), only_untranslated: str = Form(""),
                            fmt: str = Form("xlsx")):
        targets = list(targets) + [t.strip() for t in targets_other.split(",") if t.strip()]
        export_id = conv.create_export(job_id, targets, only_untranslated == "1", fmt)
        return back(f"/jobs/{job_id}?export={export_id}#export-{export_id}")

    @app.get("/exports/{export_id}/file")
    async def export_file(export_id: int):
        exp = conv.export(export_id)
        if exp["file_path"].lower().endswith(".xlsx") and Path(exp["file_path"]).exists():
            use_shared_strings(exp["file_path"])  # выгрузки старых версий — к виду «как у Excel»
        return download(exp["file_path"], Path(exp["file_path"]).name,
                        MEDIA[Path(exp["file_path"]).suffix.lower()])

    @app.get("/exports/{export_id}/map")
    async def export_map(export_id: int):
        exp = conv.export(export_id)
        return download(exp["map_path"], f"map_{export_id}.json", "application/json")

    @app.post("/jobs/{job_id}/imports")
    async def create_job_import(job_id: int, export_id: int = Form(...), lang: str = Form(...),
                                lang_other: str = Form(""), add_header: str = Form(""),
                                wrap: str = Form(""), file: UploadFile = File(...)):
        if conv.export(export_id)["job_id"] != job_id:
            raise UserError("Выгрузка не относится к этому заданию.")
        lang = lang_other.strip() if lang == "other" else lang
        import_id = conv.create_import(export_id, lang, file.filename or "", await read_upload(file),
                                       add_header=add_header == "1", one_line=wrap != "1")
        return back(f"/imports/{import_id}")

    @app.post("/exports/{export_id}/imports")
    async def create_import(export_id: int, lang: str = Form(...), lang_other: str = Form(""),
                            add_header: str = Form(""), wrap: str = Form(""),
                            file: UploadFile = File(...)):
        lang = lang_other.strip() if lang == "other" else lang
        import_id = conv.create_import(export_id, lang, file.filename or "", await read_upload(file),
                                       add_header=add_header == "1", one_line=wrap != "1")
        return back(f"/imports/{import_id}")

    @app.get("/imports/{import_id}", response_class=HTMLResponse)
    async def import_page(request: Request, import_id: int):
        imp = conv.import_(import_id)
        exp = conv.export(imp["export_id"])
        job = conv.job(exp["job_id"])
        return render(request, "import.html", imp=imp, exp=exp, job=job,
                      report=json.loads(imp["report_json"]),
                      result=json.loads(imp["result_json"]) if imp["result_json"] else None,
                      default_name=conv.default_result_name(import_id),
                      preview=conv.import_preview(import_id),
                      rule_errors=count_rule_errors(imp["result_path"], imp["lang"])
                      if imp["status"] == "applied" else 0)

    @app.post("/imports/{import_id}/rows/{number}")
    async def edit_row(import_id: int, number: int, text: str = Form(""), revert: str = Form("")):
        """Правка перевода строки прямо в предпросмотре (вызывается из JS)."""
        try:
            conv.edit_import_row(import_id, number, None if revert == "1" else text)
        except UserError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return {"ok": True}

    @app.post("/imports/{import_id}/apply")
    async def apply_import(import_id: int, force: str = Form("")):
        conv.apply_import(import_id, force=force == "1")
        # задание из раздела «Данные» — готовый перевод сразу попадает в версию раздела
        data.sync_job(conv.export(conv.import_(import_id)["export_id"])["job_id"])
        return back(f"/imports/{import_id}#result")

    @app.get("/imports/{import_id}/po")
    async def import_po(import_id: int, filename: str = ""):
        imp = conv.import_(import_id)
        name = safe_filename(filename) if filename.strip() else conv.default_result_name(import_id)
        if not name.lower().endswith(".po"):
            name += ".po"
        return download(imp["result_path"], name, "text/x-gettext-translation")

    @app.get("/imports/{import_id}/file")
    async def import_file(import_id: int):
        imp = conv.import_(import_id)
        return download(imp["file_path"], imp["file_name"], MEDIA[Path(imp["file_path"]).suffix.lower()])

    # ------------------------------------------------- этап 2: проверка
    def check_url(check_id: int, file_id: int | None = None) -> str:
        return f"/checks/{check_id}" + (f"?file={file_id}" if file_id else "")

    @app.get("/checks", response_class=HTMLResponse)
    async def checks_page(request: Request):
        return render(request, "checks.html", checks=checker.checks(), jobs=conv.jobs())

    @app.post("/checks")
    async def create_check(files: list[UploadFile] = File(...), lang: str = Form(""),
                           name: str = Form("")):
        data = []
        for f in files:
            if f.filename:
                data.append((f.filename, await read_upload(f)))
        return back(check_url(checker.create(data, lang=lang, name=name)))

    @app.post("/jobs/{job_id}/check")
    async def create_job_check(job_id: int):
        return back(check_url(checker.create_from_job(job_id)))

    @app.get("/checks/{check_id}", response_class=HTMLResponse)
    async def check_page(request: Request, check_id: int, file: int | None = None):
        chk = checker.check_row(check_id)
        files = checker.files(check_id)
        if not files:
            raise UserError("В проверке нет файлов.")
        current = next((f for f in files if f["id"] == file), files[0])
        tabs = []
        for f in files:
            rows = checker.rows(f["id"])
            tabs.append({"file": f, "errors": sum(1 for r in rows if r.level == "error"),
                         "warnings": sum(1 for r in rows if r.level == "warning"),
                         "rows": rows if f["id"] == current["id"] else None})
        rows = next(t["rows"] for t in tabs if t["rows"] is not None)
        job = conv.db.get("jobs", chk["job_id"]) if chk["job_id"] else None
        version = conv.db.get("versions", chk["version_id"]) if chk["version_id"] else None
        section = data.node(version["section_id"]) if version else None
        return render(request, "check.html", chk=chk, tabs=tabs, file=current, rows=rows,
                      version=version, section=section,
                      summary=checker.summary(rows), validation=checker.validation(current["id"]),
                      last=checker.last_batch(current["id"]), history=checker.history(current["id"]),
                      changed=checker.changed_count(current["id"]), job=job,
                      has_header=checker.has_header(current["id"]),
                      repairs=json.loads(current["repairs_json"] or "[]"))

    @app.post("/checks/{check_id}/delete")
    async def delete_check(check_id: int):
        checker.check_row(check_id)
        checker.delete(check_id)
        return back("/checks")

    def file_back(file_id: int, anchor: str = "") -> RedirectResponse:
        f = checker.file(file_id)
        return back(check_url(f["check_id"], file_id) + anchor)

    @app.post("/check-files/{file_id}/rows/{idx}/{form}")
    async def check_edit_row(file_id: int, idx: int, form: int, text: str = Form("")):
        try:
            checker.edit(file_id, idx, form, text)
        except UserError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return {"ok": True}

    @app.post("/check-files/{file_id}/rows/{idx}/{form}/fix")
    async def check_fix_row(file_id: int, idx: int, form: int):
        try:
            checker.fix_row(file_id, idx, form)
        except UserError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return {"ok": True}

    @app.get("/check-files/{file_id}/fix/{rule_id}", response_class=HTMLResponse)
    async def check_fix_preview(request: Request, file_id: int, rule_id: str):
        f = checker.file(file_id)
        return render(request, "check_fix.html", file=f, chk=checker.check_row(f["check_id"]),
                      rule=RULES.get(rule_id), changes=checker.preview_rule_fix(file_id, rule_id))

    @app.post("/check-files/{file_id}/fix/{rule_id}")
    async def check_fix_rule(file_id: int, rule_id: str):
        checker.fix_rule(file_id, rule_id)
        return file_back(file_id)

    @app.post("/check-files/{file_id}/undo")
    async def check_undo(file_id: int):
        checker.undo(file_id)
        return file_back(file_id)

    @app.post("/check-files/{file_id}/header")
    async def check_header(file_id: int):
        checker.add_header(file_id)
        return file_back(file_id)

    @app.post("/check-files/{file_id}/save-to-job")
    async def check_save_to_job(file_id: int):
        f = checker.file(file_id)
        chk = checker.check_row(f["check_id"])
        if chk["version_id"]:
            data.save_check_file(file_id)
            return back(f"/data/{data.version(chk['version_id'])['section_id']}")
        checker.save_to_job(file_id)
        data.sync_job(chk["job_id"])
        return back(f"/jobs/{chk['job_id']}")

    @app.get("/check-files/{file_id}/po")
    async def check_po(file_id: int, filename: str = ""):
        f = checker.file(file_id)
        name = safe_filename(filename) if filename.strip() else f["filename"]
        if not name.lower().endswith(".po"):
            name += ".po"
        return download(f["work_path"], name, "text/x-gettext-translation")

    @app.get("/check-files/{file_id}/original")
    async def check_original(file_id: int):
        f = checker.file(file_id)
        return download(f["orig_path"], f["filename"], "text/x-gettext-translation")

    # ------------------------------------------------- этап 3: «Данные»
    def node_or_none(node_id):
        return None if node_id in (None, "", "root") else int(node_id)

    def data_page(request: Request, node_id: int | None):
        node = data.node(node_id) if node_id else None
        ctx = {"tree": data.tree(), "node": node, "crumbs": data.path(node_id) if node else []}
        if node is None:
            ctx["children"] = data.children(None)
        elif node["kind"] == "folder":
            ctx["children"] = data.children(node_id)
        else:
            info = data.section_info(node_id)
            ctx.update(info=info, versions=data.versions(node_id),
                       translations=data.translations(info["version"]["id"]) if info["version"] else [],
                       jobs=data.jobs_for_version(info["version"]["id"]) if info["version"] else [],
                       filename=lambda lang: data.filename(info["version"]["id"], lang))
        if node is not None:
            ctx["delete_info"] = data.delete_summary(node_id)
            ctx["move_targets"] = [(n["id"], data.path_text(n["id"])) for n in data.nodes()
                                   if n["kind"] == "folder" and n["id"] not in data.descendants(node_id)]
        return render(request, "data.html", **ctx)

    @app.get("/data", response_class=HTMLResponse)
    async def data_root(request: Request):
        return data_page(request, None)

    @app.get("/data/{node_id}", response_class=HTMLResponse)
    async def data_node(request: Request, node_id: int):
        return data_page(request, node_id)

    @app.post("/data/nodes")
    async def data_create(parent_id: str = Form(""), name: str = Form(...), kind: str = Form("folder")):
        return back(f"/data/{data.create_node(node_or_none(parent_id), name, kind)}")

    @app.post("/data/nodes/{node_id}/rename")
    async def data_rename(node_id: int, name: str = Form(...)):
        data.rename(node_id, name)
        return back(f"/data/{node_id}")

    @app.post("/data/nodes/{node_id}/move")
    async def data_move(node_id: int, parent_id: str = Form("")):
        data.move(node_id, node_or_none(parent_id))
        return back(f"/data/{node_id}")

    @app.post("/data/nodes/{node_id}/delete")
    async def data_delete(node_id: int):
        parent = data.delete(node_id)
        return back(f"/data/{parent}" if parent else "/data")

    @app.post("/data/nodes/{node_id}/targets")
    async def data_targets(node_id: int, targets: list[str] = Form([]), targets_other: str = Form("")):
        data.set_targets(node_id, list(targets) + [t.strip() for t in targets_other.split(",") if t.strip()])
        return back(f"/data/{node_id}")

    @app.post("/data/nodes/{node_id}/versions")
    async def data_add_version(node_id: int, file: UploadFile = File(...), comment: str = Form("")):
        vid = data.add_version(node_id, file.filename or "source.po", await read_upload(file), comment)
        return back(f"/versions/{vid}")

    @app.get("/versions/{version_id}", response_class=HTMLResponse)
    async def version_page(request: Request, version_id: int, base: int | None = None):
        v = data.version(version_id)
        section = data.node(v["section_id"])
        prev = data.version(base) if base else data.previous_version(version_id)
        if prev is not None and prev["section_id"] != v["section_id"]:
            raise UserError("Сравнивать можно только версии одного раздела.")
        diff = data.diff(prev["id"], version_id) if prev else None
        return render(request, "version.html", v=v, section=section, prev=prev, diff=diff,
                      crumbs=data.path(section["id"]), versions=data.versions(section["id"]),
                      old_tr=data.translation_texts(prev["id"]) if prev else {},
                      new_tr=data.translation_texts(version_id),
                      carried=json.loads(v["diff_json"]).get("carried", {}) if v["diff_json"] and not base else {},
                      jobs=data.jobs_for_version(version_id), base=base)

    @app.get("/versions/{version_id}/source")
    async def version_source(version_id: int, filename: str = ""):
        v = data.version(version_id)
        name = safe_filename(filename) if filename.strip() else data.filename(version_id, "ru")
        return download(v["path"], name if name.lower().endswith(".po") else name + ".po",
                        "text/x-gettext-translation")

    @app.post("/versions/{version_id}/translations")
    async def version_add_translation(version_id: int, lang: str = Form(...), file: UploadFile = File(...)):
        data.add_translation(version_id, lang, file.filename or "translation.po", await read_upload(file))
        return back(f"/data/{data.version(version_id)['section_id']}")

    @app.get("/section-translations/{tid}/po")
    async def section_translation_po(tid: int, filename: str = ""):
        row = data.translation(tid)
        name = safe_filename(filename) if filename.strip() else data.filename(row["version_id"], row["lang"])
        return download(row["path"], name if name.lower().endswith(".po") else name + ".po",
                        "text/x-gettext-translation")

    @app.post("/versions/{version_id}/job")
    async def version_job(version_id: int):
        return back(f"/jobs/{data.start_job(version_id)}")

    @app.post("/versions/{version_id}/check")
    async def version_check(version_id: int):
        return back(check_url(data.start_check(version_id)))

    # сравнение двух файлов не из базы
    @app.get("/compare", response_class=HTMLResponse)
    async def compare_form(request: Request):
        return render(request, "compare.html", result=None)

    @app.post("/compare", response_class=HTMLResponse)
    async def compare_run(request: Request, original: UploadFile = File(...), translated: UploadFile = File(...)):
        orig = data._parse(await read_upload(original), original.filename or "оригинал")
        tr = data._parse(await read_upload(translated), translated.filename or "перевод")
        return render(request, "compare.html", result=compare_files(orig, tr),
                      names=(original.filename, translated.filename))

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request, saved: int = 0):
        return render(request, "settings.html", template=data.template(), fields=TEMPLATE_FIELDS, saved=saved,
                      version=__version__, installed=updater.is_installed(), data_dir=str(conv.data_dir),
                      repo=GITHUB_REPO)

    # ----------------------------------------------------- версия и обновления
    @app.get("/api/health")
    async def health():
        return {"app": APP_NAME, "version": __version__}

    @app.get("/api/update/check")
    async def update_check():
        try:
            rel = updater.check()
        except updater.UpdateError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
        newer = updater.is_newer(rel.version)
        app.state.update_info = rel.to_dict() if newer else None
        return {"ok": True, "current": __version__, "newer": newer, "installed": updater.is_installed(),
                "release": rel.to_dict()}

    @app.post("/api/update/install")
    async def update_install():
        if not updater.is_installed():
            return JSONResponse({"ok": False, "error": "Программа запущена из исходников (run.bat) — обновите "
                                 "её командой git pull или скачайте установщик со страницы выпуска."},
                                status_code=400)
        try:
            rel = updater.check()
            if not updater.is_newer(rel.version):
                return JSONResponse({"ok": False, "error": "Уже установлена последняя версия."}, status_code=400)
            path = updater.download(rel)
            updater.run_installer(path)
        except updater.UpdateError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
        stop_soon()   # установщик заменит файлы и сам запустит новую версию
        return {"ok": True, "version": rel.version}

    def stop_soon(delay: float = 0.8) -> None:
        def stop():
            time.sleep(delay)
            if app.state.shutdown:
                app.state.shutdown()
            time.sleep(3)
            os._exit(0)   # на случай, если сервер не остановился сам
        threading.Thread(target=stop, daemon=True).start()

    @app.post("/api/quit")
    async def quit_app():
        if app.state.shutdown is None:
            return JSONResponse({"ok": False, "error": "Закройте окно, в котором запущена программа."},
                                status_code=400)
        stop_soon(0.3)
        return {"ok": True}

    @app.post("/api/show")
    async def show_window():
        """Повторный запуск ярлыком: вместо второй копии всплывает уже открытое окно."""
        if app.state.show_window:
            app.state.show_window()
        return {"ok": True}

    @app.post("/api/open-data")
    async def open_data():
        if hasattr(os, "startfile"):
            os.startfile(conv.data_dir)  # type: ignore[attr-defined]
        return {"ok": True}

    @app.post("/settings")
    async def settings_save(filename_template: str = Form("")):
        data.set_template(filename_template)
        return back("/settings?saved=1")

    @app.get("/jobs/{job_id}/source")
    async def job_source(job_id: int):
        job = conv.job(job_id)
        return download(job["source_path"], job["source_filename"], "text/x-gettext-translation")

    @app.get("/translations/{tid}/po")
    async def translation_po(tid: int):
        row = conv.db.get("translations", tid)
        if row is None:
            raise UserError("Перевод не найден.")
        job = conv.job(row["job_id"])
        name = f"{safe_filename(Path(job['source_filename']).stem)}_{row['lang']}.po"
        return download(row["path"], name, "text/x-gettext-translation")

    # ------------------------------------------- Excel для заказчика: № | Русский | перевод
    def client_excel(po_path: str | None, lang: str, name: str, key: str) -> FileResponse:
        if not po_path or not Path(po_path).exists():
            raise UserError("Файл перевода не найден в папке data/.")
        out = conv.data_dir / "excel" / f"{key}.xlsx"     # каждый раз собирается заново
        export_client_xlsx(po_path, lang, out)
        return download(str(out), safe_filename(Path(name).stem) + ".xlsx", MEDIA[".xlsx"])

    @app.get("/imports/{import_id}/xlsx")
    async def import_xlsx(import_id: int):
        imp = conv.import_(import_id)
        return client_excel(imp["result_path"], imp["lang"], conv.default_result_name(import_id),
                            f"import_{import_id}")

    @app.get("/translations/{tid}/xlsx")
    async def translation_xlsx(tid: int):
        row = conv.db.get("translations", tid)
        if row is None:
            raise UserError("Перевод не найден.")
        job = conv.job(row["job_id"])
        return client_excel(row["path"], row["lang"],
                            f"{safe_filename(Path(job['source_filename']).stem)}_{row['lang']}", f"tr_{tid}")

    @app.get("/section-translations/{tid}/xlsx")
    async def section_translation_xlsx(tid: int):
        row = data.translation(tid)
        return client_excel(row["path"], row["lang"], data.filename(row["version_id"], row["lang"]),
                            f"sec_{tid}")

    return app
