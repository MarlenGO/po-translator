// Починка кавычек и проверка: правки, массовое исправление, отмена (как tests/test_check.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { parsePo } from "../lib/po.js";
import {
  repairPoText, createCheck, checkRows, summary, editRow, fixRow, previewRuleFix, fixRule, lastBatch,
  undo, changedCount, validatePoText, LangUnknownError, checkHasHeader, addHeader,
} from "../lib/checker.js";
import { decodePoBytes } from "../lib/po.js";
import { readData } from "./helpers.js";

const BROKEN = `msgid "Кнопка \\"OK\\""
msgstr "Button "OK""

msgid ""
"Длинный текст "
"продолжение"
msgstr ""
"Long text "
continuation"

msgid "Без кавычки"
msgstr "No quote
`;

const TRANSLATED = `msgid ""
msgstr ""
"Language: en\\n"
"Content-Type: text/plain; charset=UTF-8\\n"

msgid "Оплата: {$PaymentType.nameRU}"
msgstr "Payment: {$PaymentType. nameRU}"

msgid "Город: {$city.name}"
msgstr "City: {$city. name}"

msgid "Регистрация документа "
msgstr "Document registration"

msgid "Сотрудник {$employee}"
msgstr "Employee"

msgid "Пустая строка"
msgstr ""

msgctxt "button"
msgid "Сохранить"
msgstr "Save"

#, fuzzy
msgid "Черновик"
msgstr "Draft"
`;

test("починка кавычек", () => {
  const [fixed, repairs] = repairPoText(BROKEN);
  assert.deepEqual(repairs.map((r) => r.line), [2, 9, 12]);
  assert.deepEqual(parsePo(fixed).entries.map((e) => [e.msgid, e.msgstr]), [
    ['Кнопка "OK"', 'Button "OK"'],
    ["Длинный текст продолжение", "Long text continuation"],
    ["Без кавычки", "No quote"],
  ]);
});

test("хороший файл починка не трогает", () => {
  const text = decodePoBytes(readData("edge_cases.po"));
  assert.deepEqual(repairPoText(text), [text, []]);
});

test("битый файл чинится при загрузке, оригинал не меняется", () => {
  const chk = createCheck("broken.po", BROKEN, "en");
  assert.equal(chk.repairs.length, 3);
  assert.notEqual(chk.work, BROKEN);
});

test("проверка находит проблемы", () => {
  const chk = createCheck("ru_en.po", TRANSLATED);
  const messages = checkRows(chk).flatMap((r) => r.issues.map((i) => i.message));
  assert.ok(messages.includes("Переменная изменена: {$PaymentType. nameRU} — в оригинале {$PaymentType.nameRU}"));
  assert.ok(messages.includes("Потеряна переменная: {$employee}"));
  assert.ok(messages.includes("Перевод пустой."));
  assert.ok(messages.some((m) => m.startsWith("Помечено как черновик")));
  assert.ok(messages.some((m) => m.startsWith("Пробелы по краям")));
  assert.ok(validatePoText(chk.work).ok);
  const sum = summary(checkRows(chk));
  assert.equal(sum[0].level, "error");
  assert.deepEqual(sum.find((s) => s.id === "variables"), { id: "variables", title: "Переменные", level: "error", count: 3, fixable: 2 });
});

test("язык: из заголовка, по буквам, иначе выбрать вручную", () => {
  assert.equal(createCheck("a.po", TRANSLATED).lang, "en");
  const kk = 'msgid "Описание задачи"\nmsgstr "Тапсырманың сипаттамасы және қосымша ақпарат үшін өріс"\n';
  assert.equal(createCheck("x.po", kk).lang, "kk");
  assert.throws(() => createCheck("y.po", 'msgid "А"\nmsgstr ""\n'), LangUnknownError);
  assert.equal(createCheck("y.po", 'msgid "А"\nmsgstr ""\n', "kk").lang, "kk");
});

test("правка, исправление всех, исправление строки и отмена", () => {
  const chk = createCheck("ru_en.po", TRANSLATED);
  const idxOf = (msgid) => parsePo(chk.work).entries.filter((e) => e.msgid).findIndex((e) => e.msgid === msgid);

  // предпросмотр «исправить все»: файл пока не меняется
  const preview = previewRuleFix(chk, "variables");
  assert.equal(preview.length, 2);
  assert.ok(chk.work.includes("{$PaymentType. nameRU}"));

  assert.equal(fixRule(chk, "variables"), 2);
  assert.ok(chk.work.includes('msgstr "Payment: {$PaymentType.nameRU}"'));
  assert.ok(chk.work.includes('msgstr "City: {$city.name}"'));
  assert.deepEqual(lastBatch(chk), { batch: 1, label: "Исправить все: Переменные", n: 2 });

  // одна строка: пробел в конце из оригинала
  assert.equal(fixRow(chk, idxOf("Регистрация документа "), -1), 1);
  assert.ok(chk.work.includes('msgstr "Document registration "'));

  // ручная правка снимает fuzzy
  editRow(chk, idxOf("Черновик"), -1, "Draft version");
  let draft = parsePo(chk.work).entries.find((e) => e.msgid === "Черновик");
  assert.equal(draft.msgstr, "Draft version");
  assert.ok(!draft.flags.includes("fuzzy"));
  assert.equal(changedCount(chk), 4);

  undo(chk);
  draft = parsePo(chk.work).entries.find((e) => e.msgid === "Черновик");
  assert.equal(draft.msgstr, "Draft");
  assert.ok(draft.flags.includes("fuzzy"));
  undo(chk);
  assert.equal(undo(chk), "Исправить все: Переменные");
  assert.ok(chk.work.includes("{$PaymentType. nameRU}"));
  assert.equal(undo(chk), null);

  assert.throws(() => editRow(chk, 999, -1, "x"), /не найдена/);
});

test("заголовок добавляется к файлу без заголовка", () => {
  const chk = createCheck("x.po", 'msgid "Описание"\nmsgstr "Description"\n');
  assert.equal(checkHasHeader(chk), false);
  addHeader(chk);
  assert.equal(checkHasHeader(chk), true);
  assert.equal(parsePo(chk.work).metadata.get("Language"), "en");
  assert.ok(validatePoText(chk.work).ok);
});
