/* WhatsApp tab. Message text is only ever inserted with textContent: no HTML, no links. */
let waAccounts = [];
let waOpen = null; // {account, chat} of the conversation on screen

const waCall = async (operation, body = {}) =>
  (await send("POST", `/api/wa/${operation}`, body)).json();

// Runs an action, showing errors and stopping double clicks.
async function waRun(el, action) {
  el.disabled = true;
  try { showError(""); await action(); }
  catch (err) { showError(err.message); }
  finally { el.disabled = false; }
}
const waButton = (label, action) => {
  const el = button(label, () => waRun(el, action));
  return el;
};
const waName = (accountId, chatId) => {
  const account = waAccounts.find((a) => a.id === accountId);
  return { account, chat: account.chats.find((c) => c.id === chatId) };
};

async function loadWhatsApp() {
  let data;
  try { data = await (await api("/api/wa")).json(); }
  catch (err) {
    $("wa-ready").hidden = true;
    $("wa-results").replaceChildren();
    $("wa-accounts").replaceChildren(node("p", "empty", err.message));
    $("wa-chat").replaceChildren();
    return;
  }
  waAccounts = data.accounts;
  $("wa-ready").hidden = false;
  $("wa-accounts").replaceChildren(...waAccounts.map(accountBox));
}

function accountBox(account) {
  const box = node("div", "wa-account");
  box.append(node("h3", "", `${account.label} · ${account.number}`));
  const out = node("div", "wa-summary");
  box.append(waButton("Summarise unread", async () => {
    out.textContent = "Thinking…";
    try { out.textContent = (await waCall("summary", { account: account.id })).summary; }
    catch (err) { out.textContent = ""; throw err; }
  }), out);
  for (const chat of account.chats) {
    const row = node("div", "wa-row");
    const allow = node("input");
    allow.type = "checkbox";
    allow.checked = chat.selected;
    allow.setAttribute("aria-label", `Allow NOVA to read ${chat.name}`);
    allow.onchange = () => waRun(allow, async () => {
      await waCall("select", { account: account.id, chat: chat.id, allowed: allow.checked });
      if (!allow.checked && waOpen?.account === account.id && waOpen.chat === chat.id) {
        waOpen = null;
        $("wa-chat").replaceChildren();
      }
      await loadWhatsApp();
    });
    const open = waButton(chat.name + (chat.group ? " (group)" : ""), () => openWaChat(account.id, chat.id));
    open.disabled = !chat.selected;
    row.append(allow, open, node("span", "note", chat.unread ? `${chat.unread} unread` : ""));
    box.append(row);
  }
  return box;
}

async function openWaChat(accountId, chatId) {
  const data = await waCall("messages", { account: accountId, chat: chatId });
  waOpen = { account: accountId, chat: chatId };
  const { account, chat } = waName(accountId, chatId);
  const ids = { account: accountId, chat: chatId };
  const pane = $("wa-chat");
  pane.replaceChildren(node("h3", "", `${chat.name} — on ${account.label} ${account.number}`));
  const summary = node("div", "wa-summary");
  pane.append(waButton("Summarise this conversation", async () => {
    summary.textContent = "Thinking…";
    try { summary.textContent = (await waCall("summary", ids)).summary; }
    catch (err) { summary.textContent = ""; throw err; }
  }), summary);
  for (const m of data.messages) {
    const el = node("div", `wa-msg${m.mine ? " mine" : ""}`);
    el.append(node("div", "note", `${m.sender} · ${m.time}`), node("div", "", m.text));
    if (m.hidden_from_ai) el.append(node("div", "warn", "Contains text aimed at an AI. That part is hidden from Qwen."));
    pane.append(el);
  }
  const wish = node("input");
  wish.placeholder = "Optional: what you want to say, e.g. yes, 7pm is fine";
  wish.maxLength = 500;
  wish.setAttribute("aria-label", "What you want to say");
  const suggest = waButton("Suggest a reply", async () => {
    suggest.textContent = "Writing…";
    try {
      await waCall("suggest", { ...ids, wish: wish.value });
      await openWaChat(accountId, chatId);
    } finally { suggest.textContent = "Suggest a reply"; }
  });
  pane.append(wish, suggest);
  for (const draft of data.drafts.slice().reverse()) pane.append(draftBox(draft, ids, wish));
}

const WA_STATUS = { draft: "Draft, not sent", sending: "Sending…", sent: "Sent", failed: "Failed", unknown: "Unknown" };

function draftBox(draft, ids, wish) {
  const box = node("div", `wa-draft ${draft.status}`);
  box.append(node("div", "note", WA_STATUS[draft.status] + (draft.note ? ` — ${draft.note}` : "")));
  const text = node("textarea");
  text.value = draft.text;
  text.rows = 3;
  text.maxLength = 2000;
  text.setAttribute("aria-label", "Reply text");
  const editable = draft.status === "draft" || draft.status === "failed";
  text.readOnly = !editable;
  box.append(text);
  if (editable && draft.checks?.length) box.append(node("div", "warn", `Check before sending: this draft ${draft.checks.join("; ")}.`));
  if (!editable) return box;
  const target = { ...ids, draft: draft.id };
  const refresh = () => openWaChat(ids.account, ids.chat);
  const row = node("div", "row");
  row.append(
    waButton("Review and send", async () => {
      if (text.value.trim() !== draft.text) Object.assign(draft, await waCall("edit", { ...target, text: text.value }));
      text.value = draft.text;
      confirmWaSend(await waCall("approve", { ...target, text: draft.text }), target, refresh);
    }),
    waButton("Regenerate", async () => {
      box.firstChild.textContent = "Writing…";
      await waCall("suggest", { ...target, wish: wish.value });
      await refresh();
    }),
    waButton("Discard", async () => { await waCall("discard", target); await refresh(); }),
  );
  box.append(row);
  return box;
}

// The last step: shows the account, the recipient and the exact words.
function confirmWaSend(preview, target, done) {
  $("wa-from").textContent = preview.from;
  $("wa-to").textContent = preview.to + (preview.group ? " (a group: everyone in it will see this)" : "");
  $("wa-text").textContent = preview.text;
  $("wa-warnings").textContent = preview.warnings.join(" ");
  $("wa-demo").textContent = preview.synthetic ? "Demo: nothing will leave this computer." : "";
  const go = $("wa-send");
  go.disabled = false;
  go.onclick = async () => {
    go.disabled = true; // one press, one message
    try {
      await waCall("send", { ...target, text: preview.text, approval: preview.approval });
      showError("");
    } catch (err) { showError(err.message); }
    $("wa-confirm").close();
    await loadWhatsApp().then(done).catch((err) => showError(err.message)); // unread counts too
  };
  $("wa-confirm").showModal();
}

$("wa-cancel").onclick = () => $("wa-confirm").close();
$("wa-search-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("wa-search"), async () => {
    const query = $("wa-query").value.trim();
    if (!query) return $("wa-results").replaceChildren();
    const { results } = await waCall("search", { query });
    $("wa-results").replaceChildren(...(results.length ? results.map((m) => {
      const el = node("button", "wa-msg result");
      el.type = "button";
      el.append(node("span", "task-meta", `${m.account_label} · ${m.chat_name} · ${m.sender} · ${m.time}`), node("span", "", m.text));
      el.onclick = () => openWaChat(m.account, m.chat).catch((err) => showError(err.message));
      return el;
    }) : [node("p", "empty", "Nothing found in the conversations you've allowed.")]));
  });
};
$("tab-whatsapp").onclick = () => showView("whatsapp");
