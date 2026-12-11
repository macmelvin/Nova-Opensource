/* AI Brain tab, and the sources shown under answers (documents or web).
   Sources come from the index or the search service, never from the model. */
function showSources(answer, sources) {
  answer.nextElementSibling?.classList.contains("sources") && answer.nextElementSibling.remove();
  if (!sources?.length) return;
  const box = node("details", "sources");
  box.open = true;
  const web = Boolean(sources[0].url);
  const wiki = web && sources.every((s) => /^https:\/\/[a-z]+\.wikipedia\.org\//.test(s.url));
  box.append(node("summary", "", wiki ? "Wikipedia sources" : web ? "Web sources" : "Sources from your documents"));
  for (const s of sources) {
    const item = node("div", "source");
    let name;
    if (web) {
      name = node("div", "source-name", `[${s.n}] `);
      const link = node("a", "", s.title);
      if (/^https?:\/\//i.test(s.url)) link.href = s.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      name.append(link, ` · ${new URL(s.url).hostname}`, s.date ? ` · ${s.date_label} ${s.date}` : " · no date given");
    } else {
      name = node("div", "source-name", `[${s.n}] ${s.file} · ${s.ref} · changed ${s.modified}`);
      name.title = s.path;
    }
    item.append(name, node("div", "source-text", s.excerpt));
    box.append(item);
  }
  answer.after(box);
}

const ORIGINS = {
  briefing: "From your tasks, no AI used",
  web: "From the web", wikipedia: "From Wikipedia (encyclopaedia)", documents: "From your documents",
  memory: "Qwen's own knowledge + your saved memory", model: "Qwen's own knowledge, not checked online",
};
function setOrigin(el, origin) { el.dataset.origin = ORIGINS[origin] || ORIGINS.model; }

// A number like [9] with no matching source would look like a citation that doesn't exist.
function dropUnknownCitations(el, count) {
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let text; (text = walker.nextNode());) {
    text.textContent = text.textContent.replace(/\[(\d+)\]/g, (all, n) => (n >= 1 && n <= count ? all : ""));
  }
}

// Answers built from documents or web pages get no clickable links: a file could plant a harmful one.
function defuseLinks(el) {
  for (const link of el.querySelectorAll("a")) {
    link.replaceWith(`${link.textContent} (${link.getAttribute("href")})`);
  }
}

async function loadBrain() {
  const status = await (await api("/api/brain")).json();
  $("brain-summary").textContent = status.folders.length
    ? `${status.files} files · ${status.passages} passages indexed`
    : "No folders approved yet.";
  const list = node("ul");
  for (const folder of status.folders) {
    const row = node("li", "task");
    const body = node("div", "task-body");
    body.append(node("div", "task-title", folder.path),
      node("div", "task-meta", folder.missing ? "Folder not found: nothing from it is used" : `${folder.files} files`));
    const remove = node("button", "", "Remove");
    remove.type = "button";
    remove.onclick = () => brainAction(remove, async () => {
      if (!confirm(`Stop using this folder? Its index is erased; your files are not touched.\n\n${folder.path}`)) return;
      await api(`/api/brain/${folder.id}`, { method: "DELETE" });
    });
    row.append(body, remove);
    list.append(row);
  }
  $("brain-folders").replaceChildren(status.folders.length ? list
    : node("p", "empty", "No folders yet. Add one above and NOVA can answer questions from your documents."));
  $("brain-skipped").hidden = !status.skipped.length;
  $("brain-skipped").replaceChildren(node("summary", "", `${status.skipped.length} files not indexed`),
    ...status.skipped.map((f) => node("div", "task-meta", `${f.path} — ${f.note}`)));
}

async function brainAction(button, work) {
  button.disabled = true;
  showError("");
  try { await work(); } catch (err) { showError(err.message); }
  button.disabled = false;
  await loadBrain().catch((err) => showError(err.message));
}

$("brain-add-form").onsubmit = (event) => {
  event.preventDefault();
  const path = $("brain-path").value.trim();
  if (!path) return;
  brainAction($("brain-add"), async () => {
    if (!confirm(`Let NOVA read and index the documents in this folder?\n\n${path}`)) return;
    $("brain-summary").textContent = "Indexing…";
    await send("POST", "/api/brain/folders", { path });
    $("brain-path").value = "";
  });
};
$("brain-choose").onclick = () => brainAction($("brain-choose"), async () => {
  const { path } = await (await send("POST", "/api/brain/choose", {})).json();
  if (path) $("brain-path").value = path;
});
$("brain-refresh").onclick = () => brainAction($("brain-refresh"), async () => {
  $("brain-summary").textContent = "Indexing…";
  await send("POST", "/api/brain/refresh", {});
});
$("brain-search-form").onsubmit = async (event) => {
  event.preventDefault();
  const query = $("brain-query").value.trim();
  if (!query) return;
  showError("");
  try {
    const { folders } = await (await api("/api/brain")).json();
    if (!folders.length) {
      return $("brain-results").replaceChildren(node("div", "task-meta", "Add a folder above first, then search it."));
    }
    const { results } = await (await send("POST", "/api/brain/search", { query })).json();
    $("brain-results").replaceChildren(...(results.length ? results.map((r) => {
      const item = node("div", "source");
      item.append(node("div", "source-name", `${r.file} · ${r.ref} · changed ${r.modified}`),
        node("div", "source-text", r.excerpt));
      item.title = r.path;
      return item;
    }) : [node("div", "task-meta", "Nothing found.")]));
  } catch (err) { showError(err.message); }
};
$("brain-ask").onclick = () => {
  const query = $("brain-query").value.trim();
  $("use-brain").checked = true;
  $("use-web").checked = false;
  showView("chat");
  if (query) $("input").value = query;
  $("input").focus();
};
$("tab-brain").onclick = () => showView("brain");

/* ---------- web search ---------- */
// Nothing is sent until the user presses Search, and only the text in this box is sent.
function confirmSearch(message, web) {
  document.querySelector(".search-card")?.remove();
  const el = card(`Search ${web.provider}? Only this text will be sent:`);
  el.classList.add("search-card");
  const box = node("input");
  box.value = web.query;
  box.maxLength = 300;
  box.setAttribute("aria-label", "Search query");
  el.append(box);
  if (web.warning) el.append(node("p", "warn", web.warning));
  const row = node("div", "row");
  const go = button("Search", () => {
    const query = box.value.trim();
    if (!query || controller) return;
    el.replaceChildren(node("p", "", `Searched ${web.provider} for “${query}”`));
    el.classList.remove("search-card");
    ask(message, query);
  });
  box.onkeydown = (event) => { if (event.key === "Enter" && !event.isComposing) go.click(); };
  row.append(go, button("Cancel", () => el.remove()));
  el.append(row);
  el.scrollIntoView({ block: "end" });
}
api("/api/web").then((r) => r.json()).then((w) => {
  $("web-label").textContent = w.name === "wikipedia" ? "Search Wikipedia (encyclopaedia)" : "Search the web";
  $("use-web").disabled = !w.name;
}).catch(() => {});
$("use-web").onchange = () => { if ($("use-web").checked) $("use-brain").checked = false; };
$("use-brain").onchange = () => { if ($("use-brain").checked) $("use-web").checked = false; };
