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
  box.onchange = async () => {
    try {
      await send("PATCH", `/api/tasks/${task.id}`, { status: box.checked ? "done" : "open" });
      showError("");
    } catch (err) { showError(err.message); }
    await loadTasks();
  };
  const body = node("div", "task-body");
  body.append(node("div", "task-title", task.title),
    node("div", "task-meta", dueText(task) + (task.notes ? ` · ${task.notes}` : "")));
  const edit = node("button", "", "Edit");
  edit.type = "button";
  edit.onclick = () => openTaskDialog(task, { id: task.id });
  const remove = node("button", "", "Delete");
  remove.type = "button";
  remove.onclick = async () => {
    if (!confirm(`Delete the task "${task.title}"? This cannot be undone.`)) return;
    try { await api(`/api/tasks/${task.id}`, { method: "DELETE" }); } catch (err) { showError(err.message); }
    await loadTasks();
  };
  row.append(box, body);
  if (task.priority !== "normal") row.append(node("span", `pri ${task.priority}`, task.priority));
  row.append(edit, remove);
  return row;
}

function renderTasks() {
  const sorted = [...tasks].sort((a, b) =>
    (a.due_date || "9999").localeCompare(b.due_date || "9999")
    || a.due_time.localeCompare(b.due_time)
    || PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority]);
  const sections = [];
  for (const name of ["Overdue", "Today", "Upcoming", "No date", "Completed"]) {
    const members = sorted.filter((t) => groupOf(t) === name);
    if (!members.length) continue;
    const list = node("ul");
    list.append(...members.map(taskRow));
    sections.push(node("h2", name === "Overdue" ? "overdue" : "", `${name} (${members.length})`), list);
  }
  if (!sections.length) sections.push(node("div", "empty", "No tasks yet. Try: Remind me to call Ali tomorrow at 3pm"));
  $("task-list").replaceChildren(...sections);
  const due = tasks.filter((t) => ["Overdue", "Today"].includes(groupOf(t))).length;
  $("tab-tasks").textContent = due ? `Tasks (${due})` : "Tasks";
}

const FIELDS = { title: "t-title", due_date: "t-date", due_time: "t-time", priority: "t-priority", notes: "t-notes" };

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
    await loadTasks();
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
  for (const view of ["chat", "tasks", "memory", "brain", "whatsapp", "settings"]) {
    $(`${view}-view`).hidden = view !== name;
    $(`tab-${view}`).setAttribute("aria-current", String(view === name));
  }
  showError("");
  if (name === "tasks") loadTasks().catch((err) => showError(err.message));
  if (name === "memory") loadMemory().catch((err) => showError(err.message));
  if (name === "brain") loadBrain().catch((err) => showError(err.message));
  if (name === "whatsapp") loadWhatsApp().catch((err) => showError(err.message));
  if (name === "settings") loadSettings().catch((err) => showError(err.message));
}
$("tab-chat").onclick = () => showView("chat");
$("tab-tasks").onclick = () => showView("tasks");

loadTasks().catch((err) => showError(err.message));
setInterval(() => loadTasks().catch(() => {}), 30000);
