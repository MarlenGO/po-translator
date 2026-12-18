// Простейший разбор XML для частей .docx / .xlsx (работает и в браузере, и в Node).
// Узел: {name, attrs, children}, текст — строки в children. Префиксы имён сохраняются ("w:t").

const ENTITIES = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'" };

function decodeEntities(s) {
  return s.replace(/&(#x[0-9a-fA-F]+|#\d+|lt|gt|amp|quot|apos);/g, (_, e) => {
    if (e[0] !== "#") return ENTITIES[e];
    return String.fromCodePoint(e[1] === "x" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10));
  });
}

export function parseXml(text) {
  text = text.replace(/\r\n?/g, "\n");  // как любой XML-парсер
  const root = { name: "#root", attrs: {}, children: [] };
  const stack = [root];
  const re = /<!--[\s\S]*?-->|<!\[CDATA\[([\s\S]*?)\]\]>|<\?[\s\S]*?\?>|<!DOCTYPE[^>]*>|<(\/?)([^\s/>]+)((?:\s+[^\s=/>]+\s*=\s*(?:"[^"]*"|'[^']*'))*)\s*(\/?)>|([^<]+)/g;
  let m;
  while ((m = re.exec(text))) {
    const top = stack[stack.length - 1];
    if (m[1] !== undefined) top.children.push(m[1]);
    else if (m[6] !== undefined) top.children.push(decodeEntities(m[6]));
    else if (m[3] !== undefined) {
      if (m[2]) {
        if (stack.length > 1) stack.pop();
        continue;
      }
      const attrs = {};
      for (const a of m[4].matchAll(/([^\s=]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g)) {
        attrs[a[1]] = decodeEntities(a[2] ?? a[3]);
      }
      const node = { name: m[3], attrs, children: [] };
      top.children.push(node);
      if (!m[5]) stack.push(node);
    }
  }
  return root;
}

// Имя без префикса пространства имён: "w:t" → "t".
export const local = (node) => node.name.slice(node.name.indexOf(":") + 1);

export const elements = (node) => node.children.filter((c) => typeof c !== "string");

export function child(node, name) {
  return elements(node).find((c) => local(c) === name) || null;
}

// Все потомки с данным именем; внутрь найденных не заходим.
export function findAll(node, name, out = []) {
  for (const c of elements(node)) {
    if (local(c) === name) out.push(c);
    else findAll(c, name, out);
  }
  return out;
}

export function textOf(node) {
  return node.children.map((c) => (typeof c === "string" ? c : textOf(c))).join("");
}

// Символы, недопустимые в XML 1.0, выбрасываем — иначе Word/Excel не откроют файл.
export function escapeXml(s) {
  return String(s)
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]/g, "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
