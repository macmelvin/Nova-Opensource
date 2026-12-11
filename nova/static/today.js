/* Today: the daily briefing. Everything shown comes from /api/briefing, which a later
   interface can use as it is. */
const BRIEF_SECTIONS = [
  ["overdue", "Overdue", "Nothing overdue."],
  ["today", "Due today", "Nothing else due today."],
  ["in_progress", "In progress", "Nothing started."],
  ["high", "High priority", "No high-priority tasks."],
  ["upcoming", "Next 7 days", "No upcoming deadlines."],
  ["reminders", "Outstanding reminders", "No reminders waiting."],
];

function briefItem(item) {
  const row = node("li", "brief-item");
  const body = node("div", "task-body");
  const meta = [item.due_date ? dueText(item) : "No date"];
  if (item.priority !== "normal") meta.push(item.priority);
  if (item.status === "in_progress") meta.push("in progress");
  if (item.repeat) meta.push(`repeats ${item.repeat}`);
  if (item.snoozed_until) meta.push(`snoozed to ${item.snoozed_until.replace("T", " ")}`);
  body.append(node("div", "task-title", item.title), node("div", "task-meta", meta.join(" · ")));
  row.append(body);
  if (item.status !== "done") row.append(...taskActions(item));
  return row;
}

// Appointments and email next to the tasks. Counts and times come from code, not Qwen.
async function loadAgenda() {
  const cards = [];
  try {
    const cal = await calCall("agenda");
    calCanChange = false;
    calClashes = new Set(cal.conflicts.flatMap((c) => c.ids));
    const demo = cal.synthetic ? " · demo" : "";
    const todays = eventCard(`Appointments today (${cal.today.length})${demo}`, cal.today,
      "No appointments today.", { actions: false });
    const clashes = cal.conflicts.filter((c) => c.when.startsWith(cal.today_date));
    for (const c of clashes) todays.append(node("p", "warn", `“${c.a}” and “${c.b}” overlap at ${c.when.slice(11)}.`));
    cards.push(todays, eventCard(`Coming up${demo}`, cal.upcoming.slice(0, 4), "No upcoming meetings.",
      { actions: false, withDate: true }));
  } catch (err) {
    cards.push(node("p", "task-meta", err.message));
    $("today-agenda").replaceChildren(...cards);
    return; // email needs the same unlock
  }
  try {
    const mail = await mailCall("overview");
    mailAccounts = mail.accounts;
    const important = mail.accounts.flatMap((a) => a.messages.filter((m) => m.important && m.unread)
      .map((m) => ({ ...m, account: a.id, label: a.label })));
    const unread = mail.accounts.reduce((sum, a) => sum + a.unread, 0);
    const card = node("section", "brief-card");
    card.append(node("h2", "", `Important unread email (${important.length})${mail.synthetic ? " · demo" : ""}`),
      node("p", "task-meta", `${unread} unread in total`));
    for (const m of important.slice(0, 4)) {
      const row = mailRow(m, m.account, m.label);
      row.onclick = () => { showView("email"); openMail(m.account, m.id).catch((err) => showError(err.message)); };
      card.append(row);
    }
    for (const a of mail.accounts.filter((x) => x.error)) card.append(node("p", "warn", `${a.label}: ${a.error}`));
    cards.push(card);
  } catch (err) { cards.push(node("p", "task-meta", err.message)); }
  $("today-agenda").replaceChildren(...cards);
}

// What Smart Inbox is holding, as part of the briefing.
async function loadInboxBrief() {
  let data;
  try { data = await inboxCall("list"); }
  catch { return $("today-inbox").replaceChildren(); } // the cards below explain a locked screen
  const card = node("section", "brief-card");
  const found = data.categories.filter((c) => data.counts[c.id].total && c.id !== "info" && c.id !== "upcoming")
    .map((c) => {
      const n = data.counts[c.id].total;
      const words = { security: n === 1 ? "security warning" : "security warnings", action: "needing action",
        followup: n === 1 ? "follow-up" : "follow-ups" };
      return `${n} ${words[c.id] || c.name.toLowerCase()}`;
    });
  card.append(node("h2", "", "Smart Inbox"),
    node("p", "task-meta", found.length ? found.join(" · ") : "Nothing needs attention."));
  const first = data.items.filter((i) => i.place === "inbox" && ["security", "urgent"].includes(i.category));
  for (const item of first.slice(0, 3)) {
    card.append(node("p", item.category === "security" ? "warn" : "",
      `${item.category === "security" ? "Security warning" : "Urgent"}: ${item.title}`));
  }
  const open = button("Open Smart Inbox", () => showView("inbox"));
  card.append(open);
  $("today-inbox").replaceChildren(card);
}

// Calendar, email and inbox requests keep you signed in, so an untouched screen stops asking
// for them and NOVA can still lock itself.
let lastTouched = Date.now();
for (const type of ["pointerdown", "keydown"]) addEventListener(type, () => { lastTouched = Date.now(); });

async function loadToday() {
  if (Date.now() - lastTouched < 5 * 60000) {
    loadInboxBrief();
    loadAgenda(); // not awaited: a slow mail server must not delay the tasks
  }
  const data = await (await api("/api/briefing")).json();
  $("today-date").textContent = `${data.date_text} · ${data.time} Singapore time`;
  const s = data.sections;
  $("today-counts").textContent =
    `${s.overdue.length} overdue · ${s.today.length} more due today · ${s.in_progress.length} in progress`;
  const total = data.done_today + data.left_today;
  $("today-done").textContent = data.done_today
    ? `${data.done_today} completed today${data.left_today ? `, ${data.left_today} of ${total} still to do` : ". Nothing left for today."}`
    : data.left_today ? `Nothing completed yet today. ${data.left_today} to do.` : "Nothing due today.";
  const cards = BRIEF_SECTIONS.map(([key, title, none]) => {
    const card = node("section", `brief-card ${key}`);
    card.append(node("h2", "", `${title} (${s[key].length})`));
    if (!s[key].length) card.append(node("p", "task-meta", none));
    else {
      const list = node("ul");
      list.append(...s[key].map(briefItem));
      card.append(list);
    }
    return card;
  });
  if (s.completed.length) {
    const card = node("section", "brief-card completed");
    const list = node("ul");
    list.append(...s.completed.map(briefItem));
    card.append(node("h2", "", `Completed today (${s.completed.length})`), list);
    cards.push(card);
  }
  $("today-cards").replaceChildren(...cards);
  // Don't overwrite the time while it is being changed.
  if (!$("brief-form").contains(document.activeElement)) {
    $("brief-on").checked = data.schedule.enabled;
    $("brief-time").value = data.schedule.time;
  }
}

$("today-summarise").onclick = async () => {
  const button = $("today-summarise");
  button.disabled = true;
  $("today-summary").textContent = "Writing…";
  try {
    button.textContent = "Writing…";
    const language = $("today-language").value;
    const { summary } = await (await send("POST", "/api/briefing/summary", { language })).json();
    $("today-summary").textContent = summary
      ? `Qwen's summary (the lists below are the exact record): ${summary}`
      : "No summary: there was nothing to summarise, or Qwen added details that aren't in your tasks.";
  } catch (err) {
    $("today-summary").textContent = "";
    showError(err.message);
  }
  button.textContent = "Summarise with Qwen";
  button.disabled = false;
};

async function saveBriefingTime() {
  try {
    await send("POST", "/api/briefing/schedule", { enabled: $("brief-on").checked, time: $("brief-time").value });
    $("brief-saved").textContent = $("brief-on").checked
      ? `Saved. A notification at ${$("brief-time").value}, while NOVA is running.` : "Saved. No daily notification.";
  } catch (err) { showError(err.message); }
}
$("brief-form").onsubmit = (event) => { event.preventDefault(); saveBriefingTime(); };
$("brief-on").onchange = saveBriefingTime;
$("tab-today").onclick = () => showView("today");
setInterval(() => { if (!$("today-view").hidden) loadToday().catch(() => {}); }, 30000);
