import { test } from "node:test";
import assert from "node:assert/strict";
import { parsePo, poToString } from "../lib/po.js";
import { compareFiles, newStringsPo } from "../lib/diff.js";

const ORIGINAL = `msgid "Старое"
msgstr ""

msgid "Пустое"
msgstr ""

msgid "Черновик"
msgstr ""

msgid "Новое"
msgstr ""

msgctxt "кнопка"
msgid "Сохранить"
msgstr ""
`;

const TRANSLATED = `msgid "Старое"
msgstr "Old"

msgid "Пустое"
msgstr ""

#, fuzzy
msgid "Черновик"
msgstr "Draft"

msgid "Удалённое"
msgstr "Removed"
`;

test("разница: новые, пустые, черновики, лишние", () => {
  const r = compareFiles(parsePo(ORIGINAL), parsePo(TRANSLATED));
  assert.deepEqual(r.missing.map((i) => i.msgid), ["Новое", "Сохранить"]);
  assert.equal(r.missing[1].msgctxt, "кнопка");
  assert.deepEqual(r.untranslated.map((i) => i.msgid), ["Пустое"]);
  assert.deepEqual(r.fuzzy.map((i) => i.msgid), ["Черновик"]);
  assert.deepEqual(r.extra.map((i) => i.msgid), ["Удалённое"]);
  assert.equal(r.translated, 1);
  assert.equal(r.total, 5);
});

test("разница: .po только с новыми и пустыми строками", () => {
  const original = parsePo(ORIGINAL);
  const po = newStringsPo(original, compareFiles(original, parsePo(TRANSLATED)));
  assert.equal(poToString(po), `msgid "Пустое"
msgstr ""

msgid "Новое"
msgstr ""

msgctxt "кнопка"
msgid "Сохранить"
msgstr ""
`);
  assert.equal(original.entries.length, 5);  // оригинал не изменился
});
