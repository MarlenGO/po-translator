// Мелочи, которые в Python ведут себя иначе, чем в JS: пробелы в strip()/\s,
// splitlines(), длина строк в байтах UTF-8 и в символах.

// Символы, которые Python считает пробельными (str.isspace, \s в re).
export const WS = "\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";

const LEAD_WS = new RegExp(`^[${WS}]+`);
const TRAIL_WS = new RegExp(`[${WS}]+$`);

export function strip(s) {
  return s.replace(LEAD_WS, "").replace(TRAIL_WS, "");
}

export function rstrip(s) {
  return s.replace(TRAIL_WS, "");
}

export function lstrip(s) {
  return s.replace(LEAD_WS, "");
}

const WS_RUN = new RegExp(`[${WS}]+`);

// str.split() без аргументов: по пробелам, без пустых кусков.
export function splitWs(s) {
  const t = strip(s);
  return t ? t.split(WS_RUN) : [];
}

// str.splitlines(): все разделители строк Python, без последней пустой строки.
export function splitlines(s) {
  const lines = s.split(/\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]/);
  if (lines.length && lines[lines.length - 1] === "") lines.pop();
  return lines;
}

const encoder = new TextEncoder();

export function byteLength(s) {
  return encoder.encode(s).length;
}

// len() в Python — число символов (кодовых точек), а не UTF-16 единиц.
export function charLength(s) {
  let n = 0;
  for (const _ of s) n++;
  return n;
}

// Counter(a) == Counter(b)
export function sameMultiset(a, b) {
  if (a.length !== b.length) return false;
  const count = new Map();
  for (const x of a) count.set(x, (count.get(x) || 0) + 1);
  for (const x of b) {
    const n = count.get(x);
    if (!n) return false;
    count.set(x, n - 1);
  }
  return true;
}

// list((Counter(a) - Counter(b)).elements()) — с порядком первого появления в a.
export function multisetMinus(a, b) {
  const left = new Map();
  for (const x of a) left.set(x, (left.get(x) || 0) + 1);
  for (const x of b) if (left.has(x)) left.set(x, left.get(x) - 1);
  const out = [];
  for (const [x, n] of left) for (let i = 0; i < n; i++) out.push(x);
  return out;
}

export function unique(items) {
  return [...new Set(items)];
}

// Path(name).stem
export function stem(name) {
  const base = name.split(/[\\/]/).pop();
  const dot = base.lastIndexOf(".");
  return dot > 0 ? base.slice(0, dot) : base;
}

export function suffix(name) {
  const base = name.split(/[\\/]/).pop();
  const dot = base.lastIndexOf(".");
  return dot > 0 ? base.slice(dot) : "";
}

// Имя файла без запрещённых в Windows символов (как safe_filename в converter.py).
export function safeFilename(name, fallback = "file") {
  let s = strip(name || "").replace(/[\\/:*?"<>|\x00-\x1f]/g, "_");
  s = s.replace(/^[ .]+|[ .]+$/g, "");
  return [...s].slice(0, 150).join("") || fallback;
}
