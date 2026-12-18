// Правила проверки перевода — перенос app/rules.py.
//
// Каждое правило — функция (source, tr, ctx) → [issue], issue = {rule, level, message, fix}.
// fix — исправленный перевод, если ошибку можно исправить надёжно, иначе null.

import { WS, strip, rstrip, sameMultiset, multisetMinus, unique } from "./py.js";

export const ERROR = "error";
export const WARNING = "warning";

const issue = (rule, level, message, fix = null) => ({ rule, level, message, fix });

// --------------------------------------------------------------------------- переменные, теги

const PRINTF_RE = /%(?:\([A-Za-z_][\p{L}\p{N}_]*\))?(?:\p{Nd}+\$)?[-+0#]*\p{Nd}*(?:\.\p{Nd}+)?[sdifuxXeEgGc]/uy;
const TAG_RE = new RegExp(`<[${WS}]*/?[${WS}]*[A-Za-z][\\p{L}\\p{N}_:-]*(?:[${WS}][^<>]*?)?[${WS}]*/?[${WS}]*>`, "gu");

function matchingBrace(text, start) {
  let depth = 0;
  for (let i = start; i < text.length; i++) {
    if (text[i] === "{") depth++;
    else if (text[i] === "}") {
      depth--;
      if (depth === 0) return i;
    }
  }
  return -1;
}

// Переменные: {$x}, {{x}}, ${x}, {DateTime(...)}, %s, %(name)s … → [[начало, конец, текст]].
export function placeholders(text) {
  const found = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (ch === "{" || (ch === "$" && text[i + 1] === "{")) {
      const brace = ch === "{" ? i : i + 1;
      const end = matchingBrace(text, brace);
      if (end !== -1) {
        // В ELMA365 фигурные скобки служат только для подстановок.
        if (strip(text.slice(brace + 1, end))) found.push([i, end + 1, text.slice(i, end + 1)]);
        i = end + 1;
        continue;
      }
    }
    if (ch === "%") {
      PRINTF_RE.lastIndex = i;
      const m = PRINTF_RE.exec(text);
      if (m) {
        found.push([i, i + m[0].length, m[0]]);
        i += m[0].length;
        continue;
      }
      if (text[i + 1] === "%") {
        i += 2;
        continue;
      }
    }
    i++;
  }
  return found;
}

export function tags(text) {
  return [...text.matchAll(TAG_RE)].map((m) => [m.index, m.index + m[0].length, m[0]]);
}

const squash = (s) => s.replace(new RegExp(`[${WS}]+`, "g"), "");

// <br/>, <br />, < br>, <BR> — один и тот же тег.
function tagNorm(tag) {
  const m = new RegExp(`^<[${WS}]*(/?)[${WS}]*([A-Za-z][\\p{L}\\p{N}_:-]*)`, "u").exec(tag);
  const name = (m ? m[2] : tag).toLowerCase();
  return (m && m[1] ? "/" : "") + name;
}

// (потеряны, лишние, пары «изменена»: [как в оригинале, как в переводе])
function compareTokens(src, tr, norm) {
  const missing = multisetMinus(src, tr);
  const extra = multisetMinus(tr, src);
  const pairs = [];
  // 1) отличаются только пробелами/регистром тега — точно та же переменная
  for (const m of [...missing]) {
    for (const e of extra) {
      if (norm(m) === norm(e)) {
        pairs.push([m, e]);
        missing.splice(missing.indexOf(m), 1);
        extra.splice(extra.indexOf(e), 1);
        break;
      }
    }
  }
  // 2) осталась ровно одна пропавшая и одна лишняя — переменную «перевели»
  if (missing.length === 1 && extra.length === 1) pairs.push([missing.pop(), extra.pop()]);
  // порядок пар — как в переводе
  const pos = (tok) => (tr.includes(tok) ? tr.indexOf(tok) : 0);
  pairs.sort((a, b) => pos(a[1]) - pos(b[1]));
  return [missing, extra, pairs];
}

// Заменить в переводе каждую изменённую переменную на оригинальную.
function replaceTokens(translation, spans, pairs) {
  const todo = pairs.map((p) => [...p]);
  const out = [];
  let last = 0;
  for (const [start, end, tok] of spans) {
    const k = todo.findIndex(([, bad]) => bad === tok);
    if (k !== -1) {
      out.push(translation.slice(last, start), todo[k][0]);
      last = end;
      todo.splice(k, 1);
    }
  }
  out.push(translation.slice(last));
  return out.join("");
}

// --------------------------------------------------------------------------- правила

function checkEmpty(source, tr) {
  return !tr && strip(source) ? [issue("empty", ERROR, "Перевод пустой.")] : [];
}

function checkFuzzy(source, tr, ctx) {
  if (!ctx.fuzzy) return [];
  return [issue("fuzzy", WARNING, "Помечено как черновик (fuzzy) — ELMA365 его не покажет. " +
                                  "Проверьте перевод и сохраните его, пометка снимется.")];
}

function checkVariables(source, tr) {
  const srcSpans = placeholders(source);
  const trSpans = placeholders(tr);
  const src = srcSpans.map((s) => s[2]);
  const trl = trSpans.map((s) => s[2]);
  if (sameMultiset(src, trl)) return [];
  const [missing, extra, pairs] = compareTokens(src, trl, squash);
  const fix = pairs.length && !missing.length && !extra.length ? replaceTokens(tr, trSpans, pairs) : null;
  const issues = pairs.map(([orig, bad]) => issue("variables", ERROR, `Переменная изменена: ${bad} — в оригинале ${orig}`, fix));
  if (missing.length) issues.push(issue("variables", ERROR, `Потеряна переменная: ${missing.join(", ")}`));
  if (extra.length) issues.push(issue("variables", ERROR, `Лишняя переменная: ${extra.join(", ")}`));
  return issues;
}

function checkTags(source, tr) {
  const trSpans = tags(tr);
  const src = tags(source).map((s) => s[2]);
  const trl = trSpans.map((s) => s[2]);
  if (sameMultiset(src, trl)) return [];
  const [missing, extra, pairs] = compareTokens(src, trl, tagNorm);
  // пара «одна потерялась, одна лишняя» для тегов разных имён — это не «изменён»
  const realPairs = pairs.filter(([a, b]) => tagNorm(a) === tagNorm(b));
  for (const [a, b] of pairs) {
    if (tagNorm(a) !== tagNorm(b)) {
      missing.push(a);
      extra.push(b);
    }
  }
  const fix = realPairs.length && !missing.length && !extra.length ? replaceTokens(tr, trSpans, realPairs) : null;
  const issues = realPairs.map(([orig, bad]) => issue("tags", ERROR, `Тег записан иначе: ${bad} — в оригинале ${orig}`, fix));
  if (missing.length) issues.push(issue("tags", ERROR, `Потерян тег: ${missing.join(", ")}`));
  if (extra.length) issues.push(issue("tags", ERROR, `Лишний тег: ${extra.join(", ")}`));
  return issues;
}

const PAIRS = { ")": "(", "]": "[", "}": "{" };

function unbalanced(text) {
  const stack = [];
  const bad = [];
  for (const ch of text) {
    if ("([{".includes(ch)) stack.push(ch);
    else if (")]}".includes(ch)) {
      if (stack.length && stack[stack.length - 1] === PAIRS[ch]) stack.pop();
      else bad.push(ch);
    }
  }
  return bad.concat(stack);
}

function checkBrackets(source, tr) {
  const bad = unbalanced(tr);
  if (bad.length && !sameMultiset(bad, unbalanced(source))) {
    return [issue("brackets", ERROR, `Непарная скобка: ${unique(bad).join(" ")}`)];
  }
  return [];
}

const count = (s, ch) => s.split(ch).length - 1;

function checkQuotes(source, tr) {
  const issues = [];
  if (count(tr, '"') % 2 && !(count(source, '"') % 2)) {
    issues.push(issue("quotes", ERROR, 'Непарная кавычка " — проверьте, не потерялась ли вторая.'));
  }
  if (count(tr, "«") !== count(tr, "»") && count(source, "«") === count(source, "»")) {
    issues.push(issue("quotes", ERROR, "Непарные кавычки « »."));
  }
  return issues;
}

export function edges(text) {
  const core = strip(text);
  if (!core) return [text, ""];
  const start = text.indexOf(core);
  return [text.slice(0, start), text.slice(start + core.length)];
}

function withEdges(source, tr) {
  const [lead, trail] = edges(source);
  return lead + strip(tr) + trail;
}

function showWs(s) {
  if (!s) return "ничего";
  return "«" + s.replaceAll("\n", "\\n").replaceAll("\t", "\\t").replaceAll(" ", "␣") + "»";
}

function checkEdges(source, tr) {
  if (!strip(tr) || !strip(source)) return [];
  const [sLead, sTrail] = edges(source);
  const [tLead, tTrail] = edges(tr);
  if (sLead === tLead && sTrail === tTrail) return [];
  const parts = [];
  if (sLead !== tLead) parts.push(`в начале ${showWs(tLead)}, в оригинале ${showWs(sLead)}`);
  if (sTrail !== tTrail) parts.push(`в конце ${showWs(tTrail)}, в оригинале ${showWs(sTrail)}`);
  const level = (sLead + sTrail).includes("\n") !== (tLead + tTrail).includes("\n") ? ERROR : WARNING;
  return [issue("edges", level, "Пробелы по краям не как в оригинале: " + parts.join("; "), withEdges(source, tr))];
}

const NOT_WS = `[^${WS}]`;
const DOUBLE_RE = new RegExp(`(?<=${NOT_WS})[ \\u00a0]{2,}(?=${NOT_WS})`, "g");

function checkDoubleSpaces(source, tr) {
  const has = (s) => new RegExp(DOUBLE_RE.source).test(s);
  if (has(tr) && !has(source)) {
    return [issue("double_spaces", WARNING, "Двойной пробел внутри текста.", tr.replace(DOUBLE_RE, " "))];
  }
  return [];
}

function checkNewlines(source, tr) {
  const s = count(source, "\n");
  const t = count(tr, "\n");
  if (s !== t && tr) return [issue("newlines", WARNING, `Переносов строк (\\n): в переводе ${t}, в оригинале ${s}.`)];
  return [];
}

function ending(text) {
  const m = /(\.\.\.|…|[.:?!;])$/.exec(rstrip(text));
  if (!m) return "";
  return m[1] === "..." ? "…" : m[1];
}

function checkPunctuation(source, tr) {
  if (!strip(tr)) return [];
  const s = ending(source);
  const t = ending(tr);
  if (s === t) return [];
  const show = (x) => (x ? `«${x}»` : "нет знака");
  return [issue("punctuation", WARNING, `В конце ${show(t)}, в оригинале ${show(s)}.`)];
}

const CYR_RE = /[А-Яа-яЁё]/;
export const LATIN_LANGS = new Set(["en", "de", "fr", "es", "tr", "uz", "it", "pt", "pl", "nl"]);

function outsidePlaceholders(text) {
  const spans = [...placeholders(text), ...tags(text)].sort((a, b) =>
    a[0] - b[0] || a[1] - b[1] || (a[2] < b[2] ? -1 : a[2] > b[2] ? 1 : 0));
  const out = [];
  let last = 0;
  for (const [start, end] of spans) {
    if (start >= last) {
      out.push(text.slice(last, start));
      last = end;
    }
  }
  out.push(text.slice(last));
  return out.join("");
}

function checkUntranslated(source, tr, ctx) {
  if (!strip(tr)) return [];
  const plain = outsidePlaceholders(tr);
  if (strip(tr) === strip(source) && CYR_RE.test(plain)) {
    return [issue("untranslated", WARNING, "Перевод совпадает с оригиналом — возможно, не переведено.")];
  }
  const base = (ctx.lang || "").split("_")[0].toLowerCase();
  if (LATIN_LANGS.has(base)) {
    const words = plain.match(/[А-Яа-яЁё]+/g) || [];
    if (words.length) {
      return [issue("untranslated", WARNING, `Русские слова в переводе: ${unique(words.slice(0, 5)).join(", ")}`)];
    }
  }
  return [];
}

// --------------------------------------------------------------------------- реестр

// Порядок важен: по нему идёт сводка и «исправить все».
export const RULES = [
  { id: "empty", title: "Нет перевода", level: ERROR, func: checkEmpty },
  { id: "fuzzy", title: "Черновик (fuzzy)", level: WARNING, func: checkFuzzy },
  { id: "variables", title: "Переменные", level: ERROR, func: checkVariables },
  { id: "tags", title: "HTML-теги", level: ERROR, func: checkTags },
  { id: "brackets", title: "Непарные скобки", level: ERROR, func: checkBrackets },
  { id: "quotes", title: "Непарные кавычки", level: ERROR, func: checkQuotes },
  { id: "edges", title: "Пробелы и переносы по краям", level: WARNING, func: checkEdges },
  { id: "double_spaces", title: "Двойные пробелы", level: WARNING, func: checkDoubleSpaces },
  { id: "newlines", title: "Переносы строк \\n", level: WARNING, func: checkNewlines },
  { id: "punctuation", title: "Знак в конце", level: WARNING, func: checkPunctuation },
  { id: "untranslated", title: "Не переведено", level: WARNING, func: checkUntranslated },
].map((r, order) => ({ ...r, order }));

export const RULES_BY_ID = Object.fromEntries(RULES.map((r) => [r.id, r]));

// Все проблемы пары оригинал/перевод. Пустой перевод проверяется только на пустоту.
export function check(source, tr, ctx = {}) {
  ctx = { lang: "", fuzzy: false, ...ctx };
  if (!tr) return [...checkEmpty(source, tr, ctx), ...checkFuzzy(source, tr, ctx)];
  const issues = [];
  for (const r of RULES) {
    if (r.id !== "empty") issues.push(...r.func(source, tr, ctx));
  }
  return issues;
}

// Применить все надёжные исправления (или только правила only) — по одному, с перепроверкой.
export function fixAll(source, tr, ctx = {}, only = null) {
  for (let i = 0; i < 10; i++) {
    const fixes = check(source, tr, ctx).filter((x) => x.fix !== null && (only === null || x.rule === only));
    if (!fixes.length || fixes[0].fix === tr) return tr;
    tr = fixes[0].fix;
  }
  return tr;
}
