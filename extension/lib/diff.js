// «Разница»: какие строки оригинала отсутствуют или не переведены в переведённом файле.
// Перенос compare_files из app/po_diff.py.

import { translatableEntries, entryKey, clonePo } from "./po.js";

const item = (e) => ({ key: entryKey(e), msgctxt: e.msgctxt, msgid: e.msgid, msgid_plural: e.msgid_plural || "" });

function isTranslated(e) {
  if (e.msgid_plural) {
    const values = Object.values(e.msgstr_plural);
    return values.length > 0 && values.every(Boolean);
  }
  return Boolean(e.msgstr);
}

// {missing, untranslated, fuzzy, extra, translated, total}
export function compareFiles(original, translated) {
  const tr = new Map(translatableEntries(translated).map((e) => [entryKey(e), e]));
  const res = { missing: [], untranslated: [], fuzzy: [], extra: [], translated: 0, total: 0 };
  const keys = new Set();
  for (const e of translatableEntries(original)) {
    const key = entryKey(e);
    keys.add(key);
    res.total++;
    const t = tr.get(key);
    if (!t) res.missing.push(item(e));
    else if (!isTranslated(t)) res.untranslated.push(item(e));
    else if (t.flags.includes("fuzzy")) res.fuzzy.push(item(e));
    else res.translated++;
  }
  res.extra = [...tr].filter(([k]) => !keys.has(k)).map(([, e]) => item(e));
  return res;
}

// .po только со строками, которые нужно перевести (нет в переводе или пустые):
// заголовок и порядок — как в оригинале.
export function newStringsPo(original, result) {
  const need = new Set([...result.missing, ...result.untranslated].map((i) => i.key));
  const po = clonePo(original);
  po.entries = po.entries.filter((e) => !e.obsolete && e.msgid !== "" && need.has(entryKey(e)));
  return po;
}
