/* Google Tasks page: your tasks only, no calendar events. Editing and deleting are off until you turn them on in Setup,
   and every change is shown and confirmed first. Task text is only ever inserted with textContent. */
const gtCall = (path, body) => send("POST", `/api/gtasks/${path}`, body).then((r) => r.json());

function gtWhen(task, today, tomorrow) {
  if (!task.due) return "No date";
  if (task.due < today) return `Overdue · ${dayName(task.due)}`;
  return task.due === today ? "Today" : task.due === tomorrow ? "Tomorrow" : dayName(task.due);
}

function gtEditor(task, row, reload) {
  const form = node("form", "brain-row");
  const title = node("input"); title.value = task.title; title.maxLength = 300; title.setAttribute("aria-label", "Task title");
  const due = node("input"); due.type = "date"; due.value = task.due; due.setAttribute("aria-label", "Due date");
  const notes = node("input"); notes.value = task.notes; notes.maxLength = 500; notes.placeholder = "Notes"; notes.setAttribute("aria-label", "Notes");
  const save = node("button", "", "Save"); save.type = "submit";
  const cancel = node("button", "", "Cancel"); cancel.type = "button"; cancel.onclick = reload;
  form.append(title, due, notes, save, cancel);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const change = { list_id: task.list_id, id: task.id, title: title.value.trim(), due: due.value, notes: notes.value.trim() };
    if (!confirm(`Change this Google task?\n\nTitle: ${change.title}\nDue: ${change.due || "no date"}\nNotes: ${change.notes || "none"}`)) return;
    try { await gtCall("update", { ...change, confirmed: true }); await reload(); } catch (err) { showError(err.message); }
  };
  row.replaceChildren(form);
  title.focus();
}

async function loadGTasks() {
  const list = $("gtasks-list");
  let data;
  try { data = await (await api("/api/gtasks/tasks")).json(); }
  catch (err) {
    list.replaceChildren(node("p", "empty", /not connected/i.test(err.message)
      ? "Google Tasks is not connected. Connect it in Setup & updates." : `Could not read your Google tasks. ${err.message}`));
    $("gtasks-note").textContent = "";
    return;
  }
  const tomorrow = new Date(Date.now() + 86400000).toLocaleDateString("sv-SE");
  $("gtasks-note").textContent = data.can_change ? "You can edit and delete. Each change asks first." : "Read-only. Turn on editing in Setup & updates.";
  if (!data.tasks.length) { list.replaceChildren(node("p", "empty", "No open Google tasks in the next 14 days.")); return; }
  const ul = node("ul");
  for (const task of data.tasks) {
    const row = node("li", "brief-item"), body = node("div", "task-body");
    body.append(node("div", "task-title", task.title),
      node("div", "task-meta", [gtWhen(task, data.today_date, tomorrow), task.list].filter(Boolean).join(" · ")));
    if (task.notes) body.append(node("div", "task-meta", task.notes));
    row.append(body);
    if (data.can_change) {
      row.append(button("Edit", () => gtEditor(task, row, loadGTasks)), button("Delete", async () => {
        if (!confirm(`Delete this Google task?\n\n${task.title}\n\nThis cannot be undone from NOVA.`)) return;
        try { await gtCall("delete", { list_id: task.list_id, id: task.id, confirmed: true }); await loadGTasks(); } catch (err) { showError(err.message); }
      }));
    }
    ul.append(row);
  }
  list.replaceChildren(ul);
}
