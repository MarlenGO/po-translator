// Чтение/запись .po: сохранение всего, что не меняем (как tests/test_po_io.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import {
  parsePo, poToString, decodePoBytes, translatableEntries, entryKey, makeKey, splitKey,
  formatString, setLanguageHeader, PoReadError,
} from "../lib/po.js";
import { validatePoText } from "../lib/checker.js";
import { poFiles, readData } from "./helpers.js";

const load = (name) => parsePo(decodePoBytes(readData(name)));

test("прочитать и записать — байт в байт", () => {
  for (const file of poFiles()) {
    const text = decodePoBytes(readFileSync(file));
    assert.equal(poToString(parsePo(text)), text, path.basename(file));
  }
});

test("экранирование и многострочные строки", () => {
  const ids = translatableEntries(load("edge_cases.po")).map((e) => e.msgid);
  assert.ok(ids.includes("Первая строка\nВторая строка\n"));
  assert.ok(ids.includes("Колонка\tзначение"));
  assert.ok(ids.includes("Путь C:\\Users\\{$user}"));
  const elma = load("elma_like.po").entries.map((e) => e.msgid);
  assert.ok(elma.includes('Запуск "Приём заявки"'));
  assert.ok(elma.includes("Закрытие заявки по сроку -> Закрытие заявки по инициативе клиента"));
});

test("ключи учитывают контекст", () => {
  const keys = translatableEntries(load("edge_cases.po")).map(entryKey);
  assert.ok(keys.includes(makeKey("кнопка", "Открыть")));
  assert.ok(keys.includes(makeKey("статус", "Открыть")));
  assert.equal(new Set(keys).size, keys.length);
  assert.deepEqual(splitKey(makeKey("кнопка", "Открыть")), ["кнопка", "Открыть"]);
  assert.deepEqual(splitKey("Открыть"), [null, "Открыть"]);
});

test("заголовок, комментарии, флаги и устаревшие записи сохраняются", () => {
  const text = poToString(load("edge_cases.po"));
  assert.ok(text.includes("#. Комментарий разработчика"));
  assert.ok(text.includes("#: form/request.ts:12 form/request.ts:40"));
  assert.ok(text.includes("#, python-format"));
  assert.ok(text.includes('#~ msgid "Старая строка"'));
  assert.ok(text.indexOf('msgid "Заявка"') < text.indexOf('msgid "Готово"'));
});

test("длинные строки переносятся по байтам UTF-8", () => {
  const lines = formatString("msgid", "Очень длинная строка ".repeat(6));
  assert.equal(lines[0], 'msgid ""');
  for (const line of lines) assert.ok(new TextEncoder().encode(line).length <= 80, line);
});

test("перенос строки разбивает строку", () => {
  assert.deepEqual(formatString("msgid", "a\nb"), ['msgid ""', '"a\\n"', '"b"']);
});

test("перевод одной строкой без переноса по ширине", () => {
  const text = "Startup parameters of the element in the context of which the process was started";
  assert.deepEqual(formatString("msgstr", text, "", false), ['msgstr ""', `"${text}"`]);
  assert.deepEqual(formatString("msgstr", "short", "", false), ['msgstr "short"']);
  assert.deepEqual(formatString("msgstr", "a\nb", "", false), ['msgstr ""', '"a\\n"', '"b"']);
});

test("заголовок с языком добавляется в файл без заголовка", () => {
  const po = load("elma_like.po");
  assert.equal(po.metadata.size, 0);
  setLanguageHeader(po, "kk");
  assert.equal(po.metadata.get("Language"), "kk");
  assert.ok(po.metadata.get("Content-Type").includes("charset=UTF-8"));
  assert.ok(po.metadata.get("Plural-Forms").includes("nplurals=2"));
  for (const e of translatableEntries(po)) e.msgstr = e.msgid;
  assert.ok(validatePoText(poToString(po)).ok);
});

test("заголовок обновляется в файле с заголовком", () => {
  const po = load("edge_cases.po");
  setLanguageHeader(po, "en");
  assert.equal(po.metadata.get("Language"), "en");
  assert.equal(po.metadata.get("Project-Id-Version"), "Test");
  assert.ok(po.metadata.get("Plural-Forms").startsWith("nplurals=2"));
});

test("непонятный файл и не UTF-8 — понятная ошибка", () => {
  assert.throws(() => parsePo('msgid "a"\nmsgstr "b "c""\n'), PoReadError);
  assert.throws(() => decodePoBytes(new Uint8Array([0xcf, 0xf0, 0xe8])), /UTF-8/);
  assert.equal(decodePoBytes(new Uint8Array([0xef, 0xbb, 0xbf, 0x61])), "a");
});
