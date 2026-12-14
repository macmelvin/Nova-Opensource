/* Backup and restore. All the work happens in the server; this screen asks and shows.
   It only works on the NOVA computer itself. */
const backupCall = async (operation, body = {}) =>
  (await send("POST", `/api/backup/${operation}`, body)).json();

function bkCard(title, ...children) {
  const card = node("section", "brief-card");
  card.append(node("h2", "", title), ...children.filter(Boolean));
  return card;
}
const bkText = (text, cls = "task-meta") => node("p", cls, text);
const bkRow = (...children) => {
  const row = node("div", "row wrap");
  row.append(...children.filter(Boolean));
  return row;
};
function bkField(label, input) {
  const wrap = node("label", "field", label);
  wrap.append(input);
  return wrap;
}
function bkInput(type, value = "", attributes = {}) {
  const input = node("input");
  input.type = type;
  input.value = value;
  Object.assign(input, attributes);
  return input;
}
function bkCheck(label, checked) {
  const wrap = node("label", "inline");
  const box = bkInput("checkbox");
  box.checked = checked;
  wrap.append(box, ` ${label}`);
  return [wrap, box];
}
const bkSize = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);

function bkStatus(data) {
  const last = data.last, good = data.last_ok;
  let line = "No backup yet. Your data exists only on this computer.";
  if (good) line = `Last verified backup: ${good.time} (${bkSize(good.bytes)}).`;
  const where = !good ? null : !good.onedrive
    ? "Saved on this computer. This folder is not in OneDrive."
    : good.owner_saw_online ? "Saved in your OneDrive folder. You confirmed it is online."
      : "Saved in your OneDrive folder. NOVA can't tell whether OneDrive has uploaded it yet.";
  const failed = last && last.status !== "ok" ? bkText(`Last attempt failed (${last.time}): ${last.error}`, "warn") : null;
  const confirm = good && good.onedrive && !good.owner_saw_online
    ? waButton("I've seen it on onedrive.com", async () => { await backupCall("sawonline", { id: good.id }); await loadBackup(); }) : null;
  const now = waButton("Back up now", async () => {
    const result = await backupCall("run");
    await loadBackup();
    if (result.status !== "ok") showError(result.error);
  });
  now.disabled = !data.confirmed || !data.settings.folder;
  return bkCard("Status", bkText(line, ""), where && bkText(where), failed, bkRow(now, confirm));
}

function bkShowKey(key, needsConfirm) {
  const box = node("div");
  box.append(
    bkText("Write this down or save it in your password manager, away from this computer. Without it a backup cannot be opened, by you or anyone.", "warn"),
    node("p", "recovery-key", key));
  if (needsConfirm) {
    const ending = bkInput("text", "", { maxLength: 8, autocomplete: "off" });
    box.append(bkField("To show you have saved it, type its last group of characters", ending),
      waButton("I've saved it", async () => { await backupCall("confirmkey", { ending: ending.value }); await loadBackup(); }));
  }
  return box;
}

function bkKey(data) {
  const out = node("div");
  const create = (replace) => async () => {
    const { key } = await backupCall("newkey", { replace });
    out.replaceChildren(bkShowKey(key, true));
  };
  if (!data.has_key) {
    return bkCard("1. Recovery key", bkText("Your backups are locked with a key that only you hold."),
      waButton("Create recovery key", create(false)), out);
  }
  const passcode = bkInput("password", "", { placeholder: "Passcode", autocomplete: "off" });
  const show = waButton("Show key", async () => {
    const { key } = await backupCall("showkey", { passcode: passcode.value });
    passcode.value = "";
    out.replaceChildren(bkShowKey(key, !data.confirmed));
  });
  const replace = waButton("Make a new key", create(true));
  return bkCard("1. Recovery key",
    bkText(data.confirmed ? "Set up. Older backups still need the key they were made with." : "Not confirmed yet. Show it, save it, then confirm."),
    bkRow(passcode, show, replace), out);
}

function bkSettings(data) {
  const s = data.settings;
  const folder = bkInput("text", s.folder, { placeholder: "Choose a folder, e.g. one inside OneDrive", size: 40 });
  const choose = waButton("Choose…", async () => {
    const { path } = await backupCall("choose");
    if (path) folder.value = path;
  });
  const schedule = node("select");
  for (const [value, label] of [["off", "Only when I press the button"], ["daily", "Every day"], ["weekly", "Every week"]]) {
    const option = node("option", "", label);
    option.value = value;
    schedule.append(option);
  }
  schedule.value = s.schedule;
  const at = bkInput("time", s.time);
  const keep = bkInput("number", s.keep, { min: 1, max: 100 });
  const [documents, withDocuments] = bkCheck("Also my original AI Brain documents", s.documents);
  const [messages, withMessages] = bkCheck("Also message drafts and WhatsApp (demo) data", s.messages);
  const save = waButton("Save", async () => {
    await backupCall("settings", { folder: folder.value, schedule: schedule.value, time: at.value,
      keep: Number(keep.value), documents: withDocuments.checked, messages: withMessages.checked });
    await loadBackup();
  });
  return bkCard("2. Where and when", bkField("Backup folder", folder), bkRow(choose),
    bkField("Schedule", schedule), bkField("Time", at), bkField("Backups to keep", keep),
    bkRow(documents), bkRow(messages),
    bkText("Always included: chats, memory, tasks, notes, automations and their results, settings. Never: passwords, API keys, paired devices, AI models."),
    bkText("Scheduled backups run while NOVA is open and after you have signed in once."), bkRow(save));
}

function bkHistory(data) {
  const card = bkCard("History");
  for (const h of data.history.slice(0, 10)) {
    const row = node("div", "service");
    const body = node("div", "task-body");
    body.append(node("div", "task-title", h.time),
      node("div", "task-meta", h.status === "ok"
        ? [h.reason, bkSize(h.bytes), `${h.files} files`, h.removed ? "deleted to save space" : h.onedrive ? "in OneDrive folder" : "local folder"].join(" · ")
        : `${h.reason} · ${h.error}`));
    row.append(body, node("span", `state ${h.status === "ok" ? "operational" : "unavailable"}`, h.status === "ok" ? "Verified" : "Failed"));
    card.append(row);
  }
  if (!data.history.length) card.append(node("p", "empty", "No backups yet."));
  return card;
}

function bkRestore(data) {
  const card = bkCard("Restore");
  if (data.result) card.append(bkText(`${data.result.time}: ${data.result.message}`, ""));
  if (data.pending) {
    card.append(bkText(`${data.pending === "apply" ? "The restore" : "Going back"} happens when NOVA starts again. Quit NOVA from the Dock and open it again.`, "warn"),
      waButton("Cancel", async () => { await backupCall("cancel"); await loadBackup(); }));
    return card;
  }
  const staged = data.staged;
  if (staged) {
    const c = staged.counts;
    card.append(bkText(`Checked: backup from ${staged.created}. ${c.chats} chats, ${c.tasks} tasks, ${c.memories} memories, ${c.notes} notes, ${c.results} automation results, ${c.documents} documents.`, ""),
      bkText("Restoring replaces what is in NOVA now. A copy of it is kept so you can go back. Automations, reminders and remote access will be off afterwards."));
    const folders = Object.values(staged.folders).flat();
    if (folders.length) card.append(bkText(`AI Brain folders to add again afterwards: ${folders.join(", ")}`));
    card.append(bkRow(
      waButton("Restore when NOVA restarts", async () => { await backupCall("apply"); await loadBackup(); }),
      waButton("Cancel", async () => { await backupCall("cancel"); await loadBackup(); })));
    return card;
  }
  const path = bkInput("text", "", { placeholder: "Path to a .novabak file", size: 40 });
  const list = node("div");
  const find = waButton("List backups in my folder", async () => {
    const { backups } = await backupCall("available");
    list.replaceChildren(...backups.slice(0, 15).map((b) =>
      bkRow(waButton(b.problem ? `${b.file} (damaged)` : `${b.created} · ${bkSize(b.bytes)}`, async () => { path.value = b.path; }))));
    if (!backups.length) list.append(node("p", "empty", "No backups in that folder."));
  });
  const key = bkInput("password", "", { placeholder: "Recovery key", autocomplete: "off", size: 40 });
  card.append(bkText("Checking a backup changes nothing."), bkRow(find), list,
    bkField("Backup file", path), bkField("Recovery key", key),
    bkRow(waButton("Check backup", async () => {
      await backupCall("check", { path: path.value, key: key.value });
      await loadBackup();
    })));
  if (data.restored) {
    card.append(bkText(`Restored on ${data.restored.time} from the backup of ${data.restored.from}. Automations and reminders stay paused here until you take them over.`),
      waClaim(),
      bkRow(waButton("Undo the restore", async () => { await backupCall("rollback"); await loadBackup(); })));
  }
  return card;
}

async function loadBackup() {
  const data = await backupCall("overview");
  $("backup-cards").replaceChildren(bkStatus(data), bkKey(data), bkSettings(data), bkHistory(data), bkRestore(data));
}
$("tab-backup").onclick = () => showView("backup");

// After a restore: make this computer the one that runs scheduled work.
function waClaim() {
  const code = bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" });
  return bkRow(code, waButton("Run automations on this computer", async () => {
    if (!confirm("Only do this if the other computer no longer runs NOVA's automations. Continue?")) return;
    try { await setupCall("claim", { passcode: code.value }); await loadBackup(); }
    catch (err) { showError(err.message); }
  }));
}
