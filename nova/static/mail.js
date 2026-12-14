/* Email tab. Email is written by other people: only ever inserted with textContent, so no
   HTML, images or links from a message are loaded or clickable. */
const mailCall = async (operation, body = {}) =>
  (await send("POST", `/api/mail/${operation}`, body)).json();
let mailAccounts = [];
let mailUnreadOnly = false;

function mailRow(message, accountId, label) {
  const el = node("button", `wa-msg result${message.unread ? " unread" : ""}`);
  el.type = "button";
  el.append(
    node("span", "task-meta", [label, message.from_name, message.time, message.unread ? "unread" : "",
      message.important ? `important: ${message.important}` : ""].filter(Boolean).join(" · ")),
    node("span", "task-title", message.subject), node("span", "task-meta", message.snippet));
  el.onclick = () => openMail(accountId, message.id).catch((err) => showError(err.message));
  return el;
}

async function loadMail() {
  let data;
  try { data = await mailCall("overview"); }
  catch (err) {
    $("mail-ready").hidden = true;
    $("mail-open").replaceChildren();
    $("mail-accounts").replaceChildren(node("p", "empty", err.message));
    return;
  }
  mailAccounts = data.accounts;
  $("mail-ready").hidden = false;
  sourceChip($("mail-source"), data.synthetic, data.accounts.some((a) => a.can_send));
  $("mail-note").textContent = data.synthetic ? "Made-up email. No real account is connected and nothing is sent."
    : "Reading your inbox does not mark anything as read.";
  drawMail();
}

function drawMail() {
  const chips = node("div", "wa-chips mail-chips");
  chips.setAttribute("role", "group");
  chips.setAttribute("aria-label", "Show");
  for (const [unread, label] of [[false, "All"], [true, "Unread"]]) {
    const chip = button(label, () => { mailUnreadOnly = unread; drawMail(); });
    if (unread === mailUnreadOnly) chip.className = "on";
    chip.setAttribute("aria-pressed", String(unread === mailUnreadOnly));
    chips.append(chip);
  }
  $("mail-accounts").replaceChildren(chips, ...mailAccounts.map((account) => {
    const box = node("div", "wa-account");
    box.append(node("h3", "", account.label === account.address ? account.address : `${account.label} · ${account.address}`),
      node("p", "task-meta", `${account.unread} unread · ${account.can_send ? "sending asks you first" : "read-only"}`));
    if (account.error) { box.append(node("p", "warn", account.error)); return box; }
    const out = node("div", "wa-summary");
    box.append(waButton("Summarise unread and important", async () => {
      out.textContent = "Thinking…";
      try { out.textContent = (await mailCall("summary", { account: account.id })).summary; }
      catch (err) { out.textContent = ""; throw err; }
    }), out);
    const shown = mailUnreadOnly ? account.messages.filter((m) => m.unread) : account.messages;
    if (!shown.length) box.append(node("p", "empty", mailUnreadOnly ? "No unread email." : "The inbox is empty."));
    else if (account.can_delete) box.append(...mailTickList({ ...account, messages: shown }));
    else {
      box.append(node("p", "task-meta", "To delete email from NOVA, allow deleting for this account in Setup & updates."),
        ...shown.map((m) => mailRow(m, account.id)));
    }
    return box;
  }));
}

// Tick several emails and move them to Trash together, after one confirmation that names them.
function mailTickList(account) {
  const ticks = new Map();
  const chosen = () => [...ticks].filter(([, tick]) => tick.checked).map(([id]) => id);
  const all = node("input");
  all.type = "checkbox";
  const allLabel = node("label", "mail-all");
  allLabel.append(all, node("span", "", "Select all"));
  const remove = waButton("Delete selected", async () => {
    const request = { account: account.id, messages: chosen() };
    const ask = await mailCall("askdeletemany", request);
    const names = ask.emails.slice(0, 10).map((e) => `• ${e.from}: ${e.subject}`);
    if (ask.emails.length > 10) names.push(`…and ${ask.emails.length - 10} more`);
    const text = `Delete ${ask.emails.length} email(s)?\n\n${names.join("\n")}\n\n${ask.note}`;
    if (!confirm(ask.synthetic ? `${text}\n\nDemo: nothing real will be deleted.` : text)) return;
    const done = await mailCall("deletemany", { ...request, approval: ask.approval });
    $("mail-open").replaceChildren();
    await loadMail();
    showError(done.deleted < done.asked ? `Only ${done.deleted} of ${done.asked} moved to Trash. Try the rest again.` : "");
  });
  const count = () => {
    const n = chosen().length;
    remove.textContent = n ? `Delete selected (${n})` : "Delete selected";
    remove.disabled = !n;
    all.checked = n === ticks.size;
  };
  const rows = account.messages.map((m) => {
    const line = node("div", "mail-line");
    const tick = node("input");
    tick.type = "checkbox";
    tick.setAttribute("aria-label", `Select: ${m.subject}`);
    tick.onchange = count;
    ticks.set(m.id, tick);
    line.append(tick, mailRow(m, account.id));
    return line;
  });
  all.onchange = () => { for (const tick of ticks.values()) tick.checked = all.checked; count(); };
  const bar = node("div", "row mail-bar");
  bar.append(allLabel, remove);
  count();
  return [bar, ...rows];
}

async function openMail(accountId, messageId) {
  const ids = { account: accountId, message: messageId };
  const mail = await mailCall("read", ids);
  const account = mailAccounts.find((a) => a.id === accountId);
  const pane = $("mail-open");
  const box = node("article", "brief-card");
  box.append(node("h3", "", mail.subject),
    node("p", "task-meta", `From ${mail.from_name} <${mail.from_address}> · to ${account?.label || ""} · ${mail.time}`));
  for (const warning of mail.warnings) box.append(node("p", "warn", warning));
  if (mail.hidden_from_ai) box.append(node("p", "warn", "Contains text aimed at an AI. That part is hidden from Qwen."));
  box.append(node("div", "mail-body", mail.body));
  const wish = node("input");
  wish.placeholder = "Optional: what you want to say, e.g. yes, I'll send it Monday";
  wish.maxLength = 500;
  wish.setAttribute("aria-label", "What you want to say");
  const reply = waButton("Suggest a reply", async () => {
    reply.textContent = "Writing…";
    try { await mailCall("suggest", { ...ids, wish: wish.value }); await openMail(accountId, messageId); }
    finally { reply.textContent = "Suggest a reply"; }
  });
  const task = waButton("Suggest a task", async () => {
    task.textContent = "Reading…";
    try {
      const result = await mailCall("task", ids);
      openTaskDialog(result.draft, result); // nothing is saved unless you press Save task
    } finally { task.textContent = "Suggest a task"; }
  });
  const row = node("div", "row");
  row.append(reply, task);
  if (account?.can_delete) row.append(waButton("Delete", async () => {
    const ask = await mailCall("askdelete", ids);
    const text = `Delete this email?\n\nFrom: ${ask.from}\nSubject: ${ask.subject}\n${ask.time}\n\n${ask.note}`;
    if (!confirm(ask.synthetic ? `${text}\n\nDemo: nothing real will be deleted.` : text)) return;
    await mailCall("delete", { ...ids, approval: ask.approval });
    pane.replaceChildren();
    await loadMail();
  }));
  row.append(button("Close", () => pane.replaceChildren()));
  box.append(wish, row);
  for (const draft of mail.drafts.slice().reverse()) box.append(mailDraft(draft, ids));
  pane.replaceChildren(box);
  box.scrollIntoView({ block: "nearest" });
}

function mailDraft(draft, ids) {
  const box = node("div", `wa-draft ${draft.status}`);
  box.append(node("div", "note", WA_STATUS[draft.status] + (draft.note ? ` — ${draft.note}` : "")));
  const editable = draft.status === "draft" || draft.status === "failed";
  const field = (tag, label, value) => {
    const wrap = node("label", "", label);
    const input = node(tag);
    input.value = value;
    input.readOnly = !editable;
    if (tag === "textarea") input.rows = 6;
    wrap.append(input);
    box.append(wrap);
    return input;
  };
  const to = field("input", "To", draft.to);
  const subject = field("input", "Subject", draft.subject);
  const body = field("textarea", "Message", draft.body);
  if (editable && draft.checks?.length) box.append(node("div", "warn", `Check before sending: this draft ${draft.checks.join("; ")}.`));
  if (!editable) return box;
  const target = { account: ids.account, draft: draft.id };
  const refresh = () => openMail(ids.account, ids.message);
  const save = async () => {
    Object.assign(draft, await mailCall("edit", { ...target, to: to.value, subject: subject.value, body: body.value }));
    to.value = draft.to; subject.value = draft.subject; body.value = draft.body;
  };
  const row = node("div", "row");
  row.append(
    waButton("Review and send", async () => {
      await save();
      const shown = { to: draft.to, subject: draft.subject, body: draft.body };
      confirmMail(await mailCall("approve", { ...target, shown }), { ...target, shown }, refresh);
    }),
    waButton("Save draft", async () => { await save(); await refresh(); }),
    waButton("Discard", async () => { await mailCall("discard", target); await refresh(); }),
  );
  box.append(row);
  return box;
}

// The last step: shows the sending account, every recipient, the subject and the exact words.
function confirmMail(preview, request, done) {
  $("mc-from").textContent = preview.from;
  $("mc-to").textContent = preview.to.join(", ");
  $("mc-subject").textContent = preview.subject;
  $("mc-body").textContent = preview.body;
  $("mc-warnings").textContent = preview.warnings.join(" ");
  $("mc-demo").textContent = preview.synthetic ? "Demo: nothing will leave this computer." : "";
  const go = $("mc-send");
  go.disabled = false;
  go.onclick = async () => {
    go.disabled = true; // one press, one email
    try { await mailCall("send", { ...request, approval: preview.approval }); showError(""); }
    catch (err) { showError(err.message); }
    $("mail-confirm").close();
    await done().catch((err) => showError(err.message));
  };
  $("mail-confirm").showModal();
}

$("mc-cancel").onclick = () => $("mail-confirm").close();
$("mail-search-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("mail-search"), async () => {
    const query = $("mail-query").value.trim();
    if (!query) return $("mail-results").replaceChildren();
    const { results } = await mailCall("search", { query });
    $("mail-results").replaceChildren(...(results.length
      ? results.map((m) => mailRow(m, m.account, m.account_label))
      : [node("p", "empty", "No email matches.")]));
  });
};
$("tab-email").onclick = () => showView("email");
