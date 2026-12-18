// Перевод через Яндекс: .po → строки для перевода → отчёт об импорте → готовый .po.
// Перенос логики app/word_io.py и app/converter.py (без базы данных).
//
// Сопоставление идёт строго по номеру из столбца «№», а не по порядку строк.

import { strip } from "./py.js";
import {
  clonePo, entryKey, nplurals, setLanguageHeader, translatableEntries, normalizeLang, UserError,
} from "./po.js";

// --------------------------------------------------------------------------- пробелы по краям
// Яндекс и Word теряют пробелы и переносы в начале/конце ячейки, а в выгрузках
// ELMA365 их много («Регистрация документа »). Поэтому отправляем текст без
// краевых пробелов, а при импорте возвращаем края из оригинала каждой записи.

export function splitEdges(text) {
  const core = strip(text);
  if (!core) return [text, "", ""];
  const start = text.indexOf(core);
  return [text.slice(0, start), core, text.slice(start + core.length)];
}

export function withSourceEdges(source, translation) {
  const [lead, core, trail] = splitEdges(source);
  if (!core) return source;
  return lead + strip(translation) + trail;
}

// --------------------------------------------------------------------------- строки выгрузки

// Уникальные тексты для перевода: [{n, text, keys: [{key, field}]}].
export function buildUnits(po) {
  const units = [];
  const byText = new Map();
  for (const entry of translatableEntries(po)) {
    const fields = [["msgid", entry.msgid]];
    if (entry.msgid_plural) fields.push(["msgid_plural", entry.msgid_plural]);
    for (const [field, source] of fields) {
      const core = splitEdges(source)[1];
      if (!core) continue;  // одни пробелы — переводить нечего
      let unit = byText.get(core);
      if (!unit) {
        unit = { n: units.length + 1, text: core, keys: [] };
        units.push(unit);
        byText.set(core, unit);
      }
      unit.keys.push({ key: entryKey(entry), field });
    }
  }
  return units;
}

// --------------------------------------------------------------------------- строки переведённого файла

const NUM_RE = /^\s*№?\s*(\d+)\s*[.)]?\s*$/;

// Номер из столбца «№»: [номер | null, mixed]. mixed — в ячейке кроме числа есть слова
// (Яндекс переносит слова перевода между столбцами таблицы Word).
export function parseNumber(raw) {
  const m = NUM_RE.exec(raw);
  if (m) return [Number(m[1]), false];
  const numbers = raw.match(/\d+/g) || [];
  if (numbers.length === 1) return [Number(numbers[0]), true];
  return [null, false];
}

// Яндекс иногда кодирует символы дважды: «->» возвращается как «-&gt;».
// Если в оригинале строки нет «&», такие коды в переводе — его ошибка: возвращаем символы.
const ENTITY_RE = /&(lt|gt|amp|quot|apos|#39);/g;
const HAS_ENTITY = /&(lt|gt|amp|quot|apos|#39);/;
const ENTITY_CHARS = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'", "#39": "'" };

export function fixYandexEntities(units, rows) {
  const byN = new Map(units.map((u) => [u.n, u]));
  return rows.map((row) => {
    const unit = byN.get(row.number);
    if (!unit || unit.text.includes("&") || !HAS_ENTITY.test(row.text)) return row;
    let text = row.text;
    for (let i = 0; i < 3 && HAS_ENTITY.test(text); i++) {
      text = text.replace(ENTITY_RE, (_, e) => ENTITY_CHARS[e]);
    }
    return { ...row, text };
  });
}

// Номер → перевод. При дублях берётся первый непустой.
export function collectTranslations(rows) {
  const result = new Map();
  for (const row of rows) {
    if (row.number === null) continue;
    if (!strip(result.get(row.number) || "")) result.set(row.number, row.text);
  }
  return result;
}

function short(items, limit = 30) {
  const s = items.slice(0, limit).join(", ");
  return s + (items.length > limit ? ` … и ещё ${items.length - limit}` : "");
}

// Отчёт перед сборкой: все ли номера на месте, нет ли пустых и дублей.
export function analyzeImport(units, rows) {
  const byN = new Map(units.map((u) => [u.n, u]));
  const rep = {
    expected: byN.size, rows_in_doc: rows.length, matched: 0, errors: [], warnings: [],
    missing: [], empty: [], unknown: [], duplicates: [], unchanged: [], mixed: [],
  };
  const seen = new Map();
  for (const row of rows) {
    if (row.mixed) rep.mixed.push(`${row.number} («${row.number_raw.split(/\s+/).filter(Boolean).join(" ")}»)`);
    if (row.number === null) {
      rep.unknown.push(`строка ${row.position}: «${row.number_raw || "(пусто)"}»`);
      continue;
    }
    if (!byN.has(row.number)) {
      rep.unknown.push(`строка ${row.position}: номер ${row.number} отсутствует в выгрузке`);
      continue;
    }
    if (!seen.has(row.number)) seen.set(row.number, []);
    seen.get(row.number).push(row);
  }
  const textsOf = (n) => new Set(seen.get(n).map((r) => strip(r.text)).filter(Boolean));
  for (const [n, dupRows] of seen) {
    if (dupRows.length > 1) {
      rep.duplicates.push(n);
      if (textsOf(n).size > 1) rep.errors.push(`Номер ${n} встречается ${dupRows.length} раза с разными переводами.`);
    }
  }
  const byNum = (a, b) => a - b;
  rep.missing = [...byN.keys()].filter((n) => !seen.has(n)).sort(byNum);
  const translations = collectTranslations([...seen.values()].flat());
  rep.empty = [...translations].filter(([, t]) => !strip(t)).map(([n]) => n).sort(byNum);
  rep.matched = [...translations].filter(([, t]) => strip(t)).length;
  rep.unchanged = [...translations]
    .filter(([n, t]) => strip(t) && strip(t) === strip(byN.get(n).text) && /[А-Яа-яЁё]/.test(t))
    .map(([n]) => n).sort(byNum);

  if (rep.mixed.length) {
    rep.errors.push("Яндекс перемешал слова между столбцами таблицы: в столбце «№» оказался текст " +
      `(номера: ${short(rep.mixed, 15)}). Переводы этих и соседних строк, скорее всего, ` +
      "испорчены. Выгрузите заново в формате Excel — там такого не бывает.");
  }
  if (rep.rows_in_doc !== rep.expected) {
    rep.warnings.push(`Строк в таблице: ${rep.rows_in_doc}, а в выгрузке было: ${rep.expected}.`);
  }
  if (rep.missing.length) rep.errors.push(`Нет строк с номерами (${rep.missing.length}): ${short(rep.missing)}.`);
  if (rep.empty.length) rep.errors.push(`Пустой перевод (${rep.empty.length}): ${short(rep.empty)}.`);
  if (rep.unknown.length) {
    rep.errors.push(`Строки с неизвестным или нечисловым номером (${rep.unknown.length}): ` +
      rep.unknown.slice(0, 10).join("; ") + (rep.unknown.length > 10 ? " …" : ""));
  }
  const dupSame = rep.duplicates.filter((n) => textsOf(n).size <= 1);
  if (dupSame.length) rep.warnings.push(`Повторяющиеся номера с одинаковым текстом: ${short(dupSame)}.`);
  if (rep.unchanged.length) {
    rep.warnings.push(`Текст совпадает с оригиналом — возможно, не переведён (${rep.unchanged.length}): ` +
      `${short(rep.unchanged)}.`);
  }
  rep.ok = rep.errors.length === 0;
  return rep;
}

// --------------------------------------------------------------------------- правки в предпросмотре

// Строки файла с учётом правок: правка заменяет все строки файла с тем же номером.
export function rowsWithEdits(rows, edits) {
  const nums = Object.keys(edits || {}).map(Number).sort((a, b) => a - b);
  if (!nums.length) return rows;
  const out = rows.filter((r) => !nums.includes(r.number));
  for (const n of nums) out.push({ position: out.length + 1, number_raw: String(n), number: n, text: edits[n], mixed: false });
  return out;
}

// Исправить перевод строки №n (text=null — вернуть как в файле). Меняет edits.
export function editImportRow(units, edits, n, text) {
  if (!units.some((u) => u.n === n)) throw new UserError(`Строки №${n} нет в выгрузке.`);
  if (text === null) {
    delete edits[n];
    return;
  }
  text = strip(text.replaceAll("\r\n", "\n"));
  if (!text) throw new UserError("Перевод не может быть пустым.");
  edits[n] = text;
}

// Оригинал ↔ перевод с пометкой проблемных строк (import_preview).
export function importPreview(units, fileRows, edits) {
  const rows = rowsWithEdits(fileRows, edits);
  const byNumber = new Map();
  for (const row of rows) {
    if (row.number === null) continue;
    if (!byNumber.has(row.number)) byNumber.set(row.number, []);
    byNumber.get(row.number).push(row);
  }
  const result = [];
  for (const unit of units) {
    const found = byNumber.get(unit.n) || [];
    const texts = found.map((r) => strip(r.text)).filter(Boolean);
    const text = texts[0] || "";
    let level = "";
    let why = "";
    if (!found.length) [level, why] = ["bad", "Строки с этим номером нет в файле"];
    else if (found.some((r) => r.mixed)) [level, why] = ["bad", "Слова попали в столбец «№» — перевод, скорее всего, испорчен"];
    else if (!text) [level, why] = ["bad", "Пустой перевод"];
    else if (new Set(texts).size > 1) [level, why] = ["bad", "Номер встречается несколько раз с разными переводами"];
    else if (text === strip(unit.text) && [...text].some((ch) => ch.toLowerCase() >= "а" && ch.toLowerCase() <= "я")) {
      [level, why] = ["warn", "Совпадает с оригиналом — возможно, не переведено"];
    }
    result.push({ n: unit.n, text: unit.text, tr: text, level, why, edited: Object.hasOwn(edits || {}, unit.n) });
  }
  const known = new Set(units.map((u) => u.n));
  for (const row of rows) {
    if (row.number === null || !known.has(row.number)) {
      result.push({ n: row.number_raw || "?", text: "", tr: strip(row.text), level: "bad",
                    why: "Неизвестный номер — такой строки не было в выгрузке", edited: false, unknown: true });
    }
  }
  return result;
}

// --------------------------------------------------------------------------- сборка .po

// Новый .po с переводами (исходный объект не меняется): {po, stats}.
export function applyTranslations(sourcePo, units, rows, lang, { addHeader = true, project = "" } = {}) {
  lang = normalizeLang(lang);
  const po = clonePo(sourcePo);
  const stats = { from_word: 0, from_existing: 0, whitespace_only: 0, left_empty: 0 };
  const translations = collectTranslations(rows);
  const byKey = new Map();  // ключ → {msgid: перевод, msgid_plural: перевод}
  for (const unit of units) {
    const text = translations.get(unit.n) || "";
    if (!strip(text)) continue;
    for (const ref of unit.keys) {
      if (!byKey.has(ref.key)) byKey.set(ref.key, {});
      byKey.get(ref.key)[ref.field] = text;
    }
  }
  const nForms = nplurals(lang);
  for (const entry of translatableEntries(po)) {
    const tr = byKey.get(entryKey(entry));
    if (entry.msgid_plural) {
      if (tr && "msgid" in tr) {
        const singular = withSourceEdges(entry.msgid, tr.msgid);
        const plural = withSourceEdges(entry.msgid_plural, tr.msgid_plural ?? tr.msgid);
        entry.msgstr_plural = { 0: singular };
        for (let i = 1; i < nForms; i++) entry.msgstr_plural[i] = plural;
        stats.from_word++;
      } else if (!strip(entry.msgid)) {
        entry.msgstr_plural = {};
        for (let i = 0; i < nForms; i++) entry.msgstr_plural[i] = i === 0 ? entry.msgid : entry.msgid_plural;
        stats.whitespace_only++;
      } else {
        stats.left_empty++;
      }
      continue;
    }
    if (tr && "msgid" in tr) {
      entry.msgstr = withSourceEdges(entry.msgid, tr.msgid);
      stats.from_word++;
    } else if (!strip(entry.msgid)) {
      entry.msgstr = entry.msgid;  // строка из одних пробелов
      stats.whitespace_only++;
    } else {
      stats.left_empty++;
    }
  }
  if (addHeader) setLanguageHeader(po, lang, project);
  return { po, stats };
}
