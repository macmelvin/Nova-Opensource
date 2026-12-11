/* Small Markdown renderer. It only ever creates a fixed set of elements and puts text in
   with text nodes, so HTML or scripts in a reply are shown as text and never run. */
(() => {
"use strict";

const INLINE = /(`+)([\s\S]*?[^`])\1(?!`)|\*\*([\s\S]+?)\*\*|__([\s\S]+?)__|\*([^\s*](?:[^*]*[^\s*])?)\*|\b_([^_\n]+)_\b|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/;
const LIST = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const FENCE = /^\s*(```|~~~)/;
const HEADING = /^(#{1,6})\s+(.*)$/;
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/;
const TABLE_DIVIDER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function el(tag, ...children) {
  const node = document.createElement(tag);
  node.append(...children);
  return node;
}

function inline(text, depth = 0) {
  const out = [];
  let rest = text;
  while (rest) {
    const m = depth < 5 ? INLINE.exec(rest) : null;
    if (!m) { out.push(document.createTextNode(rest)); break; }
    if (m.index) out.push(document.createTextNode(rest.slice(0, m.index)));
    if (m[1]) out.push(el("code", document.createTextNode(m[2])));
    else if (m[3] || m[4]) out.push(el("strong", ...inline(m[3] || m[4], depth + 1)));
    else if (m[5] || m[6]) out.push(el("em", ...inline(m[5] || m[6], depth + 1)));
    else {
      const link = el("a", ...inline(m[7], depth + 1)); // pattern allows http(s) only
      link.href = m[8];
      link.title = m[8];
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      out.push(link);
    }
    rest = rest.slice(m.index + m[0].length);
  }
  return out;
}

const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const isTable = (lines, i) => lines[i].includes("|") && i + 1 < lines.length
  && lines[i + 1].includes("|") && TABLE_DIVIDER.test(lines[i + 1]);
const startsBlock = (lines, i) => FENCE.test(lines[i]) || HEADING.test(lines[i]) || RULE.test(lines[i])
  || LIST.test(lines[i]) || /^\s*>/.test(lines[i]) || isTable(lines, i);

function blocks(lines, depth = 0) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if (!line.trim()) { i++; continue; }
    if ((m = FENCE.exec(line))) {
      const code = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(m[1]); i++) code.push(lines[i]);
      i++;
      out.push(el("pre", el("code", document.createTextNode(code.join("\n")))));
    } else if ((m = HEADING.exec(line))) {
      out.push(el("h" + m[1].length, ...inline(m[2])));
      i++;
    } else if (RULE.test(line)) {
      out.push(el("hr"));
      i++;
    } else if (isTable(lines, i)) {
      const head = el("tr", ...cells(line).map((c) => el("th", ...inline(c))));
      const body = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) {
        body.push(el("tr", ...cells(lines[i]).map((c) => el("td", ...inline(c)))));
      }
      const wrap = el("div", el("table", el("thead", head), el("tbody", ...body)));
      wrap.className = "table";
      out.push(wrap);
    } else if (/^\s*>/.test(line) && depth < 5) {
      const quoted = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) quoted.push(lines[i].replace(/^\s*>\s?/, ""));
      out.push(el("blockquote", ...blocks(quoted, depth + 1)));
    } else if ((m = LIST.exec(line))) {
      const indent = m[1].length;
      const ordered = /\d/.test(m[2]);
      const list = el(ordered ? "ol" : "ul");
      if (ordered) list.start = parseInt(m[2], 10);
      while (i < lines.length) {
        const item = LIST.exec(lines[i]);
        if (!item || item[1].length !== indent || /\d/.test(item[2]) !== ordered) break;
        const li = el("li", ...inline(item[3]));
        const nested = [];
        for (i++; i < lines.length; i++) {
          if (!lines[i].trim()) {
            // A blank line stays inside the item only if indented content follows.
            if (i + 1 < lines.length && /^\s/.test(lines[i + 1]) && lines[i + 1].trim()) continue;
            break;
          }
          if (lines[i].search(/\S/) <= indent) break;
          nested.push(lines[i]);
        }
        if (nested.length && depth < 5) {
          const cut = Math.min(...nested.map((l) => l.search(/\S/)));
          li.append(...blocks(nested.map((l) => l.slice(cut)), depth + 1));
        }
        list.append(li);
        // Skip blank lines between items of the same list.
        let next = i;
        while (next < lines.length && !lines[next].trim()) next++;
        const following = next < lines.length && LIST.exec(lines[next]);
        if (following && following[1].length === indent) i = next;
      }
      out.push(list);
    } else {
      const paragraph = el("p", ...inline(line.trim()));
      for (i++; i < lines.length && lines[i].trim() && !startsBlock(lines, i); i++) {
        paragraph.append(el("br"), ...inline(lines[i].trim()));
      }
      out.push(paragraph);
    }
  }
  return out;
}

function renderMarkdown(target, text) {
  target.replaceChildren(...blocks(String(text).replace(/\r\n?/g, "\n").split("\n")));
}

globalThis.renderMarkdown = renderMarkdown;
})();
