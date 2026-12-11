// Run: node tests/markdown_test.js  (uses a tiny stand-in for the browser DOM)
const assert = require("assert");
const fs = require("fs");
const path = require("path");

class Node {
  constructor(tag, text) { this.tag = tag; this.text = text; this.children = []; }
  append(...kids) { this.children.push(...kids); }
  replaceChildren(...kids) { this.children = kids; }
}
globalThis.document = {
  createElement: (tag) => new Node(tag),
  createTextNode: (text) => new Node("#text", text),
};
// Fail loudly if the renderer ever tries to parse HTML.
Object.defineProperty(Node.prototype, "innerHTML", { set() { throw new Error("innerHTML used"); } });
eval(fs.readFileSync(path.join(__dirname, "../nova/static/markdown.js"), "utf8"));

const show = (n) => n.tag === "#text" ? n.text : `<${n.tag}>${n.children.map(show).join("")}</${n.tag}>`;
const render = (md) => { const root = new Node("root"); renderMarkdown(root, md); return root.children.map(show).join(""); };
const walk = (n, out = []) => { out.push(n); n.children.forEach((c) => walk(c, out)); return out; };

const cases = [
  ["# Title", "<h1>Title</h1>"],
  ["### Small **bold**", "<h3>Small <strong>bold</strong></h3>"],
  ["a **b** and *c* and `d*e*`", "<p>a <strong>b</strong> and <em>c</em> and <code>d*e*</code></p>"],
  ["- one\n- two", "<ul><li>one</li><li>two</li></ul>"],
  ["1. one\n\n2. two", "<ol><li>one</li><li>two</li></ol>"],
  ["- a\n    - b\n- c", "<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>"],
  ["```py\nx = '<b>'\n**no**\n```", "<pre><code>x = '<b>'\n**no**</code></pre>"],
  ["| A | B |\n|---|---|\n| 1 | **2** |",
    "<div><table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td><strong>2</strong></td></tr></tbody></table></div>"],
  ["2 * 3 * 4 and my_file_name", "<p>2 * 3 * 4 and my_file_name</p>"],
  ["```\nunclosed", "<pre><code>unclosed</code></pre>"],
];
for (const [input, expected] of cases) assert.strictEqual(render(input), expected, input);

// Hostile input stays text: only known elements are created, and no unsafe links.
const hostile = '<script>alert(1)</script>\n<img src=x onerror=alert(1)>\n[x](javascript:alert(1))\n[y](data:text/html,z)\n# <iframe src=//evil>';
const root = new Node("root");
renderMarkdown(root, hostile);
const allowed = new Set(["root", "#text", "p", "br", "h1"]);
for (const n of walk(root)) assert(allowed.has(n.tag), "unexpected element " + n.tag);

renderMarkdown(root, "[ok](https://example.com)");
const link = walk(root).find((n) => n.tag === "a");
assert.strictEqual(link.href, "https://example.com");
assert.strictEqual(link.rel, "noopener noreferrer");

// Pathological input must finish quickly.
const start = Date.now();
render("*".repeat(3000) + "[".repeat(3000) + "\n" + "> ".repeat(500));
assert(Date.now() - start < 2000, "renderer too slow");

console.log(`markdown: ${cases.length} formatting cases and safety checks passed`);
