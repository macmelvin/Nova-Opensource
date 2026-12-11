/* AI Brain tab, and the sources shown under answers. Sources come from the index, not the model. */
function showSources(answer, sources) {
  answer.nextElementSibling?.classList.contains("sources") && answer.nextElementSibling.remove();
  if (!sources?.length) return;
  const box = node("details", "sources");
  box.open = true;
  box.append(node("summary", "", "Sources"));
  for (const s of sources) {
    const item = node("div", "source");
    const name = node("div", "source-name", `[${s.n}] ${s.file} · ${s.ref} · changed ${s.modified}`);
    name.title = s.path;
    item.append(name, node("div", "source-text", s.excerpt));
    box.append(item);
  }
  answer.after(box);
}

// Answers built from documents get no clickable links: a file could plant a harmful one.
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
  $("brain-folders").replaceChildren(list);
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
  showView("chat");
  if (query) $("input").value = query;
  $("input").focus();
};
$("tab-brain").onclick = () => showView("brain");
