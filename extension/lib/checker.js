// Проверка переведённого .po — перенос app/checker.py, app/po_repair.py и app/po_validate.py.
//
// Загруженный файл не меняется: работаем с текстом рабочей копии (work), каждое
// изменение пишется в журнал пачками (batch), поэтому любое действие можно отменить.

import { strip, splitlines, unique, stem } from "./py.js";
import {
  parsePo, poToString, translatableEntries, entryKey, nplurals, setLanguageHeader,
  normalizeLang, UserError, PoReadError, hasHeader,
} from "./po.js";
import { check, fixAll, ERROR, RULES_BY_ID } from "./rules.js";

// --------------------------------------------------------------------------- починка кавычек

const KEYWORD = String.raw`(?:msgctxt|msgid_plural|msgid|msgstr\[\d+\]|msgstr)`;
const REPAIR_LINE_RE = new RegExp(String.raw`^((?:#~\s*|#\|\s*)?(?:${KEYWORD}\s+)?)([^\n]*?)\s*$`);
const VALID_STRING_RE = /^"(?:[^"\\]|\\[\\"ntrabfv]|\\[0-7]{1,3}|\\x[0-9A-Fa-f]+)*"$/;
const VALID_ESC = new Set('\\"ntrabfv01234567x');

function escapeInner(inner) {
  let out = "";
  for (let i = 0; i < inner.length; i++) {
    const ch = inner[i];
    if (ch === "\\") {
      const next = inner[i + 1];
      if (next && VALID_ESC.has(next)) {
        out += ch + next;
        i++;
      } else {
        out += "\\\\";
      }
    } else {
      out += ch === '"' ? '\\"' : ch;
    }
  }
  return out;
}

// Чинит неэкранированные кавычки, потерянные кавычки и одиночные «\».
// Возвращает [текст, [{line, old, new, why}]].
export function repairPoText(text) {
  const lines = text.split("\n");
  const repairs = [];
  let inString = false;
  lines.forEach((line, i) => {
    const stripped = strip(line);
    if (!stripped) {
      inString = false;
      return;
    }
    if (stripped.startsWith("#") && !stripped.startsWith("#~") && !stripped.startsWith("#|")) {
      inString = false;
      return;
    }
    const m = REPAIR_LINE_RE.exec(line);
    const prefix = m[1];
    const rest = m[2];
    const hasKeyword = new RegExp(KEYWORD).test(prefix);
    if (!hasKeyword && !inString) return;
    if (!hasKeyword && !rest.startsWith('"') && !rest.endsWith('"')) return;
    inString = true;
    if (VALID_STRING_RE.test(rest)) return;
    const why = [];
    let body = rest;
    if (!body.startsWith('"')) {
      body = '"' + body;
      why.push("добавлена открывающая кавычка");
    }
    if (body.length < 2 || !body.endsWith('"') || (body.endsWith('\\"') && !body.endsWith('\\\\"'))) {
      body += '"';
      why.push("добавлена закрывающая кавычка");
    }
    const inner = body.slice(1, -1);
    const fixedInner = escapeInner(inner);
    if (fixedInner !== inner) why.push("экранированы кавычки или обратный слеш внутри строки");
    const newLine = prefix + '"' + fixedInner + '"';
    if (newLine !== line && VALID_STRING_RE.test('"' + fixedInner + '"')) {
      lines[i] = newLine;
      repairs.push({ line: i + 1, old: line, new: newLine, why: why.join(", ") || "исправлены кавычки" });
    }
  });
  return [lines.join("\n"), repairs];
}

// --------------------------------------------------------------------------- проверка формата

const SYNTAX_KEYWORD_RE = /^(?:#~ )?(msgctxt|msgid|msgid_plural|msgstr|msgstr\[\d+\])\s+(".*")\s*$/;
const SYNTAX_CONT_RE = /^(?:#~ )?(".*")\s*$/;

// Встроенная проверка формата (аналог msgfmt --check): {tool, errors, warnings, ok}.
export function validatePoText(text) {
  const res = { tool: "встроенная проверка", errors: [], warnings: [] };
  splitlines(text).forEach((line, i) => {
    const s = strip(line);
    if (!s || (s.startsWith("#") && !s.startsWith("#~"))) return;
    const m = SYNTAX_KEYWORD_RE.exec(s) || SYNTAX_CONT_RE.exec(s);
    if (!m) {
      res.errors.push(`Строка ${i + 1}: непонятная строка: ${[...s].slice(0, 80).join("")}`);
      return;
    }
    if (!VALID_STRING_RE.test(m[m.length - 1])) {
      res.errors.push(`Строка ${i + 1}: непарные или неэкранированные кавычки / неверная ` +
                      `escape-последовательность: ${[...s].slice(0, 80).join("")}`);
    }
  });
  let po;
  try {
    po = parsePo(text);
  } catch (exc) {
    res.errors.push(`Файл не разбирается как .po: ${exc.message}`);
    res.ok = false;
    return res;
  }
  if (!/^[\x00-\x7f]*$/.test(text)) {
    const ct = po.metadata.get("Content-Type") || "";
    if (!ct.toLowerCase().replaceAll(" ", "").includes("charset=utf-8")) {
      res.errors.push("В файле есть не-ASCII символы, но в заголовке не указана кодировка " +
                      "(Content-Type: text/plain; charset=UTF-8).");
    }
  }
  const short = (s) => [...s].slice(0, 60).join("");
  const seen = new Set();
  for (const entry of po.entries) {
    if (entry.obsolete) continue;
    const key = entryKey(entry);
    if (seen.has(key)) res.errors.push(`Повторяющаяся запись: msgid «${short(entry.msgid)}»`);
    seen.add(key);
    if (entry.msgid === "") continue;
    const values = entry.msgid_plural ? Object.values(entry.msgstr_plural) : [entry.msgstr];
    for (const value of values) {
      if (!value) continue;
      if (entry.msgid.startsWith("\n") !== value.startsWith("\n")) {
        res.errors.push(`«${short(entry.msgid)}»: перевод и оригинал по-разному начинаются с \\n`);
      }
      if (entry.msgid.endsWith("\n") !== value.endsWith("\n")) {
        res.errors.push(`«${short(entry.msgid)}»: перевод и оригинал по-разному заканчиваются на \\n`);
      }
    }
  }
  res.ok = res.errors.length === 0;
  return res;
}

// --------------------------------------------------------------------------- язык

const KK_RE = /[ӘәҒғҚқҢңӨөҰұҮүҺһІі]/g;
const LATIN_RE = /[A-Za-z]/g;
const CYR_RE = /[А-Яа-яЁё]/g;

// Язык перевода: из заголовка Language, иначе по буквам в msgstr.
export function guessLang(po) {
  const lang = strip(po.metadata.get("Language") || "");
  if (lang) {
    try {
      return normalizeLang(lang);
    } catch {
      // непонятный код — определяем по буквам
    }
  }
  const text = translatableEntries(po)
    .map((e) => e.msgstr || Object.values(e.msgstr_plural).join(" ")).join(" ");
  if (!strip(text)) return null;
  if ((text.match(KK_RE) || []).length > 5) return "kk";
  if ((text.match(LATIN_RE) || []).length > (text.match(CYR_RE) || []).length) return "en";
  return null;
}

// --------------------------------------------------------------------------- создание проверки

// Язык не определился по файлу — его нужно выбрать вручную.
export class LangUnknownError extends UserError {}

// Новая проверка из загруженного файла. lang — язык, если по файлу не определить
// (forceLang — взять lang, не определяя: так проверяется только что собранный перевод).
// Возвращает объект состояния: {filename, lang, work, repairs, changes}.
export function createCheck(filename, text, lang = "", forceLang = false) {
  if (!filename.toLowerCase().endsWith(".po")) throw new UserError(`«${filename}»: нужен файл с расширением .po.`);
  let repairs = [];
  let po;
  try {
    po = parsePo(text);
  } catch (exc) {
    if (!(exc instanceof PoReadError)) throw exc;
    const [fixed, found] = repairPoText(text);
    try {
      po = parsePo(fixed);
    } catch (exc2) {
      throw new UserError(`«${filename}»: файл повреждён и починить его автоматически не удалось. ${exc2.message}`);
    }
    repairs = found;
    text = fixed;
  }
  if (!translatableEntries(po).length) throw new UserError(`«${filename}»: в файле нет строк для перевода.`);
  if (!forceLang) lang = guessLang(po) || lang;
  if (!lang) throw new LangUnknownError(`«${filename}»: не удалось определить язык — выберите его вручную.`);
  lang = normalizeLang(lang);
  return { filename, lang, work: text, repairs, changes: [] };
}

// --------------------------------------------------------------------------- строки и сводка

const getForm = (entry, form) => (form < 0 ? entry.msgstr : entry.msgstr_plural[form] ?? "");
const setForm = (entry, form, value) => {
  if (form < 0) entry.msgstr = value;
  else entry.msgstr_plural[form] = value;
};

export function rowLevel(row) {
  if (row.issues.some((i) => i.level === ERROR)) return "error";
  return row.issues.length ? "warning" : "";
}

// Строки проверки: {idx, form, n, ctx, source, tr, fuzzy, issues, level, fixable, rules}.
export function checkRows(chk) {
  const po = parsePo(chk.work);
  const nForms = nplurals(chk.lang);
  const rows = [];
  let n = 0;
  const add = (idx, form, entry, source, tr, fuzzy) => {
    const issues = check(source, tr, { lang: chk.lang, fuzzy });
    const row = { idx, form, n: ++n, ctx: entry.msgctxt, source, tr, fuzzy, issues };
    row.level = rowLevel(row);
    row.fixable = issues.some((i) => i.fix !== null);
    row.rules = unique(issues.map((i) => i.rule));
    rows.push(row);
  };
  translatableEntries(po).forEach((entry, idx) => {
    const fuzzy = entry.flags.includes("fuzzy");
    if (entry.msgid_plural) {
      const forms = new Set([...Array(nForms).keys(), ...Object.keys(entry.msgstr_plural).map(Number)]);
      for (const form of [...forms].sort((a, b) => a - b)) {
        const source = form === 0 ? entry.msgid : entry.msgid_plural;
        add(idx, form, entry, source, entry.msgstr_plural[form] ?? "", fuzzy);
      }
    } else {
      add(idx, -1, entry, entry.msgid, entry.msgstr, fuzzy);
    }
  });
  return rows;
}

// По каждому правилу: сколько строк с проблемой и сколько из них исправляется само.
export function summary(rows) {
  const count = {};
  const fixable = {};
  const levels = {};
  for (const r of rows) {
    const seen = new Set();
    for (const i of r.issues) {
      if (seen.has(i.rule)) continue;
      seen.add(i.rule);
      count[i.rule] = (count[i.rule] || 0) + 1;
      levels[i.rule] = levels[i.rule] === ERROR || i.level === ERROR ? ERROR : i.level;
      if (r.issues.some((x) => x.rule === i.rule && x.fix !== null)) fixable[i.rule] = (fixable[i.rule] || 0) + 1;
    }
  }
  return Object.keys(count)
    .sort((a, b) => (levels[a] !== ERROR) - (levels[b] !== ERROR) || RULES_BY_ID[a].order - RULES_BY_ID[b].order)
    .map((id) => ({ id, title: RULES_BY_ID[id].title, level: levels[id], count: count[id], fixable: fixable[id] || 0 }));
}

// --------------------------------------------------------------------------- изменения

const notFound = () => new UserError("Строка не найдена — обновите проверку.");

// changes — [[idx, form, новый текст]]. Меняет chk.work и журнал, возвращает число изменённых строк.
function applyChanges(chk, changes, label, clearFuzzy = false) {
  const po = parsePo(chk.work);
  const entries = translatableEntries(po);
  const batch = chk.changes.reduce((m, c) => Math.max(m, c.batch), 0) + 1;
  const log = [];
  for (const [idx, form, value] of changes) {
    const entry = entries[idx];
    if (!entry || (form >= 0 && !entry.msgid_plural)) throw notFound();
    const old = getForm(entry, form);
    const wasFuzzy = entry.flags.includes("fuzzy");
    if (old === value && !(clearFuzzy && wasFuzzy)) continue;
    setForm(entry, form, value);
    if (clearFuzzy && wasFuzzy) entry.flags.splice(entry.flags.indexOf("fuzzy"), 1);
    log.push({ batch, label, idx, form, old, new: value, oldFuzzy: wasFuzzy, at: Date.now() });
  }
  if (log.length) {
    chk.work = poToString(po, false);
    chk.changes.push(...log);
  }
  return log.length;
}

// Ручная правка: снимает пометку fuzzy.
export function editRow(chk, idx, form, text) {
  return applyChanges(chk, [[idx, form, text.replaceAll("\r\n", "\n")]], "Правка вручную", true);
}

function findRow(chk, idx, form) {
  const row = checkRows(chk).find((r) => r.idx === idx && r.form === form);
  if (!row) throw notFound();
  return row;
}

export function fixRow(chk, idx, form) {
  const r = findRow(chk, idx, form);
  const value = fixAll(r.source, r.tr, { lang: chk.lang, fuzzy: r.fuzzy });
  return applyChanges(chk, [[idx, form, value]], `Исправить строку ${r.n}`);
}

// Что изменит «Исправить все» для правила: [{row, value}].
export function previewRuleFix(chk, ruleId) {
  if (!RULES_BY_ID[ruleId]) throw new UserError("Неизвестная проверка.");
  const out = [];
  for (const r of checkRows(chk)) {
    if (r.issues.some((i) => i.rule === ruleId && i.fix !== null)) {
      const value = fixAll(r.source, r.tr, { lang: chk.lang, fuzzy: r.fuzzy }, ruleId);
      if (value !== r.tr) out.push({ row: r, value });
    }
  }
  return out;
}

export function fixRule(chk, ruleId) {
  const changes = previewRuleFix(chk, ruleId).map(({ row, value }) => [row.idx, row.form, value]);
  return applyChanges(chk, changes, `Исправить все: ${RULES_BY_ID[ruleId].title}`);
}

// Последнее действие: {batch, label, n} или null.
export function lastBatch(chk) {
  if (!chk.changes.length) return null;
  const batch = Math.max(...chk.changes.map((c) => c.batch));
  const items = chk.changes.filter((c) => c.batch === batch);
  return { batch, label: items[0].label, n: items.length };
}

// Отменить последнее действие. Возвращает его название.
export function undo(chk) {
  const last = lastBatch(chk);
  if (!last) return null;
  const po = parsePo(chk.work);
  const entries = translatableEntries(po);
  const items = chk.changes.filter((c) => c.batch === last.batch).reverse();
  for (const ch of items) {
    const entry = entries[ch.idx];
    setForm(entry, ch.form, ch.old);
    if (ch.oldFuzzy && !entry.flags.includes("fuzzy")) entry.flags.push("fuzzy");
  }
  chk.work = poToString(po, false);
  chk.changes = chk.changes.filter((c) => c.batch !== last.batch);
  return last.label;
}

export function changedCount(chk) {
  return new Set(chk.changes.map((c) => `${c.idx}:${c.form}`)).size;
}

export function checkHasHeader(chk) {
  return parsePo(chk.work).metadata.size > 0;
}

// Заголовок с языком и кодировкой — без него msgfmt не принимает русский текст.
export function addHeader(chk) {
  const po = parsePo(chk.work);
  setLanguageHeader(po, chk.lang, stem(chk.filename));
  chk.work = poToString(po, false);
}

// Сколько переведённых строк с ошибками (уровень «ошибка», без пустых) — count_rule_errors.
export function countRuleErrors(text, lang) {
  let n = 0;
  for (const entry of translatableEntries(parsePo(text))) {
    const ctx = { lang, fuzzy: entry.flags.includes("fuzzy") };
    const pairs = entry.msgid_plural
      ? Object.entries(entry.msgstr_plural).map(([k, v]) => [Number(k) === 0 ? entry.msgid : entry.msgid_plural, v])
      : [[entry.msgid, entry.msgstr]];
    if (pairs.some(([s, t]) => t && check(s, t, ctx).some((i) => i.level === ERROR && i.rule !== "empty"))) n++;
  }
  return n;
}

export { hasHeader };
