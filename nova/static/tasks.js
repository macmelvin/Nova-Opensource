/* Tasks view and the add/edit dialog. Shares helpers with app.js; text is never parsed as HTML. */
const TASK_TRIGGER = /^\s*(?:please |pls |can you |could you )?(?:remind me\b(?!\s+(?:of|what|who|where|why|how|which)\b)|(?:add|create|new)(?: a| an)?(?: new)? (?:task|to-?do|reminder)\b|(?:task|todo|to-do)\s*[:：])|^\s*(?:请|麻烦)?(?:帮我)?(?:提醒我|添加(?:一个)?(?:任务|提醒|待办)|新建(?:任务|提醒|待办)|记一个(?:任务|待办)|任务[:：]|待办[:：])/i;
const PRIORITY_ORDER = { urgent: 0, high: 1, normal: 2, low: 3 };
let tasks = [];
let serverNow = "";      // Singapore time from the server, "YYYY-MM-DDTHH:MM"
let editingId = null;
let pending = new Set(); // dialog fields still waiting for an answer
let onSaved = null;

function node(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function dueText(task) {
  if (!task.due_date) return "No date";
  const day = new Date(task.due_date + "T00:00:00Z").toLocaleDateString("en-SG",
    { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", year: "numeric" });
  return task.due_time ? `${day}, ${task.due_time}` : day;
}

function groupOf(task) {
  if (task.status === "done") return "Completed";
  if (!task.due_date) return "No date";
  const today = serverNow.slice(0, 10);
  const overdue = task.due_date < today
    || (task.due_date === today && task.due_time && `${today}T${task.due_time}` <= serverNow);
  return overdue ? "Overdue" : task.due_date === today ? "Today" : "Upcoming";
}

// Refresh whatever is showing tasks after a change.
async function reloadTasks() {
  await loadTasks();
  if (!$("today-view").hidden) await loadToday();
}

async function changeTask(method, path, body) {
  try {
    await send(method, path, body);
    showError("");
  } catch (err) { showError(err.message); }
  await reloadTasks();
}

function smallButton(label, action) {
  const button = node("button", "", label);
  button.type = "button";
  button.onclick = action;
  return button;
}

// Start/pause, done and snooze, used by both Tasks and Today.
function taskActions(task) {
  const path = `/api/tasks/${task.id}`;
  const started = task.status === "in_progress";
  const buttons = [
    smallButton(started ? "Pause" : "Start", () => changeTask("PATCH", path, { status: started ? "open" : "in_progress" })),
    smallButton("Done", () => changeTask("PATCH", path, { status: "done" })),
  ];
  if (task.due_date || task.snoozed_until) {
    const snooze = node("select", "snooze");
    snooze.setAttribute("aria-label", `Snooze the reminder: ${task.title}`);
    const choices = [["", "Snooze…"], ["10m", "10 minutes"], ["1h", "1 hour"], ["3h", "3 hours"], ["tomorrow", "Tomorrow 9am"]];
    if (task.snoozed_until) choices.push(["off", "Cancel snooze"]);
    for (const [value, label] of choices) snooze.add(new Option(label, value));
    snooze.onchange = () => snooze.value && changeTask("POST", `${path}/snooze`, { for: snooze.value });
    buttons.push(snooze);
  }
  return buttons;
}

async function loadTasks() {
  const data = await (await api("/api/tasks")).json();
  tasks = data.tasks;
  serverNow = data.now;
  renderTasks();
}

function taskRow(task) {
  const row = node("li", `task ${task.status}`);
  const box = node("input");
  box.type = "checkbox";
  box.checked = task.status === "done";
  box.setAttribute("aria-label", `${box.checked ? "Reopen" : "Complete"}: ${task.title}`);
  box.onchange = () => changeTask("PATCH", `/api/tasks/${task.id}`, { status: box.checked ? "done" : "open" });
  const body = node("div", "task-body");
  const meta = [dueText(task)];
  if (task.status === "in_progress") meta.push("in progress");
  if (task.repeat) meta.push(`repeats ${task.repeat}`);
  if (task.snoozed_until) meta.push(`snoozed to ${task.snoozed_until.slice(0, 16).replace("T", " ")}`);
  if (task.notes) meta.push(task.notes);
  body.append(node("div", "task-title", task.title), node("div", "task-meta", meta.join(" · ")));
  const edit = node("button", "", "Edit");
  edit.type = "button";
  edit.onclick = () => openTaskDialog(task, { id: task.id });
  const remove = node("button", "", "Delete");
  remove.type = "button";
  remove.onclick = async () => {
    if (!confirm(`Delete the task "${task.title}"? This cannot be undone.`)) return;
    try { await api(`/api/tasks/${task.id}`, { method: "DELETE" }); } catch (err) { showError(err.message); }
    await reloadTasks();
  };
  row.append(box, body);
  if (task.priority !== "normal") row.append(node("span", `pri ${task.priority}`, task.priority));
  const status = node("select", "status");
  status.setAttribute("aria-label", `Status: ${task.title}`);
  for (const [value, label] of [["open", "Pending"], ["in_progress", "In Progress"], ["done", "Completed"]]) status.add(new Option(label, value));
  status.value = task.status;
  status.onchange = () => changeTask("PATCH", `/api/tasks/${task.id}`, { status: status.value });
  row.append(status);
  if (task.status !== "done") row.append(...taskActions(task).filter((el) => !["Done", "Start", "Pause"].includes(el.textContent)));
  row.append(edit, remove);
  return row;
}

const SORTS = {
  deadline: (a, b) => (a.due_date || "9999").localeCompare(b.due_date || "9999")
    || a.due_time.localeCompare(b.due_time) || PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority],
  priority: (a, b) => PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority] || SORTS.deadline(a, b),
  newest: (a, b) => b.created.localeCompare(a.created),
  title: (a, b) => a.title.localeCompare(b.title),
};
const SHOW = {
  all: () => true,
  open: (t) => t.status !== "done",
  pending: (t) => t.status === "open",
  in_progress: (t) => t.status === "in_progress",
  done: (t) => t.status === "done",
};
const PRIORITY_FILTER = {
  any: () => true,
  important: (t) => PRIORITY_ORDER[t.priority] <= 1,
  urgent: (t) => t.priority === "urgent",
};

function renderTasks() {
  const words = $("f-text").value.trim().toLowerCase();
  const shown = tasks.filter((t) => SHOW[$("f-status").value](t) && PRIORITY_FILTER[$("f-priority").value](t)
    && (!words || `${t.title} ${t.notes}`.toLowerCase().includes(words)));
  const order = $("f-sort").value;
  shown.sort(SORTS[order]);
  drawTaskHeader();
  const sections = [];
  const section = (name, members) => {
    if (!members.length) return;
    const list = node("ul");
    list.append(...members.map(taskRow));
    sections.push(node("h2", name === "Overdue" ? "overdue" : "", `${name} (${members.length})`), list);
  };
  if (order === "deadline") {
    for (const name of ["Overdue", "Today", "Upcoming", "No date", "Completed"]) {
      section(name, shown.filter((t) => groupOf(t) === name));
    }
  } else { // completed tasks always come last
    section("Open", shown.filter(SHOW.open));
    section("Completed", shown.filter(SHOW.done));
  }
  if (!sections.length) {
    sections.push(node("div", "empty", tasks.length ? "No tasks match these filters."
      : "No tasks yet. Try: Remind me to call Ali tomorrow at 3pm"));
  }
  $("task-list").replaceChildren(...sections);
  const due = tasks.filter((t) => ["Overdue", "Today"].includes(groupOf(t))).length;
  $("tasks-badge").textContent = due;
  $("tasks-badge").hidden = !due;
  $("tasks-badge").title = `${due} overdue or due today`;
}
for (const id of ["f-status", "f-priority", "f-sort"]) $(id).onchange = renderTasks;
$("f-text").oninput = renderTasks;

const FIELDS = { title: "t-title", due_date: "t-date", due_time: "t-time", priority: "t-priority", repeat: "t-repeat", notes: "t-notes" };

function updateSave() {
  $("t-save").disabled = pending.size > 0;
}

function answered(field) {
  pending.delete(field);
  $("t-questions").querySelector(`[data-field="${field}"]`)?.remove();
  updateSave();
}

function openTaskDialog(values, { id = null, questions = [], notice = "", duplicate = null, done = null } = {}) {
  editingId = id;
  onSaved = done;
  for (const [key, elementId] of Object.entries(FIELDS)) $(elementId).value = values[key] || (key === "priority" ? "normal" : "");
  $("t-heading").textContent = id ? "Edit task" : "New task";
  $("t-notice").textContent = [notice, duplicate ? `You already have this task: ${duplicate.title} (${dueText(duplicate)}).` : ""]
    .filter(Boolean).join(" ");
  $("t-error").textContent = "";
  pending = new Set(questions.map((q) => q.field));
  $("t-questions").replaceChildren(...questions.map((question) => {
    const block = node("div", "question");
    block.dataset.field = question.field;
    block.append(node("p", "", question.text));
    for (const option of question.options) {
      const button = node("button", "", option.label);
      button.type = "button";
      button.onclick = () => { $(FIELDS[question.field]).value = option.value; answered(question.field); };
      block.append(button);
    }
    return block;
  }));
  updateSave();
  $("task-dialog").showModal();
}

async function draftFromText(text, done) {
  const result = await (await send("POST", "/api/tasks/parse", { text })).json();
  openTaskDialog(result.draft, { ...result, done });
}

for (const [field, elementId] of Object.entries(FIELDS)) {
  // Typing a value also answers the question about that field.
  $(elementId).addEventListener("input", () => { if ($(elementId).value) answered(field); });
}
$("t-cancel").onclick = () => $("task-dialog").close();
$("task-form").onsubmit = async (event) => {
  event.preventDefault();
  if (pending.size) return;
  const body = Object.fromEntries(Object.entries(FIELDS).map(([key, elementId]) => [key, $(elementId).value]));
  try {
    const path = editingId ? `/api/tasks/${editingId}` : "/api/tasks";
    const saved = await (await send(editingId ? "PATCH" : "POST", path, body)).json();
    $("task-dialog").close();
    await reloadTasks();
    onSaved?.(saved);
  } catch (err) { $("t-error").textContent = err.message; }
};

$("quick-form").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("quick-input").value.trim();
  if (!text) return openTaskDialog({});
  $("quick-add").disabled = true;
  $("quick-add").textContent = "Reading…";
  try {
    await draftFromText(text, () => { $("quick-input").value = ""; });
    showError("");
  } catch (err) { showError(err.message); }
  $("quick-add").disabled = false;
  $("quick-add").textContent = "Add";
};

function showView(name) {
  for (const view of ["dashboard", "today", "inbox", "chat", "calendar", "email", "tasks", "memory", "second", "brain", "gtasks", "auto", "mcp", "whatsapp", "backup", "setup", "health", "settings"]) {
    $(`${view}-view`).hidden = view !== name;
    $(`tab-${view}`)?.setAttribute("aria-current", String(view === name));
  }
  showError("");
  closeSidebar();
  const load = { dashboard: () => loadDashboard(), today: () => loadToday(), inbox: () => loadInbox(), calendar: () => loadCalendar(), email: () => loadMail(), tasks: () => loadTasks(), memory: () => loadMemory(), second: () => loadSecond(),
    brain: () => loadBrain(), gtasks: () => loadGTasks(), auto: () => loadStudio(), mcp: () => loadMcp(), whatsapp: () => loadWhatsApp(), backup: () => loadBackup(), setup: () => loadSetup(), health: () => loadHealth(), settings: () => loadSettings() }[name];
  if (!load) return;
  const view = $(`${name}-view`);
  view.setAttribute("aria-busy", "true"); // shows the loading bar
  load().catch((err) => showError(err.message)).finally(() => view.removeAttribute("aria-busy"));
}
$("tab-chat").onclick = () => showView("chat");
$("tab-tasks").onclick = () => showView("tasks");

loadTasks().catch((err) => showError(err.message));
setInterval(() => loadTasks().catch(() => {}), 30000);


// Counts and tabs, as in the Smart Tasks design. They use the same filter as before.
const TABS = [["", "All Tasks"], ["Today", "Today"], ["Overdue", "Overdue"], ["Upcoming", "Upcoming"], ["Completed", "Completed"]];
let taskTab = "";
function drawTaskHeader() {
  const count = (name) => tasks.filter((t) => groupOf(t) === name).length;
  const stats = [["Today", "blue"], ["Overdue", "red"], ["Upcoming", "sky"], ["Completed", "green"]].map(([name, colour]) => {
    const card = node("div", "stat");
    card.append(node("span", "stat-label", name), node("b", "", String(count(name))));
    card.firstChild.prepend(node("i", `dot ${colour}`));
    return card;
  });
  $("task-stats").replaceChildren(...stats);
  $("task-tabs").replaceChildren(...TABS.map(([value, label]) => {
    const button = node("button", "", label);
    button.type = "button";
    button.setAttribute("aria-pressed", String(taskTab === value));
    button.onclick = () => { taskTab = value; renderTasks(); };
    return button;
  }));
}
// The tab narrows whatever the other filters show.
const baseShow = SHOW.all;
SHOW.all = (t) => !taskTab || groupOf(t) === taskTab;
$("new-task").onclick = () => openTaskDialog({});

// Suggestions: Smart Inbox items that could become a task. Nothing is saved until you confirm.
async function loadSuggestions() {
  const box = $("task-suggest");
  let data;
  try { data = await inboxCall("list"); } catch { box.hidden = true; return; }
  const items = data.items.filter((i) => i.place === "inbox" && i.actions.includes("task")
    && i.category !== "security").slice(0, 3);
  box.hidden = !items.length;
  box.replaceChildren(node("h2", "", "Suggestions from Smart Inbox"), ...items.map((item) => {
    const card = node("article", "suggest");
    const row = node("div", "row");
    const accept = waButton("Accept", async () => {
      const done = () => markInbox([item.id], "read");
      if (item.source === "email") {
        const result = await mailCall("task", { account: item.ref.account, message: item.ref.message });
        openTaskDialog(result.draft, { ...result, done });
      } else openTaskDialog({ title: item.ref.task || item.title }, { done });
    });
    accept.classList.add("primary");
    row.append(accept, waButton("Dismiss", async () => { await markInbox([item.id], "dismiss"); await loadSuggestions(); }));
    card.append(node("p", "task-meta", [SOURCE_NAMES[item.source], item.from, item.time].filter(Boolean).join(" · ")),
      node("h3", "", item.title), item.detail ? node("p", "", item.detail.slice(0, 160)) : node("span"), row);
    return card;
  }), node("p", "task-meta", "Suggestions come from your own inbox. A task is only created when you press Save in the form."));
}
const loadTasksBase = loadTasks;
loadTasks = async function () { await loadTasksBase(); if (!$("tasks-view").hidden) loadSuggestions().catch(() => {}); };
