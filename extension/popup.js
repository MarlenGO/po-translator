// Интерфейс расширения: разделы «Перевод», «Проверка» и «Разница».
//
// Окно расширения закрывается, как только теряет фокус (выбор файла, переход
// на вкладку Яндекса), поэтому всё состояние сразу пишется в chrome.storage.local
// и восстанавливается при следующем открытии. Загруженные файлы не меняются:
// храним их текст и работаем с копиями.

import { stem, safeFilename, strip } from "./lib/py.js";
import {
  parsePo, poToString, decodePoBytes, translatableEntries, languageName, LANGUAGES, UserError,
} from "./lib/po.js";
import {
  buildUnits, analyzeImport, importPreview, rowsWithEdits, editImportRow, applyTranslations, fixYandexEntities,
} from "./lib/convert.js";
import { exportXlsx, exportDocx, readTranslatedRows, XLSX_MIME, DOCX_MIME } from "./lib/office.js";
import {
  createCheck, LangUnknownError, checkRows, summary, editRow, fixRow, previewRuleFix, fixRule,
  lastBatch, undo, changedCount, checkHasHeader, addHeader, validatePoText, countRuleErrors,
} from "./lib/checker.js";
import { compareFiles, newStringsPo } from "./lib/diff.js";

const YANDEX_URL = "https://translate.yandex.ru/doc";
const TARGETS = ["en", "kk"];
const PAGE = 100;  // сколько строк показывать сразу
const PO_MIME = "text/x-gettext-translation";

const VIEWS = {
  translate: { title: "Перевод", icon: "translate" },
  check: { title: "Проверка", icon: "check" },
  diff: { title: "Разница", icon: "diff" },
};

// --------------------------------------------------------------------------- иконки

const ICONS = {
  translate: '<path d="m5 8 6 6"/><path d="m4 14 6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/><path d="m22 22-5-10-5 10"/><path d="M14 18h6"/>',
  check: '<path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/><path d="M13 6h8"/><path d="M13 12h8"/><path d="M13 18h8"/>',
  diff: '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M13 6h3a2 2 0 0 1 2 2v7"/><path d="M11 18H8a2 2 0 0 1-2-2V9"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5"/><path d="M12 3v12"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
  external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  done: '<path d="M20 6 9 17l-5-5"/>',
  alert: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
  panel: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M15 3v18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  auto: '<rect width="20" height="14" x="2" y="3" rx="2"/><path d="M8 21h8"/><path d="M12 17v4"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  arrow: '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
};

const icon = (name) => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;

function esc(s) {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

// Подсказка при наведении (вместо постоянного текста под элементом).
const tip = (text, end = false) => ` data-tip="${esc(text)}"${end ? " data-tip-end" : ""}`;

// Переменные ELMA365, плейсхолдеры и теги подсвечиваем — видно, что Яндекс их не сломал.
const VAR_RE = /\{DateTime\([^)]*\)\}|\{\$[^}]*\}|\{\{[^}]*\}\}|\$\{[^}]*\}|\{[^{}\s]*\}|<[^>]+>|%\([^)]+\)[sd]|%[sd]/g;

function hl(text) {
  if (!text) return "";
  let out = "";
  let last = 0;
  for (const m of text.matchAll(VAR_RE)) {
    out += esc(text.slice(last, m.index)) + `<span class="var">${esc(m[0])}</span>`;
    last = m.index + m[0].length;
  }
  return out + esc(text.slice(last));
}

// Как hl(), но пробелы по краям и двойные пробелы видны (␣).
function showWs(text) {
  if (!text) return '<span class="faint">пусто</span>';
  const mark = (ws) => (ws ? `<span class="ws">${esc(ws.replaceAll("\n", "↵\n").replaceAll("\t", "→").replace(/[ \u00a0]/g, "␣"))}</span>` : "");
  const core = strip(text);
  if (!core) return mark(text);
  const start = text.indexOf(core);
  let out = "";
  let last = 0;
  for (const m of core.matchAll(/[ \u00a0]{2,}/g)) {
    out += hl(core.slice(last, m.index)) + mark(m[0]);
    last = m.index + m[0].length;
  }
  return mark(text.slice(0, start)) + out + hl(core.slice(last)) + mark(text.slice(start + core.length));
}

// Склонение: 1 строка, 3 строки, 5 строк.
function plural(n, one, few, many) {
  const a = Math.abs(n);
  if (a % 10 === 1 && a % 100 !== 11) return `${n} ${one}`;
  if ([2, 3, 4].includes(a % 10) && ![12, 13, 14].includes(a % 100)) return `${n} ${few}`;
  return `${n} ${many}`;
}
const rowsWord = (n) => plural(n, "строка", "строки", "строк");

// Карточка файла: имя, короткая строка о нём, кнопка «убрать».
function fileCard(name, meta, removeAction, removeTip) {
  return `<div class="file">${icon("file")}<div class="grow"><div class="file-name" title="${esc(name)}">${esc(name)}</div>
    <div class="file-meta">${meta}</div></div>
    <button type="button" class="icon-btn" data-action="${removeAction}" aria-label="${esc(removeTip)}"${tip(removeTip, true)}>${icon("x")}</button></div>`;
}

function dropZone(kind, title, hint) {
  return `<div class="drop" tabindex="0" role="button" data-action="pick" data-kind="${kind}">${icon("upload")}
    <div class="drop-title">${title}</div>${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
}

const status = (kind, text) => `<div class="status ${kind}">${icon(kind === "ok" ? "done" : "alert")}<span>${text}</span></div>`;

const noteList = (kind, items) => `<div class="note ${kind}"><ul>${items.map((m) => `<li>${esc(m)}</li>`).join("")}</ul></div>`;

// --------------------------------------------------------------------------- состояние

const hasChrome = Boolean(globalThis.chrome?.storage?.local);
const isPopup = hasChrome && chrome.extension?.getViews
  ? chrome.extension.getViews({ type: "popup" }).includes(window)
  : new URLSearchParams(location.search).has("popup");
const instanceId = Math.random().toString(36).slice(2);

const DEFAULT_STATE = {
  view: "translate",
  theme: "auto",
  edit: null,  // открытая правка строки: {key, text} — переживает закрытие окна
  tr: { source: null, units: null, targets: [...TARGETS], format: "xlsx", lang: "en", imports: {}, q: "" },
  ck: { chk: null, pending: null, pendingLang: "en", level: "auto", rule: "", q: "" },
  df: { original: null, translated: null, tab: "", q: "" },
};

let state = structuredClone(DEFAULT_STATE);
const ui = { limit: PAGE, windowId: null };

async function loadState() {
  let saved = null;
  if (hasChrome) saved = (await chrome.storage.local.get("state")).state;
  else saved = JSON.parse(localStorage.getItem("po-translator-state") || "null");
  if (saved) {
    state = { ...structuredClone(DEFAULT_STATE), ...saved };
    for (const part of ["tr", "ck", "df"]) state[part] = { ...DEFAULT_STATE[part], ...saved[part] };
  }
}

let saveTimer = null;
function saveSoon() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 250);
}
function saveNow() {
  clearTimeout(saveTimer);
  if (hasChrome) chrome.storage.local.set({ state, by: instanceId });
  else localStorage.setItem("po-translator-state", JSON.stringify(state));
}

// Изменили состояние — сохранить сразу и перерисовать.
function commit() {
  saveNow();
  render();
}

// Окно и боковая панель могут быть открыты одновременно — берём изменения другого окна.
if (hasChrome) {
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || !changes.state || changes.by?.newValue === instanceId) return;
    state = changes.state.newValue || structuredClone(DEFAULT_STATE);
    render();
  });
}

// --------------------------------------------------------------------------- мелочи

function toast(message, kind = "ok") {
  const root = document.getElementById("toast-root");
  const el = document.createElement("div");
  el.className = `toast ${kind === "error" ? "error" : ""}`;
  el.innerHTML = icon(kind === "error" ? "alert" : "done") + `<span>${esc(message)}</span>`;
  root.append(el);
  setTimeout(() => el.remove(), kind === "error" ? 6000 : 3000);
}

function showError(exc) {
  if (!(exc instanceof UserError)) console.error(exc);
  toast(exc instanceof UserError ? exc.message : `Не получилось: ${exc.message}`, "error");
}

// Модалка с подтверждением: resolve(true), если нажата главная кнопка.
function confirmModal({ title, body, ok, danger = false }) {
  return new Promise((resolve) => {
    const root = document.getElementById("modal-root");
    root.innerHTML = `<div class="backdrop"><div class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="modal-head">${esc(title)}</div><div class="modal-body">${body}</div>
      <div class="modal-foot"><button type="button" class="btn ghost" data-answer="no">Отмена</button>
      <button type="button" class="btn ${danger ? "danger" : "primary"}" data-answer="yes">${esc(ok)}</button></div></div></div>`;
    const close = (answer) => {
      root.innerHTML = "";
      document.removeEventListener("keydown", onKey, true);
      resolve(answer);
    };
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close(false);
      }
    };
    document.addEventListener("keydown", onKey, true);
    root.querySelector(".backdrop").addEventListener("click", (e) => {
      if (e.target.classList.contains("backdrop")) close(false);
      const btn = e.target.closest("[data-answer]");
      if (btn) close(btn.dataset.answer === "yes");
    });
    root.querySelector('[data-answer="yes"]').focus();
  });
}

async function download(data, filename, mime) {
  const blob = new Blob([data], { type: mime });
  const url = URL.createObjectURL(blob);
  if (hasChrome && chrome.downloads) {
    await chrome.downloads.download({ url, filename, conflictAction: "uniquify" });
  } else {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

function pickFile(kind) {
  const input = document.getElementById("file-input");
  input.accept = kind === "translated" ? ".xlsx,.docx" : ".po";
  input.dataset.kind = kind;
  input.value = "";
  input.click();
}

function matches(q, ...texts) {
  const needle = q.trim().toLowerCase();
  return !needle || texts.some((t) => (t || "").toLowerCase().includes(needle));
}

function poText(name, bytes) {
  if (!name.toLowerCase().endsWith(".po")) throw new UserError(`«${name}»: нужен файл с расширением .po.`);
  try {
    return decodePoBytes(bytes);
  } catch {
    throw new UserError(`«${name}»: файл не в кодировке UTF-8.`);
  }
}

// --------------------------------------------------------------------------- загрузка файлов

async function onFile(kind, file) {
  if (!file) return;
  const bytes = new Uint8Array(await file.arrayBuffer());
  try {
    if (kind === "source") setSource(file.name, poText(file.name, bytes));
    else if (kind === "translated") await loadTranslated(file.name, bytes);
    else if (kind === "check") loadCheck(file.name, poText(file.name, bytes));
    else loadDiffFile(kind, file.name, poText(file.name, bytes));
    ui.limit = PAGE;
    commit();
  } catch (exc) {
    showError(exc);
  }
}

function setSource(name, text) {
  const po = parsePo(text);
  const entries = translatableEntries(po).length;
  if (!entries) throw new UserError("В файле нет ни одной строки для перевода.");
  state.tr = { ...state.tr, source: { name, text, entries }, units: buildUnits(po), imports: {}, q: "" };
  state.edit = null;
}

async function loadTranslated(name, bytes) {
  const rows = await readTranslatedRows(name, bytes);
  state.tr.imports[state.tr.lang] = { fileName: name, rows, edits: {}, addHeader: true, oneLine: true, mode: null, result: null };
  state.edit = null;
}

function loadCheck(name, text) {
  try {
    state.ck = { ...state.ck, chk: createCheck(name, text), pending: null, level: "auto", rule: "", q: "" };
  } catch (exc) {
    if (!(exc instanceof LangUnknownError)) throw exc;
    state.ck = { ...state.ck, chk: null, pending: { name, text }, rule: "", q: "" };
  }
  state.edit = null;
}

function loadDiffFile(kind, name, text) {
  parsePo(text);  // сразу понятная ошибка, если файл битый
  state.df = { ...state.df, [kind === "diff-original" ? "original" : "translated"]: { name, text }, tab: "", q: "" };
}

// --------------------------------------------------------------------------- Перевод

function currentImport() {
  return state.tr.imports[state.tr.lang] || null;
}

// Строки переведённого файла: коды вроде «&gt;» от Яндекса — обратно в символы.
const importRows = (imp) => fixYandexEntities(state.tr.units, imp.rows);

function translateView() {
  const tr = state.tr;
  if (!tr.source) {
    return `<section class="section">${dropZone("source", "Выберите .po или перетащите сюда", "Выгрузка ELMA365 с русскими строками")}</section>`;
  }
  let html = `<section class="section">${fileCard(tr.source.name, `${rowsWord(tr.source.entries)} · ${plural(tr.units.length, "текст", "текста", "текстов")} для перевода`,
    "reset-translate", "Начать заново с другим файлом")}</section>`;

  // Файл для Яндекса
  html += `<section class="section"><div class="section-head"><span class="caps"${tip("Скачайте файл, переведите его на translate.yandex.ru/doc с русского на нужный язык и скачайте результат")}>Файл для Яндекса</span></div>
    <div class="row">`;
  for (const lang of TARGETS) {
    const on = tr.targets.includes(lang);
    html += `<button type="button" class="chip ${on ? "on" : ""}" aria-pressed="${on}" data-action="toggle-target" data-lang="${lang}"${tip(`Перевод на ${languageName(lang)}`)}>${on ? icon("done") : ""}${languageName(lang)}</button>`;
  }
  html += `<span class="grow"></span><div class="segmented" role="radiogroup" aria-label="Формат файла">
      <button type="button" role="radio" aria-checked="${tr.format === "xlsx"}" data-action="format" data-format="xlsx"${tip("Надёжнее: Яндекс не переносит слова между столбцами", true)}>Excel</button>
      <button type="button" role="radio" aria-checked="${tr.format === "docx"}" data-action="format" data-format="docx"${tip("Запасной вариант, если Excel не подходит", true)}>Word</button></div></div>
    <div class="row"><button type="button" class="btn primary grow" data-action="export">${icon("download")}Скачать файл для перевода</button>
    <button type="button" class="btn" data-action="yandex" aria-label="Открыть Яндекс Переводчик"${tip("Открыть translate.yandex.ru/doc в новой вкладке", true)}>${icon("external")}Яндекс</button></div></section>`;
  if (!tr.targets.length) return html;

  // Перевод из Яндекса
  if (!tr.targets.includes(tr.lang)) tr.lang = tr.targets[0];
  const imp = currentImport();
  html += `<section class="section"><div class="section-head"><span class="caps">Перевод из Яндекса</span></div>`;
  if (tr.targets.length > 1) {
    html += `<div class="segmented full" role="radiogroup" aria-label="Язык перевода">`;
    for (const lang of tr.targets) {
      const i = tr.imports[lang];
      const mark = i?.result ? `<span class="cnt ok">${icon("done")}</span>` : i ? '<span class="cnt">·</span>' : "";
      html += `<button type="button" role="radio" aria-checked="${lang === tr.lang}" data-action="import-lang" data-lang="${lang}">${languageName(lang)} ${mark}</button>`;
    }
    html += "</div>";
  }
  if (!imp) return html + dropZone("translated", `Переведённый файл · ${languageName(tr.lang)}`, ".xlsx или .docx из Яндекс Переводчика") + "</section>";

  const fileRows = importRows(imp);
  const report = analyzeImport(tr.units, rowsWithEdits(fileRows, imp.edits));
  const preview = importPreview(tr.units, fileRows, imp.edits);
  const problems = preview.filter((r) => r.level);
  const edited = preview.filter((r) => r.edited).length;

  html += fileCard(imp.fileName, `сопоставлено ${report.matched} из ${report.expected}${edited ? ` · исправлено ${edited}` : ""}`,
    "remove-import", "Убрать переведённый файл");
  if (report.errors.length) html += noteList("err", report.errors);
  else if (report.warnings.length) html += noteList("warn", report.warnings);
  else html += status("ok", "Все строки на месте");

  html += `<div class="row">
    <button type="button" class="chip ${imp.addHeader ? "on" : ""}" aria-pressed="${imp.addHeader}" data-action="imp-option" data-option="addHeader"${tip("Язык и кодировка в начале файла. Без них msgfmt не принимает русский текст")}>${imp.addHeader ? icon("done") : ""}Заголовок</button>
    <button type="button" class="chip ${imp.oneLine ? "on" : ""}" aria-pressed="${imp.oneLine}" data-action="imp-option" data-option="oneLine"${tip("Каждый перевод одной строкой, как читает ELMA365. Выключено — перенос по 80 символов")}>${imp.oneLine ? icon("done") : ""}Одной строкой</button>
    <span class="grow"></span>
    <button type="button" class="btn primary" data-action="build">${icon("download")}Собрать .po</button></div>`;

  if (imp.result) {
    const r = imp.result;
    const parts = [`${r.stats.from_word} переведено`];
    if (r.stats.left_empty) parts.push(`${r.stats.left_empty} без перевода`);
    const formatOk = !r.validation || r.validation.ok;
    html += `<div class="result"><button type="button" class="link" data-action="download-result"${tip("Скачать ещё раз")}>${icon("download")}${esc(r.filename)}</button>
      <span class="faint">${parts.join(" · ")}</span></div>`;
    if (!formatOk) html += noteList("err", r.validation.errors.slice(0, 5));
    if (r.ruleErrors) {
      html += `<div class="status warn">${icon("alert")}<span class="grow">Ошибки в ${plural(r.ruleErrors, "строке", "строках", "строках")}: переменные, теги, скобки</span>
        <button type="button" class="btn sm" data-action="open-check">Проверить ${icon("arrow")}</button></div>`;
    } else {
      html += `<div class="row"><button type="button" class="btn ghost sm" data-action="open-check">${icon("check")}Открыть в проверке</button></div>`;
    }
  }
  html += "</section>";

  // Строки: оригинал ↔ перевод с правкой
  const mode = imp.mode || (problems.length ? "problems" : "all");
  html += `<section class="section"><div class="row">
    <div class="segmented" role="radiogroup" aria-label="Какие строки показать">
      <button type="button" role="radio" aria-checked="${mode === "problems"}" data-action="imp-mode" data-mode="problems">Проблемы <span class="cnt ${problems.length ? "bad" : ""}">${problems.length}</span></button>
      <button type="button" role="radio" aria-checked="${mode === "all"}" data-action="imp-mode" data-mode="all">Все <span class="cnt">${preview.length}</span></button></div>
    ${searchBox("tr-q", tr.q)}</div>
    <div id="rows">${translateRows(preview, mode)}</div></section>`;
  return html;
}

const searchBox = (name, value) =>
  `<label class="search">${icon("search")}<input class="input" type="search" data-input="${name}" value="${esc(value)}" placeholder="Поиск" aria-label="Поиск по оригиналу и переводу"></label>`;

function moreButton(left) {
  return left > 0 ? `<div class="more"><button type="button" class="btn sm ghost" data-action="more">Показать ещё · ${left}</button></div>` : "";
}

const emptyList = (text = "Ничего не найдено") => `<div class="empty-state">${icon("inbox")}${text}</div>`;

function translateRows(preview, mode) {
  const list = preview.filter((r) => (mode === "all" || r.level) && matches(state.tr.q, r.text, r.tr));
  if (!list.length) return emptyList(mode === "problems" && !state.tr.q ? "Проблемных строк нет" : undefined);
  let html = '<div class="list">';
  for (const r of list.slice(0, ui.limit)) {
    const key = `t:${r.n}`;
    html += `<div class="item ${r.level}"><div class="item-top"><span class="item-n">${esc(r.n)}</span><span class="item-src">${hl(r.text) || '<span class="faint">—</span>'}</span></div>`;
    if (r.unknown) html += `<div class="tr">${hl(r.tr)}</div>`;
    else if (state.edit?.key === key) html += editorHtml(r.edited);
    else {
      html += `<div class="tr ${r.tr ? "" : "empty"}" tabindex="0" role="button" title="Нажмите, чтобы исправить" data-action="edit" data-key="${key}" data-text="${esc(r.tr)}">${r.tr ? hl(r.tr) : "нет перевода"}${r.edited ? '<span class="badge">исправлено</span>' : ""}</div>`;
    }
    if (r.why) html += `<div class="why ${r.level === "warn" ? "w" : ""}">${esc(r.why)}</div>`;
    html += "</div>";
  }
  return html + "</div>" + moreButton(list.length - ui.limit);
}

function editorHtml(canRevert) {
  return `<div class="editor"><textarea class="input" data-input="edit" aria-label="Перевод" rows="3">${esc(state.edit.text)}</textarea>
    <div class="row"><button type="button" class="btn primary sm" data-action="save-edit"${tip("Ctrl+Enter")}>Сохранить</button>
    <button type="button" class="btn ghost sm" data-action="cancel-edit"${tip("Esc")}>Отмена</button>
    ${canRevert ? '<button type="button" class="btn ghost sm" data-action="revert-edit">Как в файле</button>' : ""}</div></div>`;
}

async function buildResult() {
  const tr = state.tr;
  const imp = currentImport();
  const lang = tr.lang;
  const rows = rowsWithEdits(importRows(imp), imp.edits);
  if (!analyzeImport(tr.units, rows).ok) {
    const ok = await confirmModal({
      title: "Собрать с ошибками?",
      body: '<p class="hint">Строки с проблемами останутся без перевода. Их можно сначала исправить в списке ниже.</p>',
      ok: "Собрать",
    });
    if (!ok) return;
  }
  const { po, stats } = applyTranslations(parsePo(tr.source.text), tr.units, rows, lang, {
    addHeader: imp.addHeader, project: stem(tr.source.name),
  });
  const text = poToString(po, !imp.oneLine);
  imp.result = {
    text, stats,
    validation: imp.addHeader ? validatePoText(text) : null,
    ruleErrors: countRuleErrors(text, lang),
    filename: `${safeFilename(stem(tr.source.name))}_${lang}.po`,
  };
  commit();
  await download(text, imp.result.filename, PO_MIME);
}

// --------------------------------------------------------------------------- Проверка

function checkView() {
  const ck = state.ck;
  if (ck.pending) {
    return `<section class="section">${fileCard(ck.pending.name, "Язык не определился — выберите его", "close-check", "Убрать файл")}
      <div class="row"><select class="input grow" data-input="pending-lang" aria-label="Язык перевода">
      ${Object.keys(LANGUAGES).map((code) => `<option value="${code}" ${code === ck.pendingLang ? "selected" : ""}>${esc(languageName(code))} · ${code}</option>`).join("")}
      </select><button type="button" class="btn primary" data-action="pending-go">Проверить</button></div></section>`;
  }
  if (!ck.chk) {
    return `<section class="section">${dropZone("check", "Выберите переведённый .po или перетащите сюда", "Файл не меняется: исправления идут в копию")}</section>`;
  }

  const chk = ck.chk;
  const rows = checkRows(chk);
  const sum = summary(rows);
  const errors = rows.filter((r) => r.level === "error").length;
  const warnings = rows.filter((r) => r.level === "warning").length;
  const changed = changedCount(chk);
  const last = lastBatch(chk);
  const validation = validatePoText(chk.work);
  const header = checkHasHeader(chk);
  if (ck.rule && !sum.some((s) => s.id === ck.rule)) ck.rule = "";

  let html = `<section class="section">${fileCard(chk.filename,
    `${esc(languageName(chk.lang))} · ${rowsWord(rows.length)}${changed ? ` · исправлено ${changed}` : ""}`, "close-check", "Закрыть проверку")}`;

  if (sum.length) {
    html += '<div class="rules">';
    for (const s of sum) {
      html += `<div class="rule"><button type="button" class="rule-pick ${ck.rule === s.id ? "on" : ""}" data-action="pick-rule" data-rule="${s.id}">
        <span class="dot ${s.level}"></span><span class="rule-title">${esc(s.title)}</span><span class="rule-count">${s.count}</span></button>
        ${s.fixable ? `<button type="button" class="btn sm" data-action="fix-rule" data-rule="${s.id}"${tip("Посмотреть «было → стало» и исправить автоматически", true)}>Исправить ${s.fixable}</button>` : ""}</div>`;
    }
    html += "</div>";
  } else {
    html += status("ok", "Ошибок и замечаний нет");
  }

  // Формат файла — только если есть что сказать.
  if (!validation.ok) {
    html += noteList("err", [...validation.errors.slice(0, 5), ...(validation.errors.length > 5 ? [`… и ещё ${validation.errors.length - 5}`] : [])]);
  }
  if (chk.repairs.length) {
    html += `<details class="fold"><summary>${icon("alert")}Починено при загрузке: ${chk.repairs.length}</summary>
      <p class="hint">Файл не открывался из-за кавычек. Эти строки исправлены автоматически, загруженный файл не изменён.</p>
      ${chk.repairs.map((r) => `<div class="diff"><span class="faint">строка ${r.line} · ${esc(r.why)}</span><code class="was">${esc(r.old)}</code><code class="now">${esc(r.new)}</code></div>`).join("")}</details>`;
  }

  html += '<div class="row">';
  if (last) html += `<button type="button" class="btn ghost" data-action="undo"${tip(`Отменить: ${last.label}${last.n > 1 ? ` (${last.n})` : ""}`)}>${icon("undo")}Отменить</button>`;
  if (!header) html += `<button type="button" class="btn ghost" data-action="add-header"${tip("В файле нет заголовка (так выгружает ELMA365). Для ELMA365 он не обязателен, но без него msgfmt не принимает русский текст")}>${icon("plus")}Заголовок</button>`;
  html += `<span class="grow"></span><button type="button" class="btn primary" data-action="download-check">${icon("download")}Скачать .po</button></div></section>`;

  // Строки
  const level = ck.level === "auto" ? (errors ? "error" : warnings ? "any" : "all") : ck.level;
  const ruleTitle = ck.rule ? sum.find((s) => s.id === ck.rule).title : "";
  html += `<section class="section"><div class="segmented full" role="radiogroup" aria-label="Какие строки показать">
      <button type="button" role="radio" aria-checked="${level === "error"}" data-action="level" data-level="error">Ошибки <span class="cnt ${errors ? "bad" : ""}">${errors}</span></button>
      <button type="button" role="radio" aria-checked="${level === "any"}" data-action="level" data-level="any"${tip("Ошибки и замечания")}>Проблемы <span class="cnt">${errors + warnings}</span></button>
      <button type="button" role="radio" aria-checked="${level === "all"}" data-action="level" data-level="all">Все <span class="cnt">${rows.length}</span></button></div>
    <div class="row">${ruleTitle ? `<span class="chip on">${esc(ruleTitle)}<button type="button" class="chip-x" data-action="pick-rule" data-rule="${ck.rule}" aria-label="Сбросить фильтр">${icon("x")}</button></span>` : ""}
    ${searchBox("ck-q", ck.q)}</div>
    <div id="rows">${checkRowsHtml(rows, level)}</div></section>`;
  return html;
}

function checkRowsHtml(rows, level) {
  const ck = state.ck;
  const list = rows.filter((r) =>
    (level === "all" || (level === "error" ? r.level === "error" : r.level)) &&
    (!ck.rule || r.rules.includes(ck.rule)) && matches(ck.q, r.source, r.tr, r.ctx));
  if (!list.length) return emptyList();
  let html = '<div class="list">';
  for (const r of list.slice(0, ui.limit)) {
    const key = `c:${r.idx}:${r.form}`;
    const cls = r.level === "error" ? "bad" : r.level === "warning" ? "warn" : "";
    html += `<div class="item ${cls}"><div class="item-top"><span class="item-n">${r.n}</span><span class="item-src">` +
      (r.ctx ? `<span class="item-ctx">${esc(r.ctx)}</span>` : "") + (r.form >= 0 ? `<span class="item-ctx">форма ${r.form}</span>` : "") +
      `${showWs(r.source)}</span>${r.fixable ? `<button type="button" class="btn sm ghost" data-action="fix-row" data-idx="${r.idx}" data-form="${r.form}"${tip("Исправить автоматически", true)}>${icon("done")}Исправить</button>` : ""}</div>`;
    if (state.edit?.key === key) html += editorHtml(false);
    else {
      html += `<div class="tr ${r.tr ? "" : "empty"}" tabindex="0" role="button" title="Нажмите, чтобы исправить" data-action="edit" data-key="${key}" data-text="${esc(r.tr)}">${r.tr ? showWs(r.tr) : "нет перевода"}</div>`;
    }
    for (const i of r.issues) html += `<div class="why ${i.level === "warning" ? "w" : ""}">${esc(i.message)}</div>`;
    html += "</div>";
  }
  return html + "</div>" + moreButton(list.length - ui.limit);
}

async function confirmRuleFix(ruleId) {
  const chk = state.ck.chk;
  const items = previewRuleFix(chk, ruleId);
  if (!items.length) return;
  const shown = items.slice(0, 30).map(({ row, value }) =>
    `<div class="diff"><span class="faint">строка ${row.n}</span><code class="was">${showWs(row.tr)}</code><code class="now">${showWs(value)}</code></div>`).join("");
  const more = items.length > 30 ? `<p class="hint">… и ещё ${items.length - 30}</p>` : "";
  const ok = await confirmModal({
    title: `Исправить: ${summary(checkRows(chk)).find((s) => s.id === ruleId)?.title || ruleId}`,
    body: `<p class="hint">Было → стало. Действие можно отменить.</p>${shown}${more}`,
    ok: `Исправить ${plural(items.length, "строку", "строки", "строк")}`,
  });
  if (!ok) return;
  const n = fixRule(chk, ruleId);
  commit();
  toast(`Исправлено: ${rowsWord(n)}`);
}

// --------------------------------------------------------------------------- Разница

const DIFF_TABS = [
  ["missing", "Новые", "Есть в оригинале, но нет в переведённом файле"],
  ["untranslated", "Пустые", "Есть в переведённом файле, но без перевода"],
  ["fuzzy", "Черновики", "Помечены fuzzy — ELMA365 их не покажет"],
  ["extra", "Лишние", "Есть в переведённом файле, но нет в оригинале"],
];

function diffResult() {
  const df = state.df;
  return compareFiles(parsePo(df.original.text), parsePo(df.translated.text));
}

function diffView() {
  const df = state.df;
  let html = '<section class="section"><div class="pair">';
  html += df.original
    ? fileCard(df.original.name, "оригинал", "diff-remove-original", "Убрать оригинал")
    : dropZone("diff-original", "Оригинал .po", "новая выгрузка ELMA365");
  html += df.translated
    ? fileCard(df.translated.name, "переведённый", "diff-remove-translated", "Убрать переведённый файл")
    : dropZone("diff-translated", "Переведённый .po", "прежний перевод");
  html += "</div>";
  if (!df.original || !df.translated) {
    return html + '<p class="hint">Расширение покажет строки оригинала, которых нет в переведённом файле или которые в нём не переведены.</p></section>';
  }

  const r = diffResult();
  const need = r.missing.length + r.untranslated.length;
  html += need
    ? status("warn", `Нужно перевести: ${rowsWord(need)} · переведено ${r.translated} из ${r.total}`)
    : status("ok", `Всё переведено: ${r.translated} из ${r.total}`);
  if (need) {
    html += `<div class="row"><button type="button" class="btn primary grow" data-action="diff-translate"${tip("Перенести новые и пустые строки в «Перевод» и сделать для них файл для Яндекса")}>${icon("translate")}Перевести новые</button>
      <button type="button" class="btn" data-action="diff-download"${tip(".po только с новыми и пустыми строками", true)}>${icon("download")}.po</button></div>`;
  }
  html += "</section>";

  const tab = df.tab || DIFF_TABS.find(([id]) => r[id].length)?.[0] || "missing";
  html += '<section class="section"><div class="segmented full" role="radiogroup" aria-label="Какие строки показать">';
  for (const [id, title, hint] of DIFF_TABS) {
    const cls = r[id].length && id !== "fuzzy" && id !== "extra" ? "bad" : "";
    html += `<button type="button" role="radio" aria-checked="${tab === id}" data-action="diff-tab" data-tab="${id}"${tip(hint, id === "extra" || id === "fuzzy")}>${title} <span class="cnt ${cls}">${r[id].length}</span></button>`;
  }
  html += `</div>${searchBox("df-q", df.q)}<div id="rows">${diffRows(r[tab])}</div></section>`;
  return html;
}

function diffRows(items) {
  const list = items.filter((i) => matches(state.df.q, i.msgid, i.msgctxt));
  if (!list.length) return emptyList(items.length ? undefined : "Таких строк нет");
  let html = '<div class="list">';
  list.slice(0, ui.limit).forEach((i, k) => {
    html += `<div class="item"><div class="item-top"><span class="item-n">${k + 1}</span><span class="item-src plain">` +
      (i.msgctxt ? `<span class="item-ctx">${esc(i.msgctxt)}</span>` : "") + `${hl(i.msgid)}</span></div></div>`;
  });
  return html + "</div>" + moreButton(list.length - ui.limit);
}

// --------------------------------------------------------------------------- отрисовка

function applyTheme() {
  const dark = state.theme === "dark" || (state.theme === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
  const btn = document.getElementById("theme-btn");
  const title = { auto: "Тема: как в системе", light: "Тема: светлая", dark: "Тема: тёмная" }[state.theme];
  btn.innerHTML = icon(state.theme === "auto" ? "auto" : state.theme === "dark" ? "moon" : "sun");
  btn.title = title;
  btn.setAttribute("aria-label", title);
}

function viewHtml() {
  if (state.view === "check") return checkView();
  if (state.view === "diff") return diffView();
  return translateView();
}

function render() {
  applyTheme();
  if (!VIEWS[state.view]) state.view = "translate";
  for (const btn of document.querySelectorAll(".rail-btn[data-view]")) {
    btn.innerHTML = icon(VIEWS[btn.dataset.view].icon);
    btn.classList.toggle("on", btn.dataset.view === state.view);
    btn.setAttribute("aria-current", btn.dataset.view === state.view ? "page" : "false");
  }
  document.getElementById("head-title").textContent = VIEWS[state.view].title;
  document.getElementById("head-actions").innerHTML = isPopup && (!hasChrome || chrome.sidePanel)
    ? `<button type="button" class="icon-btn" data-action="side-panel" aria-label="Открыть в боковой панели"${tip("Открыть в боковой панели — не закроется при переключении вкладок", true)}>${icon("panel")}</button>`
    : "";

  const content = document.getElementById("content");
  try {
    content.innerHTML = viewHtml();
  } catch (exc) {
    console.error(exc);
    content.innerHTML = `<div class="note err">Не удалось показать раздел: ${esc(exc.message)}</div>
      <div><button type="button" class="btn" data-action="reset-view">Начать заново</button></div>`;
  }
  const editor = content.querySelector('[data-input="edit"]');
  if (editor && document.activeElement !== editor) {
    editor.focus();
    editor.setSelectionRange(editor.value.length, editor.value.length);
  }
}

// Перерисовать только список строк — чтобы поле поиска не теряло фокус.
function renderRows() {
  const box = document.getElementById("rows");
  if (!box) return;
  const tmp = document.createElement("div");
  tmp.innerHTML = viewHtml();
  box.innerHTML = tmp.querySelector("#rows").innerHTML;
}

// --------------------------------------------------------------------------- действия

function saveEdit() {
  const { key, text } = state.edit;
  const [kind, a, b] = key.split(":");
  if (kind === "t") {
    const imp = currentImport();
    editImportRow(state.tr.units, imp.edits, Number(a), text);
    imp.result = null;  // собранный .po правкам уже не соответствует
  } else {
    editRow(state.ck.chk, Number(a), Number(b), text);
  }
  state.edit = null;
  commit();
}

function openView(view) {
  state.view = view;
  state.edit = null;
  ui.limit = PAGE;
  commit();
  document.getElementById("scroll").scrollTop = 0;
}

const actions = {
  view(el) {
    openView(el.dataset.view);
  },
  theme() {
    state.theme = { auto: "light", light: "dark", dark: "auto" }[state.theme];
    commit();
  },
  async "side-panel"() {
    if (!hasChrome) return;
    saveNow();
    await chrome.sidePanel.open({ windowId: ui.windowId });
    window.close();
  },
  pick(el) {
    pickFile(el.dataset.kind);
  },
  "reset-view"() {
    const part = { translate: "tr", check: "ck", diff: "df" }[state.view];
    state[part] = structuredClone(DEFAULT_STATE[part]);
    state.edit = null;
    commit();
  },
  async "reset-translate"() {
    if (Object.keys(state.tr.imports).length) {
      const ok = await confirmModal({
        title: "Начать заново?",
        body: '<p class="hint">Исходный файл, загруженные переводы и правки строк будут убраны. Скачанные файлы останутся.</p>',
        ok: "Начать заново", danger: true,
      });
      if (!ok) return;
    }
    state.tr = { ...structuredClone(DEFAULT_STATE.tr), targets: state.tr.targets, format: state.tr.format };
    state.edit = null;
    commit();
  },
  "toggle-target"(el) {
    const lang = el.dataset.lang;
    const t = state.tr.targets;
    state.tr.targets = t.includes(lang) ? t.filter((x) => x !== lang) : TARGETS.filter((x) => x === lang || t.includes(x));
    commit();
  },
  format(el) {
    state.tr.format = el.dataset.format;
    commit();
  },
  async export() {
    const tr = state.tr;
    const bytes = tr.format === "xlsx" ? await exportXlsx(tr.units) : await exportDocx(tr.units);
    const name = `${safeFilename(stem(tr.source.name))}_для_перевода.${tr.format}`;
    await download(bytes, name, tr.format === "xlsx" ? XLSX_MIME : DOCX_MIME);
    toast(`Скачан ${name}`);
  },
  yandex() {
    saveNow();
    if (hasChrome && chrome.tabs) chrome.tabs.create({ url: YANDEX_URL });
    else window.open(YANDEX_URL, "_blank", "noopener");
  },
  "import-lang"(el) {
    state.tr.lang = el.dataset.lang;
    state.edit = null;
    ui.limit = PAGE;
    commit();
  },
  async "remove-import"() {
    const imp = currentImport();
    if (Object.keys(imp.edits).length) {
      const ok = await confirmModal({
        title: "Убрать переведённый файл?",
        body: `<p class="hint">Правки строк (${Object.keys(imp.edits).length}) пропадут.</p>`, ok: "Убрать", danger: true,
      });
      if (!ok) return;
    }
    delete state.tr.imports[state.tr.lang];
    state.edit = null;
    commit();
  },
  "imp-option"(el) {
    const imp = currentImport();
    imp[el.dataset.option] = !imp[el.dataset.option];
    imp.result = null;
    commit();
  },
  build: buildResult,
  async "download-result"() {
    const r = currentImport().result;
    await download(r.text, r.filename, PO_MIME);
  },
  "open-check"() {
    const r = currentImport().result;
    state.ck = { ...state.ck, chk: createCheck(r.filename, r.text, state.tr.lang, true), pending: null, level: "auto", rule: "", q: "" };
    openView("check");
  },
  "imp-mode"(el) {
    currentImport().mode = el.dataset.mode;
    ui.limit = PAGE;
    commit();
  },
  more() {
    ui.limit += PAGE * 2;
    render();
  },
  edit(el) {
    state.edit = { key: el.dataset.key, text: el.dataset.text };
    commit();
  },
  "save-edit": saveEdit,
  "cancel-edit"() {
    state.edit = null;
    commit();
  },
  "revert-edit"() {
    const imp = currentImport();
    editImportRow(state.tr.units, imp.edits, Number(state.edit.key.split(":")[1]), null);
    imp.result = null;
    state.edit = null;
    commit();
  },
  async "close-check"() {
    const chk = state.ck.chk;
    if (chk && chk.changes.length) {
      const ok = await confirmModal({
        title: "Закрыть проверку?",
        body: '<p class="hint">Исправления пропадут, если вы не скачали файл.</p>', ok: "Закрыть", danger: true,
      });
      if (!ok) return;
    }
    state.ck = { ...structuredClone(DEFAULT_STATE.ck), pendingLang: state.ck.pendingLang };
    state.edit = null;
    commit();
  },
  "pending-go"() {
    const p = state.ck.pending;
    state.ck = { ...state.ck, chk: createCheck(p.name, p.text, state.ck.pendingLang), pending: null, level: "auto", rule: "", q: "" };
    commit();
  },
  "pick-rule"(el) {
    state.ck.rule = state.ck.rule === el.dataset.rule ? "" : el.dataset.rule;
    if (state.ck.rule) state.ck.level = "all";
    ui.limit = PAGE;
    commit();
  },
  "fix-rule"(el) {
    return confirmRuleFix(el.dataset.rule);
  },
  "fix-row"(el) {
    const n = fixRow(state.ck.chk, Number(el.dataset.idx), Number(el.dataset.form));
    commit();
    if (n) toast("Строка исправлена");
  },
  undo() {
    const label = undo(state.ck.chk);
    commit();
    if (label) toast(`Отменено: ${label}`);
  },
  "add-header"() {
    addHeader(state.ck.chk);
    commit();
    toast("Заголовок добавлен");
  },
  async "download-check"() {
    const chk = state.ck.chk;
    await download(chk.work, safeFilename(chk.filename, "translation.po"), PO_MIME);
  },
  level(el) {
    state.ck.level = el.dataset.level;
    ui.limit = PAGE;
    commit();
  },
  "diff-remove-original"() {
    state.df = { ...state.df, original: null, tab: "" };
    commit();
  },
  "diff-remove-translated"() {
    state.df = { ...state.df, translated: null, tab: "" };
    commit();
  },
  "diff-tab"(el) {
    state.df.tab = el.dataset.tab;
    ui.limit = PAGE;
    commit();
  },
  async "diff-download"() {
    const df = state.df;
    const po = newStringsPo(parsePo(df.original.text), diffResult());
    await download(poToString(po), `${safeFilename(stem(df.original.name))}_новые.po`, PO_MIME);
  },
  async "diff-translate"() {
    const df = state.df;
    if (state.tr.source && Object.keys(state.tr.imports).length) {
      const ok = await confirmModal({
        title: "Заменить файл в «Переводе»?",
        body: `<p class="hint">Там уже загружен ${esc(state.tr.source.name)} с переводами. Они будут убраны.</p>`,
        ok: "Заменить", danger: true,
      });
      if (!ok) return;
    }
    const po = newStringsPo(parsePo(df.original.text), diffResult());
    setSource(`${safeFilename(stem(df.original.name))}_новые.po`, poToString(po));
    openView("translate");
  },
};

async function runAction(el) {
  try {
    await actions[el.dataset.action](el);
  } catch (exc) {
    showError(exc);
  }
}

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-action], .rail-btn[data-view], #theme-btn");
  if (!el || el.disabled || el.closest("#modal-root")) return;
  if (el.id === "theme-btn") return runAction({ dataset: { action: "theme" } });
  if (el.matches(".rail-btn[data-view]")) return runAction({ dataset: { action: "view", view: el.dataset.view } });
  runAction(el);
});

document.addEventListener("keydown", (e) => {
  const el = e.target;
  if (el.matches?.('[data-input="edit"]')) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      runAction({ dataset: { action: "save-edit" } });
    } else if (e.key === "Escape") {
      e.preventDefault();
      runAction({ dataset: { action: "cancel-edit" } });
    }
    return;
  }
  if ((e.key === "Enter" || e.key === " ") && el.matches?.('[role="button"][data-action]')) {
    e.preventDefault();
    runAction(el);
  }
});

document.addEventListener("input", (e) => {
  const name = e.target.dataset?.input;
  if (name === "edit") {
    state.edit.text = e.target.value;
    saveSoon();
  } else if (name === "tr-q" || name === "ck-q" || name === "df-q") {
    state[name.slice(0, 2)].q = e.target.value;
    ui.limit = PAGE;
    saveSoon();
    renderRows();
  }
});

document.addEventListener("change", (e) => {
  if (e.target.dataset?.input === "pending-lang") {
    state.ck.pendingLang = e.target.value;
    saveSoon();
  }
});

document.getElementById("file-input").addEventListener("change", (e) => {
  onFile(e.target.dataset.kind, e.target.files[0]);
});

// Перетаскивание файла на зону загрузки.
document.addEventListener("dragover", (e) => {
  const drop = e.target.closest?.(".drop");
  e.preventDefault();
  document.querySelectorAll(".drop.over").forEach((d) => d !== drop && d.classList.remove("over"));
  if (drop) drop.classList.add("over");
});
document.addEventListener("dragleave", (e) => {
  e.target.closest?.(".drop")?.classList.remove("over");
});
document.addEventListener("drop", (e) => {
  e.preventDefault();
  const drop = e.target.closest?.(".drop");
  if (!drop) return;
  drop.classList.remove("over");
  onFile(drop.dataset.kind, e.dataTransfer.files[0]);
});

matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyTheme());
window.addEventListener("pagehide", saveNow);

// --------------------------------------------------------------------------- запуск

if (isPopup) document.documentElement.classList.add("popup");
await loadState();
if (hasChrome && chrome.windows) ui.windowId = (await chrome.windows.getCurrent()).id;
render();
