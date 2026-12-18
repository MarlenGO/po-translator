// Файл для Яндекса → «перевод» → отчёт → готовый .po (как tests/test_word_io.py и test_xlsx_io.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  parsePo, poToString, decodePoBytes, translatableEntries, entryKey,
} from "../lib/po.js";
import {
  buildUnits, analyzeImport, applyTranslations, importPreview, rowsWithEdits, editImportRow, parseNumber, fixYandexEntities,
} from "../lib/convert.js";
import { exportXlsx, exportDocx, readTranslatedRows, readXlsxRows } from "../lib/office.js";
import { validatePoText } from "../lib/checker.js";
import { readData, fakeTranslate, poFiles } from "./helpers.js";
import { readFileSync } from "node:fs";

const load = (name) => parsePo(decodePoBytes(readData(name)));

// «Яндекс»: перевести строки, потерять краевые пробелы, перемешать.
function yandex(rows, lang = "en", edit = (n, t) => t) {
  const out = [];
  for (const r of rows) {
    const text = edit(r.number, fakeTranslate(r.text, lang).trim());
    if (text !== null) out.push({ ...r, text });
  }
  out.reverse();
  return out.map((r, i) => ({ ...r, position: i + 1 }));
}

test("уникальные тексты без краевых пробелов", () => {
  const units = buildUnits(load("elma_like.po"));
  const texts = units.map((u) => u.text);
  assert.equal(new Set(texts).size, texts.length);
  const reg = units.find((u) => u.text === "Регистрация документа");
  assert.equal(reg.keys.length, 2);  // «Регистрация документа» и «Регистрация документа »
  assert.ok(!texts.includes(""));
  const plural = buildUnits(load("edge_cases.po")).filter((u) => u.keys.some((k) => k.field === "msgid_plural"));
  assert.deepEqual(plural.map((u) => u.text), ["{n} файлов"]);
});

for (const [ext, exporter] of [["xlsx", exportXlsx], ["docx", exportDocx]]) {
  test(`${ext}: выгрузка читается обратно без потерь`, async () => {
    for (const file of poFiles()) {
      const units = buildUnits(parsePo(decodePoBytes(readFileSync(file))));
      const rows = await readTranslatedRows(`x.${ext}`, await exporter(units));
      assert.deepEqual(rows.map((r) => [r.number, r.text]), units.map((u) => [u.n, u.text]));
    }
  });

  test(`${ext}: перевод по номерам, края из оригинала, заголовок`, async () => {
    const po = load("elma_like.po");
    const units = buildUnits(po);
    const rows = yandex(await readTranslatedRows(`x.${ext}`, await exporter(units)));
    const report = analyzeImport(units, rows);
    assert.ok(report.ok, report.errors.join("; "));
    const { po: out, stats } = applyTranslations(po, units, rows, "en", { project: "elma_like" });
    assert.equal(stats.left_empty, 0);
    const byId = new Map(translatableEntries(out).map((e) => [e.msgid, e.msgstr]));
    assert.equal(byId.get("Регистрация документа "), "EN_Регистрация EN_документа ");
    assert.equal(byId.get("Проверить остатки {$warehouse}"), "EN_Проверить EN_остатки {$warehouse}");
    assert.equal(byId.get("  "), "  ");
    assert.equal(out.metadata.get("Language"), "en");
    const text = poToString(out, false);
    assert.ok(validatePoText(text).ok);
    assert.equal(po.metadata.size, 0, "исходный .po не меняется");
  });
}

test("множественные формы и контекст", async () => {
  const po = load("edge_cases.po");
  const units = buildUnits(po);
  const rows = yandex(await readXlsxRows(await exportXlsx(units)));
  const { po: out } = applyTranslations(po, units, rows, "kk");
  const pl = translatableEntries(out).find((e) => e.msgid_plural);
  assert.deepEqual(pl.msgstr_plural, { 0: "{n} EN_файл", 1: "{n} EN_файлов" });
  const keys = translatableEntries(out).map(entryKey);
  assert.equal(new Set(keys).size, keys.length);
});

test("отчёт: пропущенные, пустые, неизвестные, перемешанные столбцы", async () => {
  const units = buildUnits(load("elma_like.po"));
  const rows = yandex(await readXlsxRows(await exportXlsx(units)), "en", (n, t) => (n === 3 ? null : n === 5 ? "" : t));
  rows.push({ position: 99, number_raw: "77", number: 77, text: "x", mixed: false });
  rows.push({ position: 100, number_raw: "area 6", number: 6, text: "y", mixed: true });
  const rep = analyzeImport(units, rows);
  assert.equal(rep.ok, false);
  assert.deepEqual(rep.missing, [3]);
  assert.deepEqual(rep.empty, [5]);
  assert.equal(rep.unknown.length, 1);
  assert.ok(rep.errors.some((m) => m.startsWith("Яндекс перемешал слова")));
  const preview = importPreview(units, rows, {});
  assert.equal(preview.find((r) => r.n === 3).why, "Строки с этим номером нет в файле");
  assert.equal(preview.find((r) => r.n === 5).why, "Пустой перевод");
  assert.ok(preview.some((r) => r.unknown));
});

test("правка строки в предпросмотре заменяет строку файла", async () => {
  const units = buildUnits(load("elma_like.po"));
  const fileRows = yandex(await readXlsxRows(await exportXlsx(units)), "en", (n, t) => (n === 3 ? null : t));
  const edits = {};
  editImportRow(units, edits, 3, "  Stock check \r\n");
  assert.deepEqual(edits, { 3: "Stock check" });
  assert.ok(analyzeImport(units, rowsWithEdits(fileRows, edits)).ok);
  assert.ok(importPreview(units, fileRows, edits).find((r) => r.n === 3).edited);
  assert.throws(() => editImportRow(units, edits, 3, "   "), /не может быть пустым/);
  assert.throws(() => editImportRow(units, edits, 999, "x"), /нет в выгрузке/);
  editImportRow(units, edits, 3, null);
  assert.deepEqual(edits, {});
});

test("коды &gt; от Яндекса превращаются обратно в символы", async () => {
  // Так Яндекс вернул «->» в настоящем файле: <t>… -&amp;gt; …</t>
  const units = [{ n: 1, text: "Срок -> клиент", keys: [] }, { n: 2, text: "A &amp; B", keys: [] }, { n: 3, text: "Текст<br/>дальше", keys: [] }];
  const rows = [
    { position: 1, number_raw: "1", number: 1, text: "Deadline -&gt; client", mixed: false },
    { position: 2, number_raw: "2", number: 2, text: "A &amp; B", mixed: false },
    { position: 3, number_raw: "3", number: 3, text: "Text<br/>further", mixed: false },
  ];
  const fixed = fixYandexEntities(units, rows);
  assert.equal(fixed[0].text, "Deadline -> client");
  assert.equal(fixed[1].text, "A &amp; B");  // в оригинале тоже код — не трогаем
  assert.equal(fixed[2], rows[2]);
  // и через настоящий xlsx-файл
  const xlsx = await exportXlsx([{ n: 1, text: "Deadline -&gt; client" }]);
  const read = fixYandexEntities(units, await readXlsxRows(xlsx));
  assert.equal(read[0].text, "Deadline -> client");
});

test("номер из столбца «№»", () => {
  assert.deepEqual(parseNumber("12"), [12, false]);
  assert.deepEqual(parseNumber("№ 7."), [7, false]);
  assert.deepEqual(parseNumber("area 149"), [149, true]);
  assert.deepEqual(parseNumber("No."), [null, false]);
});

test("не тот файл — понятная ошибка", async () => {
  await assert.rejects(readTranslatedRows("x.xlsx", new Uint8Array([1, 2, 3])), /Не удалось открыть Excel-файл/);
  await assert.rejects(readTranslatedRows("x.txt", new Uint8Array()), /Excel \(\.xlsx\) или Word/);
});
