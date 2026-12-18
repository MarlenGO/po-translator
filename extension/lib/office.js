// Файл для Яндекс Переводчика (.xlsx / .docx) и чтение переведённого файла.
// Перенос export_xlsx / read_xlsx_rows (app/xlsx_io.py) и export_docx / read_docx_rows (app/word_io.py).
//
// Excel надёжнее Word: Яндекс переводит каждую ячейку отдельно и не трогает
// числовые ячейки, поэтому слова не «переезжают» из текста в столбец «№».
// Текст пишется в общую таблицу строк (sharedStrings.xml), как у настоящего Excel:
// файл с inline-строками Яндекс возвращает без перевода.

import { makeZip, readZip, ZipError } from "./zip.js";
import { parseXml, findAll, child, elements, local, textOf, escapeXml } from "./xml.js";
import { parseNumber } from "./convert.js";
import { UserError } from "./po.js";
import { strip } from "./py.js";

const XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
const NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
const NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships";
const NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types";
const NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument";

export const XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
export const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

export class TranslatedFileError extends UserError {}

// --------------------------------------------------------------------------- Excel

// units — [{n, text}] → байты .xlsx с листом «Перевод»: «№ | Текст».
export async function exportXlsx(units) {
  const strings = [];
  const index = new Map();
  const sst = (text) => {
    if (!index.has(text)) {
      index.set(text, strings.length);
      strings.push(text);
    }
    return index.get(text);
  };
  const rows = [
    `<row r="1"><c r="A1" s="1" t="s"><v>${sst("№")}</v></c><c r="B1" s="1" t="s"><v>${sst("Текст")}</v></c></row>`,
  ];
  units.forEach((unit, i) => {
    const r = i + 2;
    rows.push(`<row r="${r}"><c r="A${r}" s="2"><v>${unit.n}</v></c>` +
              `<c r="B${r}" s="3" t="s"><v>${sst(unit.text)}</v></c></row>`);
  });
  const sheet = XML_HEAD +
    `<worksheet xmlns="${NS_MAIN}" xmlns:r="${NS_REL}">` +
    `<dimension ref="A1:B${units.length + 1}"/>` +
    '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' +
    '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>' +
    '<sheetFormatPr defaultRowHeight="15"/>' +
    '<cols><col min="1" max="1" width="8" customWidth="1"/><col min="2" max="2" width="100" customWidth="1"/></cols>' +
    `<sheetData>${rows.join("")}</sheetData>` +
    '<pageMargins left="0.75" right="0.75" top="1" bottom="1" header="0.5" footer="0.5"/></worksheet>';
  const shared = XML_HEAD +
    `<sst xmlns="${NS_MAIN}" count="${units.length + 2}" uniqueCount="${strings.length}">` +
    strings.map((t) => {
      const preserve = t !== t.trim() || t.includes("\n") ? ' xml:space="preserve"' : "";
      return `<si><t${preserve}>${escapeXml(t)}</t></si>`;
    }).join("") + "</sst>";
  const styles = XML_HEAD +
    `<styleSheet xmlns="${NS_MAIN}">` +
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>' +
    '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>' +
    '<fills count="3"><fill><patternFill/></fill><fill><patternFill patternType="gray125"/></fill>' +
    '<fill><patternFill patternType="solid"><fgColor rgb="00E8EEFB"/><bgColor rgb="00E8EEFB"/></patternFill></fill></fills>' +
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>' +
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
    '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>' +
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top"/></xf>' +
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>' +
    "</cellXfs>" +
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>';
  const workbook = XML_HEAD +
    `<workbook xmlns="${NS_MAIN}" xmlns:r="${NS_REL}"><bookViews><workbookView activeTab="0"/></bookViews>` +
    '<sheets><sheet name="Перевод" sheetId="1" state="visible" r:id="rId1"/></sheets></workbook>';
  const workbookRels = XML_HEAD +
    `<Relationships xmlns="${NS_PKG_REL}">` +
    `<Relationship Id="rId1" Type="${NS_REL}/worksheet" Target="worksheets/sheet1.xml"/>` +
    `<Relationship Id="rId2" Type="${NS_REL}/styles" Target="styles.xml"/>` +
    `<Relationship Id="rId3" Type="${NS_REL}/sharedStrings" Target="sharedStrings.xml"/></Relationships>`;
  const contentTypes = XML_HEAD +
    `<Types xmlns="${NS_CT}">` +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
    '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' +
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' +
    '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>' +
    "</Types>";
  const rootRels = XML_HEAD +
    `<Relationships xmlns="${NS_PKG_REL}"><Relationship Id="rId1" Type="${REL_DOC}" Target="xl/workbook.xml"/></Relationships>`;
  return makeZip([
    ["[Content_Types].xml", contentTypes],
    ["_rels/.rels", rootRels],
    ["xl/workbook.xml", workbook],
    ["xl/_rels/workbook.xml.rels", workbookRels],
    ["xl/styles.xml", styles],
    ["xl/sharedStrings.xml", shared],
    ["xl/worksheets/sheet1.xml", sheet],
  ]);
}

const xmlText = (bytes) => new TextDecoder().decode(bytes);

// Текст элемента <si> / <is>: обычный <t> и <r><t> (без фонетики <rPh>).
function richText(node) {
  const parts = [];
  for (const c of elements(node)) {
    if (local(c) === "t") parts.push(textOf(c));
    else if (local(c) === "r") {
      const t = child(c, "t");
      if (t) parts.push(textOf(t));
    }
  }
  return parts.join("");
}

function columnIndex(ref) {
  const letters = /^[A-Z]+/i.exec(ref || "");
  if (!letters) return null;
  let n = 0;
  for (const ch of letters[0].toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64);
  return n;
}

function resolvePath(base, target) {
  if (target.startsWith("/")) return target.slice(1);
  const parts = base.split("/").slice(0, -1);
  for (const p of target.split("/")) {
    if (p === "..") parts.pop();
    else if (p !== ".") parts.push(p);
  }
  return parts.join("/");
}

// Число из ячейки как str() в Python: целое — без «.0».
function excelNumberText(raw) {
  const value = Number(raw);
  return Number.isNaN(value) ? raw : String(value);
}

// Строки переведённого Excel: [{position, number_raw, number, text, mixed}].
export async function readXlsxRows(bytes) {
  let files;
  try {
    files = await readZip(bytes);
  } catch (exc) {
    throw new TranslatedFileError(`Не удалось открыть Excel-файл: ${exc.message}`);
  }
  const workbookXml = files.get("xl/workbook.xml");
  if (!workbookXml) throw new TranslatedFileError("Не удалось открыть Excel-файл: в архиве нет книги Excel.");
  const shared = files.has("xl/sharedStrings.xml")
    ? findAll(parseXml(xmlText(files.get("xl/sharedStrings.xml"))), "si").map(richText).map((t) => t.replaceAll("x005F_", ""))
    : [];
  const rels = new Map();
  if (files.has("xl/_rels/workbook.xml.rels")) {
    for (const rel of findAll(parseXml(xmlText(files.get("xl/_rels/workbook.xml.rels"))), "Relationship")) {
      rels.set(rel.attrs.Id, resolvePath("xl/workbook.xml", rel.attrs.Target));
    }
  }
  const sheets = findAll(parseXml(xmlText(workbookXml)), "sheet")
    .map((s) => rels.get(s.attrs["r:id"]) || rels.get(Object.entries(s.attrs).find(([k]) => k.endsWith(":id"))?.[1]))
    .filter((path) => path && files.has(path));

  const rows = [];
  let position = 0;
  for (const path of sheets) {
    let first = true;
    for (const row of findAll(parseXml(xmlText(files.get(path))), "row")) {
      const values = {};
      let col = 0;
      for (const c of findAll(row, "c")) {
        col = columnIndex(c.attrs.r) ?? col + 1;
        if (col > 2) continue;
        const type = c.attrs.t || "n";
        let value = null;
        if (type === "inlineStr") {
          const is = child(c, "is");
          value = is ? richText(is) : null;
        } else {
          const v = child(c, "v");
          const raw = v ? textOf(v) : "";
          if (raw) {
            if (type === "s") value = shared[Number(raw)] ?? "";
            else if (type === "b") value = Number(raw) ? "True" : "False";
            else if (type === "n") value = excelNumberText(raw);
            else value = raw;
          }
        }
        values[col] = value;
      }
      const numValue = values[1] ?? null;
      const textValue = values[2] ?? null;
      if (numValue === null && textValue === null) continue;
      const numberRaw = numValue === null ? "" : strip(numValue);
      const [number, mixed] = parseNumber(numberRaw);
      if (first && number === null) {  // шапка «№ | Текст» (возможно, переведённая)
        first = false;
        continue;
      }
      first = false;
      position++;
      const text = (textValue ?? "").replaceAll("\r\n", "\n").replaceAll("_x000D_", "");
      rows.push({ position, number_raw: numberRaw, number, text, mixed });
    }
  }
  if (!rows.length) throw new TranslatedFileError("В Excel-файле не найдено строк «№ | Текст».");
  return rows;
}

// --------------------------------------------------------------------------- Word

function runXml(text, bold = false) {
  const rPr = bold ? "<w:rPr><w:b/></w:rPr>" : "";
  const parts = [];
  for (const piece of text.split(/(\r\n|\n|\r|\t)/)) {
    if (piece === "\t") parts.push("<w:tab/>");
    else if (piece === "\n" || piece === "\r" || piece === "\r\n") parts.push("<w:br/>");
    else if (piece) parts.push(`<w:t xml:space="preserve">${escapeXml(piece)}</w:t>`);
  }
  return `<w:r>${rPr}${parts.join("")}</w:r>`;
}

function cellXml(text, width, bold = false) {
  return `<w:tc><w:tcPr><w:tcW w:w="${width}" w:type="dxa"/></w:tcPr><w:p>${runXml(text, bold)}</w:p></w:tc>`;
}

// units — [{n, text}] → байты .docx с таблицей «№ | Текст».
export async function exportDocx(units) {
  const widths = [907, 9298];  // 1,6 см и 16,4 см
  const border = (side) => `<w:${side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>`;
  const borders = `<w:tblBorders>${["top", "left", "bottom", "right", "insideH", "insideV"].map(border).join("")}</w:tblBorders>`;
  const rows = [`<w:tr>${cellXml("№", widths[0], true)}${cellXml("Текст", widths[1], true)}</w:tr>`];
  for (const unit of units) rows.push(`<w:tr>${cellXml(String(unit.n), widths[0])}${cellXml(unit.text, widths[1])}</w:tr>`);
  const document = XML_HEAD +
    `<w:document xmlns:w="${NS_W}" xmlns:r="${NS_REL}"><w:body>` +
    `<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/><w:jc w:val="center"/>${borders}` +
    '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/></w:tblPr>' +
    `<w:tblGrid><w:gridCol w:w="${widths[0]}"/><w:gridCol w:w="${widths[1]}"/></w:tblGrid>${rows.join("")}</w:tbl>` +
    "<w:p/>" +
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="850" w:bottom="1134" w:left="850" ' +
    'w:header="709" w:footer="709" w:gutter="0"/></w:sectPr></w:body></w:document>';
  const styles = XML_HEAD +
    `<w:styles xmlns:w="${NS_W}"><w:docDefaults><w:rPrDefault><w:rPr>` +
    '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:szCs w:val="22"/>' +
    '<w:lang w:val="ru-RU"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/>' +
    "</w:pPr></w:pPrDefault></w:docDefaults>" +
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>' +
    '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/>' +
    '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>' +
    '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>' +
    '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/>' +
    `<w:tblPr>${borders}</w:tblPr></w:style></w:styles>`;
  const contentTypes = XML_HEAD +
    `<Types xmlns="${NS_CT}">` +
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
    '<Default Extension="xml" ContentType="application/xml"/>' +
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>' +
    "</Types>";
  const rootRels = XML_HEAD +
    `<Relationships xmlns="${NS_PKG_REL}"><Relationship Id="rId1" Type="${REL_DOC}" Target="word/document.xml"/></Relationships>`;
  const documentRels = XML_HEAD +
    `<Relationships xmlns="${NS_PKG_REL}"><Relationship Id="rId1" Type="${NS_REL}/styles" Target="styles.xml"/></Relationships>`;
  return makeZip([
    ["[Content_Types].xml", contentTypes],
    ["_rels/.rels", rootRels],
    ["word/document.xml", document],
    ["word/_rels/document.xml.rels", documentRels],
    ["word/styles.xml", styles],
  ]);
}

// Текст абзаца как у python-docx: <w:t>, <w:tab/> → \t, <w:br/> и <w:cr/> → \n.
function runText(run) {
  let s = "";
  for (const c of elements(run)) {
    const name = local(c);
    if (name === "t") s += textOf(c);
    else if (name === "tab" || name === "ptab") s += "\t";
    else if (name === "cr") s += "\n";
    else if (name === "br") s += !c.attrs["w:type"] || c.attrs["w:type"] === "textWrapping" ? "\n" : "";
    else if (name === "noBreakHyphen") s += "-";
  }
  return s;
}

function paragraphText(p) {
  let s = "";
  for (const c of elements(p)) {
    if (local(c) === "r") s += runText(c);
    else if (local(c) === "hyperlink") for (const r of elements(c)) if (local(r) === "r") s += runText(r);
  }
  return s;
}

// Если Яндекс разбил текст на абзацы — склеиваем их через "\n".
const cellText = (tc) => elements(tc).filter((c) => local(c) === "p").map(paragraphText).join("\n");

function rowCells(tr) {
  const cells = [];
  for (const tc of findAll(tr, "tc")) {
    const span = Number(child(child(tc, "tcPr") || { children: [] }, "gridSpan")?.attrs["w:val"] || 1);
    for (let i = 0; i < span; i++) cells.push(tc);
  }
  return cells;
}

// Строки переведённого Word: [{position, number_raw, number, text, mixed}].
export async function readDocxRows(bytes) {
  let files;
  try {
    files = await readZip(bytes);
  } catch (exc) {
    throw new TranslatedFileError(`Не удалось открыть Word-файл: ${exc.message}`);
  }
  const documentXml = files.get("word/document.xml");
  if (!documentXml) throw new TranslatedFileError("Не удалось открыть Word-файл: в архиве нет документа Word.");
  const body = findAll(parseXml(xmlText(documentXml)), "body")[0];
  const tables = (body ? findAll(body, "tbl") : []).filter((t) => {
    const grid = child(t, "tblGrid");
    const columns = grid ? elements(grid).filter((c) => local(c) === "gridCol").length : 0;
    return columns >= 2;
  });
  if (!tables.length) throw new TranslatedFileError("В документе не найдена таблица с двумя столбцами «№» и «Текст».");
  const rows = [];
  let position = 0;
  tables.forEach((table, tIndex) => {
    findAll(table, "tr").forEach((tr, rIndex) => {
      const cells = rowCells(tr);
      if (cells.length < 2) return;
      const numberRaw = strip(cellText(cells[0]));
      const [number, mixed] = parseNumber(numberRaw);
      // Строка-шапка первой таблицы («№ | Текст», возможно переведённая).
      if (tIndex === 0 && rIndex === 0 && number === null) return;
      position++;
      rows.push({ position, number_raw: numberRaw, number, text: cellText(cells[1]), mixed });
    });
  });
  return rows;
}

// По расширению: .xlsx или .docx.
export async function readTranslatedRows(filename, bytes) {
  const lower = filename.toLowerCase();
  if (lower.endsWith(".xlsx")) return readXlsxRows(bytes);
  if (lower.endsWith(".docx")) return readDocxRows(bytes);
  throw new TranslatedFileError("Нужен переведённый файл Excel (.xlsx) или Word (.docx).");
}

export { ZipError };
