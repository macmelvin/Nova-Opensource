/* Automation Studio. Everything shown here is inserted with textContent. */
const autoCall = async (operation, body = {}) =>
  (await send("POST", `/api/auto/${operation}`, body)).json();
let editing = ""; // id of the automation being edited, "" for a new one
let openResult = ""; // id whose results are shown

async function loadStudio() {
  let data;
  try { data = await autoCall("overview"); }
  catch (err) {
    $("auto-ready").hidden = true;
    $("auto-list").replaceChildren(node("p", "empty", err.message));
    return;
  }
  $("auto-ready").hidden = false;
  $("auto-templates").replaceChildren(...data.templates.map((t) =>
    waButton(t.name, async () => { await autoCall("template", { template: t.id }); await loadStudio(); })));
  $("auto-list").replaceChildren(...(data.workflows.length ? data.workflows.map(workflowCard)
    : [node("p", "empty", "No automations yet. Describe one above, or start from a template.")]));
  const history = node("section", "brief-card");
  history.append(node("h2", "", "Run history"));
  if (!data.runs.length) history.append(node("p", "task-meta", "Nothing has run yet."));
  for (const r of data.runs) {
    history.append(node("p", r.status === "done" ? "task-meta" : "warn",
      [r.time, r.name, r.reason, r.status, r.status === "done" ? `${r.items} items, ${r.new} new` : r.error]
        .filter(Boolean).join(" · ")));
  }
  $("auto-history").replaceChildren(history);
}

function workflowCard(flow) {
  const card = node("section", "brief-card");
  const manual = flow.config.trigger && flow.config.trigger.type === "manual";
  const title = node("h3", "", flow.config.name || "Automation");
  title.append(" ", node("span", `chip ${flow.on ? "ok" : "off"}`, flow.on ? "On" : manual ? "Manual" : "Off"));
  card.append(title);
  for (const line of flow.description) card.append(node("p", "task-meta", line));
  if (flow.next) card.append(node("p", "task-meta", `Next run: ${flow.next}`));
  if (flow.last) card.append(node("p", "task-meta", `Last run: ${flow.last.time} · ${flow.last.status}`));
  if (flow.problem) card.append(node("p", "warn", flow.problem));
  const row = node("div", "row");
  row.append(waButton("Run now", async () => {
    if (flow.on) return runFlow(flow.id, "");
    confirmFlow(await autoCall("review", { id: flow.id }), "Run once?", "Run",
      (approval) => runFlow(flow.id, approval));
  }));
  if (!manual) {
    row.append(waButton(flow.on ? "Turn off" : "Turn on", async () => {
      if (flow.on) { await autoCall("off", { id: flow.id }); return loadStudio(); }
      confirmFlow(await autoCall("review", { id: flow.id }), "Let this run by itself?", "Turn on",
        async (approval) => { await autoCall("on", { id: flow.id, approval }); await loadStudio(); });
    }));
  }
  row.append(
    waButton("Results", async () => showResults(flow.id, flow.config.name)),
    waButton("Edit", async () => openEditor(flow.config, flow.id)),
    waButton("Duplicate", async () => { await autoCall("duplicate", { id: flow.id }); await loadStudio(); }),
    waButton("Delete", async () => confirmFlow(
      { name: flow.config.name, description: ["Its saved results are deleted too. This can't be undone."] },
      "Delete this automation?", "Delete",
      async () => { await autoCall("delete", { id: flow.id }); if (openResult === flow.id) $("auto-result").replaceChildren(); await loadStudio(); })),
  );
  card.append(row);
  return card;
}

function confirmFlow(preview, heading, label, action) {
  $("ac-heading").textContent = heading;
  $("ac-name").textContent = preview.name;
  $("ac-lines").textContent = preview.description.join("\n");
  const go = $("ac-go");
  go.textContent = label;
  go.disabled = false;
  go.onclick = () => {
    go.disabled = true;
    $("auto-confirm").close();
    waRun(go, () => action(preview.approval));
  };
  $("auto-confirm").showModal();
}

async function runFlow(id, approval) {
  $("auto-result").replaceChildren(node("p", "task-meta", "Running… Qwen can take a minute."));
  try {
    const run = await autoCall("run", { id, approval });
    if (run.status === "done") await showResults(id);
    else $("auto-result").replaceChildren(node("p", "warn", `It didn't finish: ${run.error}`));
  } catch (err) { $("auto-result").replaceChildren(); throw err; }
  await loadStudio();
}

async function showResults(id, name) {
  openResult = id;
  const { output } = await autoCall("view", { id });
  const card = node("section", "brief-card");
  card.append(node("h2", "", name ? `Results · ${name}` : "Results"));
  if (!output) card.append(node("p", "task-meta", "It hasn't produced anything yet."));
  else {
    card.append(node("p", "task-meta",
      `${output.generated} · ${output.sections.map((s) => `${s.name}: ${s.count}`).join(" · ")}`));
    if (output.summary) {
      card.append(node("p", "task-meta", "Written by Qwen. Check anything important against the items below."),
        node("pre", "mcp-args", output.summary));
    }
    for (const t of output.totals) {
      card.append(node("p", "", `${t.group}: ${t.count}${t.sum === undefined ? "" : ` · ${t.sum_of} ${t.sum}`}`));
    }
    for (const s of output.suggestions) {
      const line = node("div", "mcp-tool");
      const text = node("div", "task-body");
      text.append(node("div", "task-title", s.title), node("div", "task-meta", "Suggested task"));
      line.append(text,
        waButton("Add as task", async () => openTaskDialog({ title: s.title }, {})),
        waButton("Dismiss", async () => { await autoCall("dismiss", { id, key: s.key }); await showResults(id, name); }));
      card.append(line);
    }
    for (const r of output.rows) {
      const line = node("div", "mcp-tool");
      const text = node("div", "task-body");
      const extra = r.extracted ? Object.entries(r.extracted).map(([k, v]) => `${k}: ${v || "—"}`).join(" · ") : "";
      text.append(node("div", "task-title", r.title),
        node("div", "task-meta", [r.label, extra, r.detail.slice(0, 160)].filter(Boolean).join(" · ")));
      if (r.fields.warning) text.append(node("div", "warn", `Warning: ${r.fields.warning}.`));
      line.append(text);
      if (output.type === "tracker" && r.change) line.append(node("span", "chip demo", r.change));
      card.append(line);
    }
  }
  if (output) {
    // Saved only after you pick a workspace and approve the report.
    const row = node("div", "row wrap");
    const into = node("select");
    into.setAttribute("aria-label", "Workspace to save these results in");
    for (const w of workspaceList) {
      const option = node("option", "", w.kind === "client" ? `Client: ${w.name}` : w.name);
      option.value = w.id;
      into.append(option);
    }
    row.append(into, waButton("Save to workspace…", async () =>
      confirmNote(await noteCall("fromresult", { workspace: into.value, workflow: id }))));
    card.append(row);
  }
  $("auto-result").replaceChildren(card);
  card.scrollIntoView({ block: "nearest" });
}

function openEditor(config, id, notes = []) {
  editing = id;
  $("ae-heading").textContent = id ? "Edit automation" : "New automation";
  $("ae-name").value = config.name || "";
  const trigger = config.trigger || { type: "manual" };
  $("ae-trigger").value = trigger.type === "event" ? `event:${trigger.event}` : trigger.type;
  $("ae-time").value = trigger.time || "09:00";
  $("ae-minutes").value = trigger.minutes || 60;
  const days = trigger.days || [0, 1, 2, 3, 4, 5, 6];
  for (const box of $("ae-days").querySelectorAll("input")) box.checked = days.includes(Number(box.value));
  $("ae-catchup").value = config.catch_up || "once";
  const rest = { sources: config.sources, ai: config.ai, output: config.output, notify: config.notify };
  $("ae-json").value = JSON.stringify(rest, null, 2);
  $("ae-notes").textContent = notes.join(" ");
  $("ae-preview").textContent = "";
  showTriggerFields();
  $("auto-editor").showModal();
}

function showTriggerFields() {
  const type = $("ae-trigger").value;
  $("ae-daily").hidden = type !== "daily";
  $("ae-interval").hidden = type !== "interval";
  $("ae-catch").hidden = type !== "daily" && type !== "interval";
}

function editorConfig() {
  let rest;
  try { rest = JSON.parse($("ae-json").value); }
  catch { throw new Error("The details aren't valid JSON. Check commas, quotes and brackets."); }
  const type = $("ae-trigger").value;
  const trigger = type === "daily"
    ? { type, time: $("ae-time").value, days: [...$("ae-days").querySelectorAll("input:checked")].map((b) => Number(b.value)) }
    : type === "interval" ? { type, minutes: Number($("ae-minutes").value) }
      : type.startsWith("event:") ? { type: "event", event: type.slice(6) } : { type };
  return { ...rest, name: $("ae-name").value, trigger, catch_up: $("ae-catchup").value };
}

// Errors are shown inside the dialog, where they can be seen.
async function inEditor(action) {
  try { await action(); }
  catch (err) { $("ae-preview").textContent = err.message; }
}

$("ae-trigger").onchange = showTriggerFields;
$("ae-cancel").onclick = () => $("auto-editor").close();
$("ae-check").onclick = () => inEditor(async () => {
  const result = await autoCall("check", { config: editorConfig() });
  $("ae-preview").textContent = result.description.join("\n");
});
$("ae-save").onclick = () => inEditor(async () => {
  await autoCall("save", { id: editing, config: editorConfig() });
  $("auto-editor").close();
  await loadStudio();
});
$("ac-cancel").onclick = () => $("auto-confirm").close();
$("auto-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("auto-create"), async () => {
    const text = $("auto-text").value.trim();
    if (!text) return;
    $("auto-result").replaceChildren(node("p", "task-meta", "Qwen is setting it up…"));
    try {
      const draft = await autoCall("draft", { text });
      $("auto-result").replaceChildren();
      openEditor(draft.config, "", ["Check this before saving.", ...draft.notes]);
      $("ae-preview").textContent = draft.description.join("\n");
    } catch (err) { $("auto-result").replaceChildren(); throw err; }
  });
};
$("tab-auto").onclick = () => showView("auto");
