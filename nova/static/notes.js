/* NOVA's own notes and reports. Nothing is written until you approve the exact text in the
   review dialog; each save adds a version. */
const noteCall = async (operation, body = {}) =>
  (await send("POST", `/api/notes/${operation}`, body)).json();
let noteTarget = null; // { workspace, id } of the note in the editor

async function loadNotes() {
  const shown = workspace();
  let notes;
  try { ({ notes } = await noteCall("list", { workspace: shown })); }
  catch (err) { return $("note-list").replaceChildren(node("p", "task-meta", err.message)); }
  if (shown !== workspace()) return;
  $("note-list").replaceChildren(...(notes.length ? notes.map((n) => {
    const row = node("button", "wa-msg result");
    row.type = "button";
    row.append(node("span", "task-title", n.title),
      node("span", "task-meta", `${n.kind} · version ${n.version} · ${n.updated.slice(0, 16)}`));
    row.onclick = () => openNote(shown, n.id).catch((err) => showError(err.message));
    return row;
  }) : [node("p", "empty", "No notes in this workspace.")]));
}

async function openNote(space, id, version) {
  const note = await noteCall("read", { workspace: space, id, version });
  if (space !== workspace()) return;
  const old = note.version.n !== note.current;
  const box = node("article", "brief-card");
  box.append(node("h3", "", note.version.title),
    node("p", "task-meta", `Version ${note.version.n} of ${note.current} · ${note.version.time.slice(0, 16)} · ${note.version.origin}`),
    node("pre", "mcp-args", note.version.text));
  const row = node("div", "row wrap");
  if (old) {
    row.append(waButton("Restore this version…", async () =>
      confirmNote(await noteCall("restore", { workspace: space, id, version: note.version.n }))));
  } else row.append(button("Edit", () => editNote({ workspace: space, id }, note)));
  row.append(button("Close", () => $("note-open").replaceChildren()));
  const history = node("details");
  history.append(node("summary", "task-meta", `History (${note.history.length})`),
    ...note.history.map((v) => {
      const item = button(`Version ${v.n} · ${v.time.slice(0, 16)} · ${v.origin}`,
        () => openNote(space, id, v.n).catch((err) => showError(err.message)));
      item.className = "history-item";
      return item;
    }));
  box.append(row, history);
  $("note-open").replaceChildren(box);
  box.scrollIntoView({ block: "nearest" });
}

function editNote(target, note) {
  noteTarget = target;
  $("ne-heading").textContent = target.id ? "Edit note" : "New note";
  $("ne-title").value = note?.version.title || "";
  $("ne-text").value = note?.version.text || "";
  $("ne-kind").value = note?.kind || "note";
  $("ne-kind").disabled = Boolean(target.id);
  $("ne-error").textContent = "";
  $("note-editor").showModal();
}

// Shows what will be written, and where. Only the Save button writes it.
function confirmNote(preview) {
  const { change } = preview;
  $("nc-heading").textContent = change.id ? `Save version ${change.base + 1}?` : "Save this new note?";
  $("nc-where").textContent = `${preview.workspace_name} workspace · “${change.title}” · ${change.origin}`
    + (preview.old_title && preview.old_title !== change.title ? ` · was called “${preview.old_title}”` : "");
  $("nc-text").textContent = preview.diff ? `Changes (− removed, + added):\n\n${preview.diff}` : change.text;
  const save = $("nc-save");
  save.disabled = false;
  save.onclick = async () => {
    save.disabled = true;
    try {
      const saved = await noteCall("save", { change, approval: preview.approval });
      $("note-confirm").close();
      $("note-editor").close();
      showError("");
      if (!$("brain-view").hidden && workspace() === change.workspace) {
        await loadNotes();
        await openNote(change.workspace, saved.id);
      }
    } catch (err) {
      $("note-confirm").close();
      if ($("note-editor").open) $("ne-error").textContent = err.message;
      else showError(err.message);
    }
  };
  $("note-confirm").showModal();
}

$("note-new").onclick = () => editNote({ workspace: workspace(), id: "" });
$("ne-cancel").onclick = () => $("note-editor").close();
$("nc-cancel").onclick = () => $("note-confirm").close();
$("ne-review").onclick = async () => {
  try {
    confirmNote(await noteCall("review", {
      ...noteTarget, title: $("ne-title").value, text: $("ne-text").value, kind: $("ne-kind").value }));
    $("ne-error").textContent = "";
  } catch (err) { $("ne-error").textContent = err.message; }
};
