// Чтение и запись .po — перенос app/po_io.py.
//
// Чтение повторяет конечный автомат polib (те же ошибки, те же поля записей),
// запись — собственный «писатель» PO Translator: перенос длинных строк по байтам
// UTF-8, как у ELMA365 / GNU gettext. Неизменённый файл записывается байт в байт.

import { WS, strip, lstrip, splitWs, splitlines, byteLength, charLength } from "./py.js";

export const WRAP_WIDTH = 80;
export const CTX_SEP = "\x04";

// код → [название, Plural-Forms] (app/languages.py)
export const LANGUAGES = {
  en: ["English", "nplurals=2; plural=(n != 1);"],
  kk: ["Қазақша", "nplurals=2; plural=(n != 1);"],
  ru: ["Русский", "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && " +
                  "n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);"],
  uz: ["O‘zbekcha", "nplurals=2; plural=(n != 1);"],
  ky: ["Кыргызча", "nplurals=1; plural=0;"],
  tr: ["Türkçe", "nplurals=2; plural=(n > 1);"],
  de: ["Deutsch", "nplurals=2; plural=(n != 1);"],
  fr: ["Français", "nplurals=2; plural=(n > 1);"],
  es: ["Español", "nplurals=2; plural=(n != 1);"],
  zh: ["中文", "nplurals=1; plural=0;"],
};

export function languageName(code) {
  return LANGUAGES[code] ? LANGUAGES[code][0] : code;
}

export function pluralFormsFor(code) {
  return LANGUAGES[code] ? LANGUAGES[code][1] : "nplurals=2; plural=(n != 1);";
}

export function nplurals(lang) {
  const m = /nplurals\s*=\s*(\d+)/.exec(pluralFormsFor(lang));
  return m ? Number(m[1]) : 2;
}

export function normalizeLang(code) {
  code = strip(code || "");
  const cleaned = [...code].filter((ch) => /[A-Za-z0-9_-]/.test(ch)).join("");
  if (!cleaned || cleaned !== code || cleaned.length > 15) {
    throw new UserError(`Некорректный код языка: «${code}». Пример: en, kk, pt_BR.`);
  }
  return cleaned;
}

export class UserError extends Error {}
export class PoReadError extends UserError {}

// --------------------------------------------------------------------------- ключи

export function makeKey(msgctxt, msgid) {
  return msgctxt ? `${msgctxt}${CTX_SEP}${msgid}` : msgid;
}

export function entryKey(entry) {
  return makeKey(entry.msgctxt, entry.msgid);
}

export function splitKey(key) {
  const i = key.indexOf(CTX_SEP);
  return i === -1 ? [null, key] : [key.slice(0, i), key.slice(i + 1)];
}

// Записи, которые переводятся: без заголовка и без устаревших (#~).
export function translatableEntries(po) {
  return po.entries.filter((e) => !e.obsolete && e.msgid !== "");
}

// --------------------------------------------------------------------------- чтение

function newEntry() {
  return {
    tcomment: "", comment: "", occurrences: [], flags: [],
    previous_msgctxt: null, previous_msgid: null, previous_msgid_plural: null,
    msgctxt: null, msgid: "", msgid_plural: "", msgstr: "", msgstr_plural: {},
    obsolete: false,
  };
}

const UNESCAPE = { n: "\n", t: "\t", r: "\r", v: "\v", b: "\b", f: "\f", "\\": "\\", '"': '"' };

function unescape(s) {
  return s.replace(/\\(\\|n|t|r|v|b|f|")/g, (_, c) => UNESCAPE[c]);
}

// Переходы автомата polib: символ → [состояния, из которых можно прийти, новое состояние].
const ALL = ["st", "he", "gc", "oc", "fl", "ct", "pc", "pm", "pp", "tc", "ms", "mp", "mx", "mi"];
const TRANSITIONS = {};
function addTransition(symbol, states, next) {
  for (const s of states) TRANSITIONS[`${symbol}:${s}`] = next;
}
addTransition("tc", ["st", "he"], "he");
addTransition("tc", ["gc", "oc", "fl", "tc", "pc", "pm", "pp", "ms", "mp", "mx", "mi"], "tc");
for (const sym of ["gc", "oc", "fl", "pc", "pm", "pp"]) addTransition(sym, ALL, sym);
addTransition("ct", ["st", "he", "gc", "oc", "fl", "tc", "pc", "pm", "pp", "ms", "mx"], "ct");
addTransition("mi", ["st", "he", "gc", "oc", "fl", "ct", "tc", "pc", "pm", "pp", "ms", "mx"], "mi");
addTransition("mp", ["tc", "gc", "pc", "pm", "pp", "mi"], "mp");
addTransition("ms", ["mi", "mp", "tc"], "ms");
addTransition("mx", ["mi", "mx", "mp", "tc"], "mx");
addTransition("mc", ["ct", "mi", "mp", "ms", "mx", "pm", "pp", "pc"], "mc");

const KEYWORDS = { msgctxt: "ct", msgid: "mi", msgstr: "ms", msgid_plural: "mp" };
const PREV_KEYWORDS = { msgid_plural: "pp", msgid: "pm", msgctxt: "pc" };
const UNESCAPED_QUOTE = /(?:[^\\]|^)"/;

export function parsePo(text) {
  const po = { header: "", metadata: new Map(), metadataIsFuzzy: false, entries: [] };
  let entry = newEntry();
  let state = "st";
  let token = "";
  let obsolete = false;
  let pluralIndex = 0;
  let lineNo = 0;
  let tokens = [];

  const fail = (why = "") => {
    throw new PoReadError(`Файл не похож на корректный .po: Syntax error in po file (line ${lineNo})${why}`);
  };
  const startNewEntryIfNeeded = () => {
    if (state === "ms" || state === "mx") {
      po.entries.push(entry);
      entry = newEntry();
    }
  };
  const handlers = {
    he() {
      if (po.header !== "") po.header += "\n";
      po.header += token.slice(2);
      return true;
    },
    tc() {
      startNewEntryIfNeeded();
      if (entry.tcomment !== "") entry.tcomment += "\n";
      let c = token.replace(/^#+/, "");
      if (c.startsWith(" ")) c = c.slice(1);
      entry.tcomment += c;
      return true;
    },
    gc() {
      startNewEntryIfNeeded();
      if (entry.comment !== "") entry.comment += "\n";
      entry.comment += token.slice(3);
      return true;
    },
    oc() {
      startNewEntryIfNeeded();
      for (const occ of splitWs(token.slice(3))) {
        const i = occ.lastIndexOf(":");
        if (i === -1) {
          entry.occurrences.push([occ, ""]);
          continue;
        }
        const line = occ.slice(i + 1);
        if (/^\p{Nd}+$/u.test(line)) entry.occurrences.push([occ.slice(0, i), line]);
        else entry.occurrences.push([occ, ""]);
      }
      return true;
    },
    fl() {
      startNewEntryIfNeeded();
      entry.flags.push(...token.slice(3).split(",").map(strip));
      return true;
    },
    pp() {
      startNewEntryIfNeeded();
      entry.previous_msgid_plural = unescape(token.slice(1, -1));
      return true;
    },
    pm() {
      startNewEntryIfNeeded();
      entry.previous_msgid = unescape(token.slice(1, -1));
      return true;
    },
    pc() {
      startNewEntryIfNeeded();
      entry.previous_msgctxt = unescape(token.slice(1, -1));
      return true;
    },
    ct() {
      startNewEntryIfNeeded();
      entry.msgctxt = unescape(token.slice(1, -1));
      return true;
    },
    mi() {
      startNewEntryIfNeeded();
      entry.obsolete = obsolete;
      entry.msgid = unescape(token.slice(1, -1));
      return true;
    },
    mp() {
      entry.msgid_plural = unescape(token.slice(1, -1));
      return true;
    },
    ms() {
      entry.msgstr = unescape(token.slice(1, -1));
      return true;
    },
    mx() {
      const index = token[7];
      if (!/^[0-9]$/.test(index || "")) fail();
      const value = token.slice(token.indexOf('"') + 1, -1);
      entry.msgstr_plural[Number(index)] = unescape(value);
      pluralIndex = Number(index);
      return true;
    },
    mc() {
      const t = unescape(token.slice(1, -1));
      if (state === "ct") entry.msgctxt += t;
      else if (state === "mi") entry.msgid += t;
      else if (state === "mp") entry.msgid_plural += t;
      else if (state === "ms") entry.msgstr += t;
      else if (state === "mx") entry.msgstr_plural[pluralIndex] += t;
      else if (state === "pp") entry.previous_msgid_plural += t;
      else if (state === "pm") entry.previous_msgid += t;
      else if (state === "pc") entry.previous_msgctxt += t;
      return false;  // состояние не меняется
    },
  };
  const process = (symbol) => {
    const next = TRANSITIONS[`${symbol}:${state}`];
    if (!next) fail();
    if (handlers[next]()) state = next;
  };

  for (let line of splitlines(text)) {
    lineNo++;
    line = strip(line);
    if (line === "") continue;
    tokens = line.split(new RegExp(`[${WS}]+`));
    if (tokens.length > 3) tokens = [tokens[0], tokens[1], tokens.slice(2).join(" ")];
    let nb = tokens.length;

    if (tokens[0] === "#~|") continue;
    if (tokens[0] === "#~" && nb > 1) {
      line = strip(line.slice(3));
      tokens = tokens.slice(1);
      nb -= 1;
      obsolete = true;
    } else {
      obsolete = false;
    }

    if (Object.hasOwn(KEYWORDS, tokens[0]) && nb > 1) {
      line = lstrip(line.slice(tokens[0].length));
      if (UNESCAPED_QUOTE.test(line.slice(1, -1))) fail(": unescaped double quote found");
      token = line;
      process(KEYWORDS[tokens[0]]);
      continue;
    }
    token = line;

    if (tokens[0] === "#:") {
      if (nb <= 1) continue;
      process("oc");
    } else if (line.slice(0, 1) === '"') {
      if (UNESCAPED_QUOTE.test(line.slice(1, -1))) fail(": unescaped double quote found");
      process("mc");
    } else if (line.slice(0, 7) === "msgstr[") {
      process("mx");
    } else if (tokens[0] === "#,") {
      if (nb <= 1) continue;
      process("fl");
    } else if (tokens[0] === "#" || tokens[0].startsWith("##")) {
      if (line === "#") token = "# ";
      process("tc");
    } else if (tokens[0] === "#.") {
      if (nb <= 1) continue;
      process("gc");
    } else if (tokens[0] === "#|") {
      if (nb <= 1) fail();
      line = lstrip(line.slice(2));
      token = line;
      if (tokens[1].startsWith('"')) {
        process("mc");
        continue;
      }
      if (nb === 2) fail(": invalid continuation line");
      if (!Object.hasOwn(PREV_KEYWORDS, tokens[1])) fail(`: unknown keyword ${tokens[1]}`);
      token = lstrip(line.slice(tokens[1].length));
      process(PREV_KEYWORDS[tokens[1]]);
    } else {
      fail();
    }
  }
  // Последняя запись добавляется, только если файл не кончается комментарием.
  if (tokens.length > 0 && !tokens[0].startsWith("#")) po.entries.push(entry);

  // Заголовок: запись с пустым msgid (не устаревшая).
  const matches = po.entries.filter((e) => !e.obsolete && e.msgid === "");
  let headerEntry = null;
  if (matches.length === 1) headerEntry = matches[0];
  else if (matches.length > 1) {
    for (const m of matches) if (!m.msgctxt) headerEntry = m;
    headerEntry = headerEntry || matches[0];
  }
  if (headerEntry) {
    po.entries.splice(po.entries.indexOf(headerEntry), 1);
    po.metadataIsFuzzy = headerEntry.flags.length > 0;
    let key = null;
    for (const msg of splitlines(headerEntry.msgstr)) {
      const i = msg.indexOf(":");
      if (i !== -1) {
        key = msg.slice(0, i);
        po.metadata.set(key, strip(msg.slice(i + 1)));
      } else if (key !== null) {
        po.metadata.set(key, po.metadata.get(key) + "\n" + strip(msg));
      }
    }
  }
  return po;
}

// Байты файла → текст (UTF-8, BOM убирается) или понятная ошибка.
export function decodePoBytes(bytes) {
  try {
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: false }).decode(bytes);
  } catch {
    throw new PoReadError("Файл не в кодировке UTF-8. ELMA365 выгружает .po в UTF-8 — " +
                          "проверьте, что загружен правильный файл.");
  }
}

export function hasHeader(po) {
  return po.metadata.size > 0 || po.header !== "";
}

// --------------------------------------------------------------------------- заголовок

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? "+" : "-";
  const abs = Math.abs(off);
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}` +
         `${sign}${p(Math.floor(abs / 60))}${p(abs % 60)}`;
}

// Заголовок для перевода на язык lang (set_language_header).
export function setLanguageHeader(po, lang, project = "") {
  const md = po.metadata;
  const now = nowStamp();
  if (md.size === 0) {
    md.set("Project-Id-Version", project || "ELMA365");
    md.set("PO-Revision-Date", now);
    md.set("Language", lang);
    md.set("MIME-Version", "1.0");
    md.set("Content-Type", "text/plain; charset=UTF-8");
    md.set("Content-Transfer-Encoding", "8bit");
    md.set("Plural-Forms", pluralFormsFor(lang));
    md.set("X-Generator", "PO Translator");
    return;
  }
  md.set("Language", lang);
  if (md.has("PO-Revision-Date")) md.set("PO-Revision-Date", now);
  if (!md.has("MIME-Version")) md.set("MIME-Version", "1.0");
  const ct = md.get("Content-Type") || "";
  if (!ct.includes("charset=")) md.set("Content-Type", "text/plain; charset=UTF-8");
  else md.set("Content-Type", ct.replace(new RegExp(`charset=[^;${WS}]*`, "g"), "charset=UTF-8"));
  if (!md.has("Content-Transfer-Encoding")) md.set("Content-Transfer-Encoding", "8bit");
  md.set("Plural-Forms", pluralFormsFor(lang));
}

// --------------------------------------------------------------------------- запись

export function escapePo(s) {
  return s.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\n/g, "\\n")
    .replace(/\t/g, "\\t").replace(/\r/g, "\\r");
}

const TOKEN_RE = /.*?(?:\\n| |$)/gs;
const LINE_RE = /.*?(?:\\n|$)/gs;

// Строки .po для `keyword "value"` с переносом как в ELMA365/gettext.
// wrap=false — длинный текст не делится по ширине 80 (делится только после "\n").
export function formatString(keyword, value, prefix = "", wrap = true) {
  const e = escapePo(value);
  const body = e.endsWith("\\n") ? e.slice(0, -2) : e;
  const hasInnerNewline = body.includes("\\n");
  if (byteLength(prefix + keyword) + 3 + byteLength(e) <= WRAP_WIDTH && !hasInnerNewline) {
    return [`${prefix}${keyword} "${e}"`];
  }
  if (!wrap) {
    const parts = (e.match(LINE_RE) || []).filter(Boolean);
    return [`${prefix}${keyword} ""`, ...parts.map((part) => `${prefix}"${part}"`)];
  }
  const tokens = (e.match(TOKEN_RE) || []).filter(Boolean);
  const lines = [];
  let cur = "";
  const prefixBytes = byteLength(prefix);
  let curBytes = 0;
  for (const tok of tokens) {
    const tokBytes = byteLength(tok);
    if (cur && prefixBytes + curBytes + tokBytes + 2 > WRAP_WIDTH) {
      lines.push(cur);
      cur = "";
      curBytes = 0;
    }
    cur += tok;
    curBytes += tokBytes;
    if (tok.endsWith("\\n")) {
      lines.push(cur);
      cur = "";
      curBytes = 0;
    }
  }
  if (cur) lines.push(cur);
  return [`${prefix}${keyword} ""`, ...lines.map((line) => `${prefix}"${line}"`)];
}

function commentLines(marker, text) {
  return text.split("\n").map((line) => (line ? `${marker} ${line}` : marker));
}

function occurrenceLines(occurrences) {
  const refs = occurrences.map(([f, ln]) => (ln ? `${f}:${ln}` : f));
  const lines = [];
  let cur = "#:";
  for (const ref of refs) {
    if (charLength(cur) > 2 && charLength(cur) + 1 + charLength(ref) > WRAP_WIDTH - 1) {
      lines.push(cur);
      cur = "#:";
    }
    cur += " " + ref;
  }
  if (charLength(cur) > 2) lines.push(cur);
  return lines;
}

function formatEntry(entry, wrapMsgstr) {
  const out = [];
  if (entry.tcomment) out.push(...commentLines("#", entry.tcomment));
  if (entry.comment) out.push(...commentLines("#.", entry.comment));
  if (entry.occurrences.length) out.push(...occurrenceLines(entry.occurrences));
  if (entry.flags.length) out.push("#, " + entry.flags.join(", "));
  if (entry.previous_msgctxt !== null) out.push(...formatString("msgctxt", entry.previous_msgctxt, "#| "));
  if (entry.previous_msgid !== null) out.push(...formatString("msgid", entry.previous_msgid, "#| "));
  if (entry.previous_msgid_plural !== null) {
    out.push(...formatString("msgid_plural", entry.previous_msgid_plural, "#| "));
  }
  const p = entry.obsolete ? "#~ " : "";
  if (entry.msgctxt !== null) out.push(...formatString("msgctxt", entry.msgctxt, p));
  out.push(...formatString("msgid", entry.msgid, p));
  if (entry.msgid_plural) {
    out.push(...formatString("msgid_plural", entry.msgid_plural, p));
    const forms = Object.keys(entry.msgstr_plural).length ? entry.msgstr_plural : { 0: "", 1: "" };
    for (const idx of Object.keys(forms).map(Number).sort((a, b) => a - b)) {
      out.push(...formatString(`msgstr[${idx}]`, forms[idx], p, wrapMsgstr));
    }
  } else {
    out.push(...formatString("msgstr", entry.msgstr, p, wrapMsgstr));
  }
  return out;
}

function formatHeader(po) {
  const out = [];
  if (po.header) out.push(...commentLines("#", po.header));
  if (po.metadataIsFuzzy) out.push("#, fuzzy");
  out.push('msgid ""');
  let meta = "";
  for (const [k, v] of po.metadata) meta += `${k}: ${v}\n`;
  out.push(...formatString("msgstr", meta));
  return out;
}

// wrapMsgstr=false — переводы пишутся без переноса по ширине (одной строкой).
export function poToString(po, wrapMsgstr = true) {
  const blocks = [];
  if (hasHeader(po)) blocks.push(formatHeader(po));
  for (const entry of po.entries) {
    if (entry.msgid === "" && !entry.obsolete && !entry.msgctxt) continue;  // заголовок уже записан
    blocks.push(formatEntry(entry, wrapMsgstr));
  }
  return blocks.map((b) => b.join("\n")).join("\n\n") + "\n";
}

export function clonePo(po) {
  return {
    header: po.header,
    metadata: new Map(po.metadata),
    metadataIsFuzzy: po.metadataIsFuzzy,
    entries: po.entries.map((e) => ({
      ...e,
      occurrences: e.occurrences.map((o) => [...o]),
      flags: [...e.flags],
      msgstr_plural: { ...e.msgstr_plural },
    })),
  };
}
