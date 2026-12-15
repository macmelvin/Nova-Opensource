/* AI Brain tab, and the sources shown under answers (documents or web).
   Sources come from the index or the search service, never from the model. */
function showSources(answer, sources) {
  answer.nextElementSibling?.classList.contains("sources") && answer.nextElementSibling.remove();
  if (!sources?.length) return;
  const box = node("details", "sources");
  box.open = true;
  const web = Boolean(sources[0].url);
  const wiki = web && sources.every((s) => /^https:\/\/[a-z]+\.wikipedia\.org\//.test(s.url));
  const space = !web && sources[0].workspace;
  box.append(node("summary", "", wiki ? "Wikipedia sources" : web ? "Web sources"
    : space ? `Sources from your ${space} workspace` : "Sources from your documents"));
  if (!web && sources.every((s) => s.cited === false)) {
    box.append(node("div", "warn", "The answer doesn't say which passage it used. Check it against these."));
  }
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
      name = node("div", "source-name", [`[${s.n}] ${s.note ? "Note: " : ""}${s.file}`, s.ref, s.heading,
        `changed ${s.modified}`, s.cited ? "cited" : s.cited === false ? "not cited" : ""].filter(Boolean).join(" · "));
      name.title = s.path;
    }
    item.append(name, node("div", "source-text", s.excerpt));
    box.append(item);
  }
  answer.after(box);
}

const ORIGINS = {
  briefing: "From your tasks, no AI used", mail: "From your inbox, read-only, no AI used",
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

const workspace = () => $("brain-workspace").value;
const brainCall = async (operation, body = {}) =>
  (await send("POST", `/api/brain/${operation}`, { workspace: workspace(), ...body })).json();
let workspaceList = [{ id: "personal", name: "Personal" }];

// Both pickers always show the same list; each keeps its own choice.
async function loadWorkspaces() {
  workspaceList = (await brainCall("workspaces")).workspaces;
  for (const id of ["brain-workspace", "chat-workspace"]) {
    const chosen = $(id).value;
    $(id).replaceChildren(...workspaceList.map((w) => {
      const option = node("option", "", w.kind === "client" ? `Client: ${w.name}` : w.name);
      option.value = w.id;
      return option;
    }));
    if (workspaceList.some((w) => w.id === chosen)) $(id).value = chosen;
  }
}

async function loadBrain() {
  drawBrainMap().catch((err) => $("brain-map").replaceChildren(node("p", "task-meta", `The map could not load: ${err.message}`)));  // never blocks the folder list
  await loadWorkspaces();
  await loadFolders();
}

// The folder list. Right after NOVA starts the index is still being built, and then the status has no folders in it yet:
// say so and ask again, never show "no folders" (that would look as if your folders were gone).
async function loadFolders() {
  const shown = workspace();
  const status = await brainCall("status");
  if (shown !== workspace()) return; // you switched while it loaded
  if (status.indexing) {
    $("brain-summary").textContent = "Reading your documents…";
    setTimeout(() => { if (shown === workspace()) loadFolders().catch((err) => showError(err.message)); }, 4000);
    return;
  }
  $("brain-manage").open = !status.folders.length;  // once a folder is added, the folder controls tuck away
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
      await brainCall("remove", { workspace: shown, id: folder.id });
    });
    row.append(body, remove);
    list.append(row);
  }
  $("brain-folders").replaceChildren(status.folders.length ? list
    : node("p", "empty", "No folders in this workspace. Add one above and NOVA can answer questions from it."));
  $("brain-skipped").hidden = !status.skipped.length;
  $("brain-skipped").replaceChildren(node("summary", "", `${status.skipped.length} files not indexed`),
    ...status.skipped.map((f) => node("div", "task-meta", `${f.path} — ${f.note}`)));
  await loadNotes();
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
    const into = workspaceList.find((w) => w.id === workspace()).name;
    if (!confirm(`Let NOVA read and index the documents in this folder, in your ${into} workspace?\n\n${path}`)) return;
    $("brain-summary").textContent = "Indexing…";
    await brainCall("folders", { path });
    $("brain-path").value = "";
  });
};
$("brain-choose").onclick = () => brainAction($("brain-choose"), async () => {
  const { path } = await (await send("POST", "/api/brain/choose", {})).json();
  if (path) $("brain-path").value = path;
});
$("brain-refresh").onclick = () => brainAction($("brain-refresh"), async () => {
  $("brain-summary").textContent = "Indexing…";
  await brainCall("refresh");
});
$("brain-search-form").onsubmit = async (event) => {
  event.preventDefault();
  const query = $("brain-query").value.trim();
  if (!query) return;
  showError("");
  try {
    const { results } = await brainCall("search", { query });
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
  $("chat-workspace").value = workspace();
  showView("chat");
  if (query) $("input").value = query;
  $("input").focus();
};
$("tab-brain").onclick = () => showView("brain");
$("brain-workspace").onchange = () => {
  $("brain-results").replaceChildren();
  $("brain-query").value = "";
  $("note-list").replaceChildren();
  $("note-open").replaceChildren();
  loadBrain().catch((err) => showError(err.message));
};
$("client-new").onclick = () => { $("client-form").hidden = !$("client-form").hidden; $("client-name").focus(); };
$("client-form").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const made = await brainCall("client", { name: $("client-name").value });
    $("client-name").value = "";
    $("client-form").hidden = true;
    await loadWorkspaces();
    $("brain-workspace").value = made.id;
    $("brain-workspace").onchange();
  } catch (err) { showError(err.message); }
};
loadWorkspaces().catch(() => {});

/* ---------- web search ---------- */
// Nothing is sent until the user presses Search, and only the text in this box is sent.
function confirmSearch(message, web) {
  document.querySelector(".search-card")?.remove();
  // You ticked "Search the web" and pressed Enter: that is the approval, so it searches at once. NOVA shows what it sent.
  // The card stays only when NOVA suggested a search you did not ask for.
  if ($("use-web").checked && !controller) {
    const note = card(`Searched ${web.provider} for “${web.query}”`);
    note.classList.add("search-note");
    if (web.warning) note.append(node("p", "warn", web.warning));  // a heads-up only: you ticked the box, so it is not held back
    return ask(message, web.query);
  }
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
