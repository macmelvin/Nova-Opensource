/* Calendar tab. Event text can come from other people's invitations, so it is only ever
   inserted with textContent. Every change is shown in full and confirmed before it happens. */
let calCanChange = false;
let calClashes = new Set();

const calCall = async (operation, body = {}) =>
  (await send("POST", `/api/cal/${operation}`, body)).json();

function dayName(date) {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}
const timeText = (e) => (e.all_day ? "All day" : `${e.start.slice(11)}–${e.end.slice(11)}`);

function eventRow(event, { actions = true, withDate = false } = {}) {
  const row = node("li", "brief-item");
  const body = node("div", "task-body");
  body.append(node("div", "task-title", event.title));
  body.append(node("div", "task-meta", [withDate ? dayName(event.start.slice(0, 10)) : "", timeText(event),
    event.location, event.calendar, event.guests ? "has guests" : ""].filter(Boolean).join(" · ")));
  if (calClashes.has(event.id)) body.append(node("div", "warn", "Clashes with another event"));
  if (actions && event.notes) {
    const more = node("details");
    more.append(node("summary", "task-meta", "Details"), node("div", "task-meta notes", event.notes));
    body.append(more);
  }
  row.append(body);
  if (actions && calCanChange && event.editable && !event.guests && !event.all_day) {
    row.append(button("Edit", () => openEventDialog(event)), button("Cancel event", () =>
      reviewChange({ action: "cancel", id: event.id, original_start: event.start }).catch((err) => showError(err.message))));
  }
  return row;
}

function eventCard(title, events, none, options) {
  const card = node("section", "brief-card");
  card.append(node("h2", "", title));
  if (!events.length) card.append(node("p", "task-meta", none));
  else {
    const list = node("ul");
    list.append(...events.map((e) => eventRow(e, options)));
    card.append(list);
  }
  return card;
}

function sourceChip(el, synthetic, canChange) {
  el.textContent = synthetic ? "DEMO ONLY" : canChange ? "CONNECTED" : "READ-ONLY";
  el.className = synthetic || !canChange ? "demo-badge" : "chip ok";
}

async function loadCalendar() {
  let data;
  try { data = await calCall("agenda"); }
  catch (err) {
    $("cal-ready").hidden = true;
    $("cal-list").replaceChildren(node("p", "empty", err.message));
    return;
  }
  $("cal-ready").hidden = false;
  calCanChange = data.can_change;
  calClashes = new Set(data.conflicts.flatMap((c) => c.ids));
  sourceChip($("cal-source"), data.synthetic, data.can_change);
  $("cal-note").textContent = data.synthetic ? "Made-up events. Your real calendar is not connected." : `${data.source} · Singapore time`;
  $("cal-new").hidden = !data.can_change;
  const cards = [];
  if (data.conflicts.length) {
    const card = node("section", "brief-card overdue");
    card.append(node("h2", "", `Clashes (${data.conflicts.length})`),
      ...data.conflicts.map((c) => node("p", "", `${dayName(c.when.slice(0, 10))} ${c.when.slice(11)}: “${c.a}” and “${c.b}” overlap.`)));
    cards.push(card);
  }
  cards.push(eventCard(`Today (${data.today.length})`, data.today, "Nothing in your calendar today."));
  const days = [...new Set(data.upcoming.map((e) => e.start.slice(0, 10)))];
  cards.push(...days.map((day) => eventCard(dayName(day), data.upcoming.filter((e) => e.start.startsWith(day)), "")));
  if (!days.length) cards.push(eventCard("Next 14 days", [], "Nothing coming up."));
  $("cal-list").replaceChildren(...cards);
}

// Google tasks (read-only). Shown only once Google Tasks is connected in Setup; failures show nothing here.
async function googleTasksCard(today, within = null) {
  let data;
  try { data = await (await api("/api/gtasks/tasks")).json(); }
  catch (err) {
    if (/not connected/i.test(err.message)) return null;  // never set up: show nothing
    const card = node("section", "brief-card overdue");
    card.append(node("h2", "", "Google Tasks"), node("p", "task-meta", `Could not read your Google tasks. ${err.message}`));
    return card;
  }
  const tomorrow = new Date(Date.now() + 86400000).toLocaleDateString("sv-SE");
  if (within !== null) {  // Today: what is overdue, due today, or due in the next `within` days
    const last = new Date(Date.now() + within * 86400000).toLocaleDateString("sv-SE");
    data.tasks = data.tasks.filter((t) => t.due && t.due <= last);
  }
  const card = node("section", "brief-card");
  card.append(node("h2", "", `Google Tasks (${data.tasks.length})`));
  if (!data.tasks.length) card.append(node("p", "task-meta", within !== null ? "No Google tasks due today or tomorrow." : "No open Google tasks in the next 14 days."));
  const list = node("ul");
  for (const task of data.tasks) {
    const row = node("li", "brief-item"), body = node("div", "task-body");
    const when = !task.due ? "No date" : task.due < today ? `Overdue · ${dayName(task.due)}` : task.due === today ? "Today" : task.due === tomorrow ? "Tomorrow" : dayName(task.due);
    body.append(node("div", "task-title", task.title), node("div", "task-meta", [when, task.list].filter(Boolean).join(" · ")));
    if (task.due && task.due < today) body.append(node("div", "warn", "Overdue"));
    row.append(body); list.append(row);
  }
  card.append(list, button("Open Google Tasks", () => showView("gtasks")));
  return card;
}

const toInput = (value) => value.replace(" ", "T");
const fromInput = (value) => value.replace("T", " ").slice(0, 16);
let editingEvent = null;

// `suggested` fills in a new event; it is still reviewed and confirmed like any other.
function openEventDialog(event, suggested = null) {
  editingEvent = event;
  $("ev-heading").textContent = event ? "Edit event" : "New event";
  const from = event || suggested;
  const tomorrow = new Date(Date.now() + 86400000).toLocaleDateString("sv-SE");
  $("ev-title").value = from?.title || "";
  $("ev-start").value = from ? toInput(from.start) : `${tomorrow}T09:00`;
  $("ev-end").value = from ? toInput(from.end) : `${tomorrow}T10:00`;
  $("ev-location").value = event?.location || "";
  $("ev-notes").value = event?.notes || "";
  $("ev-error").textContent = "";
  $("cal-dialog").showModal();
}

// Asks the server what exactly would happen, then shows it for confirmation.
async function reviewChange(change) {
  const preview = await calCall("approve", { change });
  const { action, event } = preview.change;
  const old = preview.original;
  $("cc-heading").textContent = { create: "Add this event?", update: "Save these changes?", cancel: "Cancel this event?" }[action];
  const lines = [];
  const describe = (e) => `${e.title}\n${dayName(e.start.slice(0, 10))} ${e.start.slice(11)} to ${dayName(e.end.slice(0, 10))} ${e.end.slice(11)}`
    + (e.location ? `\nAt: ${e.location}` : "") + (e.notes ? `\n${e.notes}` : "");
  if (old) lines.push(action === "cancel" ? describe(old) : `Now:\n${describe(old)}`);
  if (event) lines.push(old ? `Changes to:\n${describe(event)}` : describe(event));
  $("cc-text").textContent = lines.join("\n\n");
  $("cc-warnings").textContent = preview.warnings.join(" ");
  $("cc-demo").textContent = preview.synthetic ? "Demo: your real calendar will not change." : "";
  const go = $("cc-apply");
  go.disabled = false;
  go.textContent = { create: "Add event", update: "Save changes", cancel: "Cancel event" }[action];
  go.onclick = async () => {
    go.disabled = true;
    try { await calCall("apply", { change: preview.change, approval: preview.approval }); showError(""); }
    catch (err) { showError(err.message); }
    $("cal-confirm").close();
    $("cal-results").replaceChildren();
    await loadCalendar();
  };
  $("cal-confirm").showModal();
}

$("cal-new").onclick = () => openEventDialog(null);
$("ev-cancel").onclick = () => $("cal-dialog").close();
$("cc-back").onclick = () => $("cal-confirm").close();
$("ev-form").onsubmit = async (event) => {
  event.preventDefault();
  const change = {
    action: editingEvent ? "update" : "create",
    event: { title: $("ev-title").value, start: fromInput($("ev-start").value), end: fromInput($("ev-end").value),
      location: $("ev-location").value, notes: $("ev-notes").value },
  };
  if (editingEvent) Object.assign(change, { id: editingEvent.id, original_start: editingEvent.start });
  try { await reviewChange(change); $("cal-dialog").close(); }
  catch (err) { $("ev-error").textContent = err.message; }
};
$("cal-search-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("cal-search"), async () => {
    const query = $("cal-query").value.trim();
    if (!query) return $("cal-results").replaceChildren();
    const { results } = await calCall("search", { query });
    $("cal-results").replaceChildren(eventCard(`Search results (${results.length})`, results,
      "No events match.", { withDate: true }));
  });
};
$("tab-calendar").onclick = () => showView("calendar");
