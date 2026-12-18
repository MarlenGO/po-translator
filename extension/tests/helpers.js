// Общие помощники для тестов: пути к данным и имитация перевода Яндексом (как tests/conftest.py).
import { readFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
export const REPO = path.resolve(here, "..", "..");
export const DATA = path.join(REPO, "tests", "data");
export const SAMPLE = path.join(REPO, "samples", "elma_sample.po");

export function readData(name) {
  return readFileSync(path.join(DATA, name));
}

// Файлы для проверки «прочитать → записать»; samples/ есть только у разработчика.
export function poFiles() {
  const files = [path.join(DATA, "elma_like.po"), path.join(DATA, "edge_cases.po")];
  if (existsSync(SAMPLE)) files.push(SAMPLE);
  return files;
}

// Всё, что переводчик обязан оставить как есть: переменные ELMA, DateTime(...), теги, %s.
const PROTECTED = /\{DateTime\([^)]*\)\}|\{\$[^}]*\}|\{[^{}]*\}|<[^>]+>|%\([^)]+\)[sd]|%[sd]/g;

// «Переводит» кириллические слова, не трогая переменные и теги: «Проверка» → «EN_Проверка».
export function fakeTranslate(text, lang = "en") {
  const prefix = lang.toUpperCase() + "_";
  const words = (s) => s.replace(/[А-Яа-яЁё]+/g, (w) => prefix + w);
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(PROTECTED)) {
    parts.push(words(text.slice(last, m.index)), m[0]);
    last = m.index + m[0].length;
  }
  parts.push(words(text.slice(last)));
  return parts.join("");
}
