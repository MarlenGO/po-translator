// Правила проверки перевода и автоисправления (как tests/test_rules.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { ERROR, WARNING, RULES, check, fixAll, placeholders } from "../lib/rules.js";

const EN = { lang: "en" };
const KK = { lang: "kk" };
const rulesOf = (source, tr, ctx = EN) => new Set(check(source, tr, ctx).map((i) => `${i.rule}:${i.level}`));

test("хороший перевод без замечаний", () => {
  const src = 'Приказ от {DateTime("DD.MM.YYYY",{$terminationContractDate})} для {$employee.__name}<br/>';
  const tr = 'Order dated {DateTime("DD.MM.YYYY",{$terminationContractDate})} for {$employee.__name}<br/>';
  assert.deepEqual(check(src, tr, EN), []);
});

test("переменные: вложенные и printf", () => {
  const text = 'A {DateTime("DD.MM",{$d})} B {$x} {{y}} ${z} %s %(name)s %1$d 50% done %%';
  assert.deepEqual(placeholders(text).map((p) => p[2]),
    ['{DateTime("DD.MM",{$d})}', "{$x}", "{{y}}", "${z}", "%s", "%(name)s", "%1$d"]);
});

for (const [tr, expected] of [
  ["Payment: {$PaymentType. nameRU}", "Payment: {$PaymentType.nameRU}"],
  ["Payment: {$ТипОплаты.nameRU}", "Payment: {$PaymentType.nameRU}"],
]) {
  test(`изменённая переменная восстанавливается: ${tr}`, () => {
    const src = "Оплата: {$PaymentType.nameRU}";
    assert.ok(check(src, tr, EN).some((i) => i.rule === "variables" && i.message.includes("изменена")));
    assert.equal(fixAll(src, tr, EN), expected);
  });
}

test("потерянные и лишние переменные не исправляются сами", () => {
  let issues = check("Сотрудник {$a} и {$b}", "Employee {$a}", EN);
  assert.ok(issues.some((i) => i.message.includes("Потеряна переменная: {$b}")));
  assert.ok(issues.filter((i) => i.rule === "variables").every((i) => i.fix === null));
  issues = check("Сотрудник", "Employee {$x}", EN);
  assert.ok(issues.some((i) => i.message.includes("Лишняя переменная: {$x}")));
});

test("две изменённые переменные восстанавливаются по порядку", () => {
  assert.equal(fixAll("{$a.b} и {$c.d}", "{$a. b} and {$c. d}", EN), "{$a.b} and {$c.d}");
});

test("теги", () => {
  assert.equal(fixAll("Текст<br/>дальше", "Text< br/>further", EN), "Text<br/>further");
  const issues = check("Текст<br/>дальше<b>жирный</b>", "Text further<b>bold</b>", EN);
  assert.ok(issues.some((i) => i.rule === "tags" && i.message.includes("Потерян тег: <br/>")));
});

test("скобки и кавычки", () => {
  assert.ok(rulesOf("Готово (да)", "Done (yes").has(`brackets:${ERROR}`));
  assert.ok(!rulesOf("Смайл :)", "Smile :)").has(`brackets:${ERROR}`));
  assert.ok(rulesOf('Кнопка "OK"', 'Button "OK').has(`quotes:${ERROR}`));
  assert.ok(rulesOf("Кнопка «OK»", "Button «OK").has(`quotes:${ERROR}`));
});

test("пустой перевод и черновик", () => {
  assert.deepEqual([...rulesOf("Текст", "")], [`empty:${ERROR}`]);
  assert.ok(rulesOf("Текст", "Text", { lang: "en", fuzzy: true }).has(`fuzzy:${WARNING}`));
});

test("не переведено", () => {
  assert.ok(rulesOf("Проверить", "Проверить").has(`untranslated:${WARNING}`));
  assert.ok(rulesOf("Описание задачи", "Task описание").has(`untranslated:${WARNING}`));
  assert.ok(!rulesOf("Поле {$поле}", "Field {$поле}").has(`untranslated:${WARNING}`));
  assert.ok(!rulesOf("Описание задачи", "Тапсырма сипаттамасы", KK).has(`untranslated:${WARNING}`));
  assert.ok(!rulesOf("ID", "ID").has(`untranslated:${WARNING}`));
});

test("края, двойные пробелы, переносы, знак в конце", () => {
  assert.equal(fixAll("Регистрация документа ", "Document registration", EN), "Document registration ");
  assert.equal(fixAll(" Поле", "Field  name", EN), " Field name");
  assert.ok(rulesOf("a\nb\nc", "a\nb c").has(`newlines:${WARNING}`));
  assert.ok(rulesOf("Поле:", "Field").has(`punctuation:${WARNING}`));
  assert.ok(!rulesOf("Загрузка...", "Loading…").has(`punctuation:${WARNING}`));
  assert.ok(rulesOf("Текст\n", "Text").has(`edges:${ERROR}`));
});

test("исправление трогает только своё правило", () => {
  const [src, tr] = ["Поле: {$a.b} ", "Field:  {$a. b}"];
  assert.equal(fixAll(src, tr, EN, "variables"), "Field:  {$a.b}");
  assert.equal(fixAll(src, tr, EN), "Field: {$a.b} ");
});

test("у каждого правила русское название", () => {
  for (const r of RULES) assert.ok(r.title && [ERROR, WARNING].includes(r.level));
});
