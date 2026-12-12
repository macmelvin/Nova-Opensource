/* Smart Inbox. Items are written by other people, so everything is inserted with textContent.
   Buttons are chosen by NOVA's code, never by the content, and each one only opens a screen
   or a dialog where you still have to confirm. */
const inboxCall = async (operation, body = {}) =>
  (await send("POST", `/api/inbox/${operation}`, body)).json();
const SOURCE_NAMES = { email: "Email", calendar: "Calendar", task: "Tasks", automation: "Automation",
  mcp: "MCP", whatsapp: "WhatsApp demo" };
let inboxData = null;
let inboxCategory = "";

async function loadInbox() {
  try { inboxData = await inboxCall("list"); }
  catch (err) {
    inboxData = null;
    $("inbox-ready").hidden = true;
    $("inbox-list").replaceChildren(node("p", "empty", err.message));
    return;
  }
  $("inbox-ready").hidden = false;
  drawInbox();
}

function drawInbox() {
  if (!inboxData) return;
  const place = $("inbox-place").value;
  const source = $("inbox-source").value;
  const words = $("inbox-query").value.trim().toLocaleLowerCase();
  const names = Object.fromEntries(inboxData.categories.map((c) => [c.id, `${c.name} ${c.chinese}`]));
  const inPlace = inboxData.items.filter((i) => i.place === place && (!source || i.source === source)
    && (!words || [i.title, i.detail, i.from, i.source_label, SOURCE_NAMES[i.source], names[i.category]]
      .join(" ").toLocaleLowerCase().includes(words)));
  const filter = (id, label) => {
    const count = inPlace.filter((i) => !id || i.category === id).length;
    const b = node("button", `filter ${id}`, `${label} (${count})`);
    b.type = "button";
    b.setAttribute("aria-pressed", String(inboxCategory === id));
    b.onclick = () => { inboxCategory = id; drawInbox(); };
    return b;
  };
  const focused = document.activeElement?.closest("#inbox-categories")
    ? [...$("inbox-categories").children].indexOf(document.activeElement) : -1;
  $("inbox-categories").replaceChildren(filter("", "All"),
    ...inboxData.categories.map((c) => filter(c.id, c.name)));
  if (focused >= 0) $("inbox-categories").children[focused].focus();
  const shown = inPlace.filter((i) => !inboxCategory || i.category === inboxCategory);
  const unread = inPlace.filter((i) => !i.read).length;
  $("inbox-counts").textContent = `${shown.length} shown · ${unread} unread`;
  $("inbox-read-all").hidden = !shown.some((i) => !i.read);
  $("inbox-read-all").onclick = () => waRun($("inbox-read-all"), () =>
    markInbox(shown.filter((i) => !i.read).map((i) => i.id), "read"));
  // Dismiss every item shown (respects the category and source filters). Nothing is deleted: see the Dismissed view.
  $("inbox-dismiss-all").hidden = place !== "inbox" || !shown.length;
  $("inbox-dismiss-all").textContent = `Dismiss all shown (${shown.length})`;
  $("inbox-dismiss-all").onclick = () => waRun($("inbox-dismiss-all"), async () => {
    const ids = shown.map((i) => i.id);
    for (let start = 0; start < ids.length; start += 200) await inboxCall("mark", { ids: ids.slice(start, start + 200), action: "dismiss" });
    await loadInbox();
  });
  $("inbox-problems").replaceChildren(...inboxData.problems.map((p) => node("p", "warn", p)));
  $("inbox-list").replaceChildren(...(shown.length ? shown.map(inboxCard)
    : [node("p", "empty", words || source || inboxCategory ? "Nothing matches."
      : place === "inbox" ? "Nothing needs your attention." : `Nothing ${place}.`)]));
}

async function markInbox(ids, action, choice) {
  await inboxCall("mark", { ids, action, choice });
  await loadInbox();
}

function inboxCard(item) {
  const category = inboxData.categories.find((c) => c.id === item.category);
  const card = node("article", `brief-card inbox-item ${item.category}${item.read ? "" : " unread"}`);
  const top = node("p", "task-meta");
  top.append(node("span", `chip cat-${item.category}`, `${category.name} · ${category.chinese}`), " ",
    [SOURCE_NAMES[item.source], item.source_label, item.from, item.time].filter(Boolean).join(" · "));
  if (item.demo) top.append(" ", node("span", "demo-badge", "DEMO"));
  card.append(top, node("h3", "", item.title));
  if (item.detail) card.append(node("p", "", item.detail));
  card.append(node("p", "task-meta", [item.read ? "" : "Unread", `Here because ${item.why}`, item.also,
    item.snoozed_until ? `Snoozed until ${item.snoozed_until}` : ""].filter(Boolean).join(" · ")));
  for (const warning of item.warnings) card.append(node("p", "warn", warning));
  if (item.category === "security") {
    card.append(node("p", "warn", "Don't reply, pay or share codes until you've checked with the sender another way."));
  }

  const row = node("div", "row");
  const act = (label, action) => row.append(waButton(label, action));
  const read = () => inboxCall("mark", { ids: [item.id], action: "read" });
  if (item.actions.includes("open")) {
    act("Open", async () => { await read(); await openInboxItem(item.ref); });
  }
  if (item.actions.includes("reply")) {
    // Opens the email, where a reply is drafted and sent only after you review it.
    act("Reply…", async () => { await read(); await openInboxItem(item.ref); });
  }
  if (item.actions.includes("task")) {
    act("Add task…", async () => {
      const done = () => markInbox([item.id], "read");
      if (item.source === "email") {
        const result = await mailCall("task", { account: item.ref.account, message: item.ref.message });
        openTaskDialog(result.draft, { ...result, done });
      } else openTaskDialog({ title: item.ref.task || item.title }, { done });
    });
  }
  if (item.actions.includes("event")) {
    act("Add to calendar…", async () => openEventDialog(null, item.ref.event));
  }
  act(item.read ? "Mark unread" : "Mark read", () => markInbox([item.id], item.read ? "unread" : "read"));
  if (item.place === "inbox") {
    const snooze = node("select");
    snooze.setAttribute("aria-label", `Snooze ${item.title}`);
    for (const [value, label] of [["", "Snooze…"], ["1h", "For 1 hour"], ["tomorrow", "Until tomorrow 9am"], ["week", "For a week"]]) {
      const option = node("option", "", label);
      option.value = value;
      snooze.append(option);
    }
    snooze.onchange = () => snooze.value && waRun(snooze, () => markInbox([item.id], "snooze", snooze.value));
    row.append(snooze);
    act("Archive", () => markInbox([item.id], "archive"));
    act("Dismiss", () => markInbox([item.id], "dismiss"));
  } else act("Move to inbox", () => markInbox([item.id], "restore"));
  card.append(row);
  return card;
}

async function openInboxItem(ref) {
  showView(ref.view);
  if (ref.view === "email" && ref.message) {
    mailAccounts = (await mailCall("overview")).accounts;
    await openMail(ref.account, ref.message);
  }
  if (ref.view === "auto" && ref.workflow) await showResults(ref.workflow);
}

$("inbox-place").onchange = drawInbox;
$("inbox-source").onchange = drawInbox;
$("inbox-query").oninput = drawInbox;
$("inbox-refresh").onclick = () => waRun($("inbox-refresh"), loadInbox);
$("inbox-summarise").onclick = () => waRun($("inbox-summarise"), async () => {
  const out = $("inbox-summary");
  out.textContent = "Qwen is reading…";
  try {
    const { summary, note } = await inboxCall("summary", { language: $("inbox-language").value });
    out.textContent = [summary ? `Qwen's summary (check it against the items): ${summary}`
      : "No summary: Qwen added details that aren't in your inbox.", note].filter(Boolean).join(" ");
  } catch (err) { out.textContent = ""; throw err; }
});
$("tab-inbox").onclick = () => showView("inbox");
