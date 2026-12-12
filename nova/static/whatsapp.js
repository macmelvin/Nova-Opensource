/* WhatsApp tab. Message text is only ever inserted with textContent: no HTML, no links. */
let waAccounts = [];
let waSettingsOpen; // undefined until the first draw
let waAllOpen = false;
let waTemp = null; // {account, chat} ticked only because you clicked it to read: closing it unticks it again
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

async function drawBridge() {
  const area = $("wa-bridge");
  let b;
  try { b = await send("POST", "/api/wa/bridgestatus", {}).then((r) => r.json()); }
  catch (err) { area.replaceChildren(); return; }
  const card = node("div", "wa-account");
  card.append(node("h3", "", "Real WhatsApp accounts (optional, off until you add one)"),
    node("p", "warn", `Risk: ${b.risk}`),
    node("p", "task-meta", "NOVA does not pair for you. Set up the bridge yourself (steps in docs/WHATSAPP-BRIDGE.md), scan its QR code in WhatsApp › Linked devices, then add the account here. Never point NOVA at another program's bridge: NOVA only uses the folders below."));
  for (const s of b.slots) {
    const row = node("div", "wa-row");
    row.append(node("b", "", s.name || s.label), node("span", "task-meta", s.restricted
      ? " · view only: NOVA does not read, store, summarise or send for this account" : (s.restricted_by_default ? " · read and reply switched on by you" : "")));
    card.append(row);
    if (s.added) {
      card.append(node("p", "task-meta", `Bridge folder: ${s.folder} · port ${s.port} · ${s.store_found ? "bridge store found" : "waiting for the bridge to create its store"}`),
        waButton(`Remove ${s.label}`, async () => { await send("POST", "/api/wa/bridgeremove", { slot: s.id }); await loadWhatsApp(); }));
      const nameBox = suKeep(`wa-name:${s.id}`, bkInput("text", s.name || "", { placeholder: `Name for ${s.label}, e.g. its number`, maxLength: 40, autocomplete: "off" }));
      card.append(nameBox, waButton("Rename", async () => {
        try { await send("POST", "/api/wa/bridgerename", { slot: s.id, name: nameBox.value }); delete suDraft[`wa-name:${s.id}`]; await loadWhatsApp(); }
        catch (err) { showError(err.message); }
      }));
      if (s.restricted_by_default) {
        const code2 = suKeep(`wa-acode:${s.id}`, bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
        if (s.access) {
          card.append(node("p", "task-meta", "NOVA can read the chats you tick on this account, summarise them with local Qwen, and send replies you confirm."),
            code2, waButton(`Return ${s.label} to view only`, async () => {
              try { await send("POST", "/api/wa/bridgeaccess", { slot: s.id, allow: false, passcode: code2.value }); delete suDraft[`wa-acode:${s.id}`]; await loadWhatsApp(); }
              catch (err) { code2.value = ""; showError(err.message); }
            }));
        } else {
          const [ackWrap2, ack2] = suKeepBox(`wa-aack:${s.id}`, bkCheck("I want NOVA to read the chats I tick on this account and draft replies I confirm. Its chats are processed by local Qwen only.", false));
          const phrase2 = suKeep(`wa-aphrase:${s.id}`, bkInput("text", "", { placeholder: `Type: ${s.access_phrase}`, autocomplete: "off" }));
          card.append(node("p", "task-meta", `${s.label} is view only until you switch this on. Switching it off again deletes what NOVA kept for it.`),
            ackWrap2, code2, phrase2, waButton(`Allow NOVA to read and reply on ${s.label}`, async () => {
              try {
                await send("POST", "/api/wa/bridgeaccess", { slot: s.id, allow: true, risk_ack: ack2.checked, passcode: code2.value, confirm: phrase2.value });
                for (const k of ["acode", "aack", "aphrase"]) delete suDraft[`wa-${k}:${s.id}`];
                await loadWhatsApp();
              } catch (err) { code2.value = ""; delete suDraft[`wa-acode:${s.id}`]; showError(err.message); }
            }));
        }
      }
      continue;
    }
    const port = suKeep(`wa-port:${s.id}`, bkInput("number", "", { placeholder: "Bridge port, e.g. 18081 (not 8080)" }));
    const [ackWrap, ack] = suKeepBox(`wa-ack:${s.id}`, bkCheck("I accept that WhatsApp may suspend this number.", false));
    const code = suKeep(`wa-code:${s.id}`, bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    const phrase = suKeep(`wa-phrase:${s.id}`, bkInput("text", "", { placeholder: `Type: ${s.phrase}`, autocomplete: "off" }));
    card.append(node("p", "task-meta", `Folder for its bridge: ${s.folder}`), port, ackWrap, code, phrase,
      waButton(`Add ${s.label}`, async () => {
        try {
          await send("POST", "/api/wa/bridgeadd", { slot: s.id, port: Number(port.value), risk_ack: ack.checked,
                                                     passcode: code.value, confirm: phrase.value });
          for (const k of ["port", "ack", "code", "phrase"]) delete suDraft[`wa-${k}:${s.id}`];
          await loadWhatsApp();
        } catch (err) { code.value = ""; delete suDraft[`wa-code:${s.id}`]; showError(err.message); }
      }));
  }
  const note = node("div", "wa-account");
  let n = {};
  try { n = await waCall("notifystatus"); } catch (err) { n = {}; }
  note.append(node("h3", "", "Notifications"),
    node("p", "task-meta", "A macOS notification when a chat you ticked gets a new message, while NOVA is open and unlocked. Account 2 is never included. A notification banner cannot take a reply: use Quick reply below, which drafts for you to check and confirm."));
  const row = node("div", "row");
  for (const [id, label] of [["off", "Off"], ["private", "Private (chat name only)"], ["full", "Full (shows the start of the message)"]]) {
    const b = waButton(label + (n.notify === id ? " ✓" : ""), async () => { await waCall("notifyset", { mode: id }); await drawBridge(); });
    if (n.notify === id) b.disabled = true;
    row.append(b);
  }
  note.append(row);
  // Setup, risk text, names, access and notifications live in one folded panel so the page stays about messages.
  const details = document.createElement("details");
  details.className = "wa-settings";
  const summary = document.createElement("summary");
  summary.textContent = "Account settings, names and notifications";
  details.append(summary, card, note);
  details.open = waSettingsOpen === undefined ? !b.slots.some((s) => s.added) : waSettingsOpen;
  details.ontoggle = () => { waSettingsOpen = details.open; };
  area.replaceChildren(details);
}

async function loadWhatsApp() {
  drawBridge();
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
  $("wa-badge").hidden = !data.synthetic;
  const chip = document.querySelector("#tab-whatsapp .chip"); if (chip) chip.hidden = !data.synthetic;
  $("wa-note").textContent = data.synthetic ? "Made-up messages. No real number is connected and nothing is sent."
    : "Real accounts through your own bridge. NOVA reads only the conversations you tick and sends only what you confirm.";
  $("wa-ready").hidden = false;
  $("wa-accounts").after($("wa-chat"));  // park the thread outside the list while it is redrawn
  $("wa-accounts").replaceChildren(...waAccounts.map(accountBox));
  placeWaChat();
}

// The open conversation sits right under the account it belongs to, not under the last account.
function placeWaChat() {
  const pane = $("wa-chat");
  const box = waOpen && document.querySelector(`[data-wa-account="${waOpen.account}"]`);
  if (box) box.after(pane); else $("wa-accounts").after(pane);
}

function accountBox(account) {
  const box = node("div", "wa-account");
  box.dataset.waAccount = account.id;
  box.append(node("h3", "", account.label));
  if (account.number === "bridge not started") box.append(node("p", "warn", "Bridge not running. Start it in its Terminal tab."));
  if (account.restricted) {
    box.append(node("p", "task-meta", "View only. NOVA does not read, store, summarise or send for this account."));
    return box;
  }
  if (!account.chats.length) box.append(node("p", "task-meta", "No conversations yet. The bridge has to be installed, running and linked first."));
  const quiet = (c) => !c.unread;  // only unread chats are listed
  if (account.chats.length && account.chats.every(quiet)) box.append(node("p", "task-meta", "No new messages."));
  const chatRow = (chat) => {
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
    // Clicking a chat is your decision to let NOVA read it: it ticks the chat and opens the thread.
    const open = waButton(chat.name + (chat.group ? " (group)" : ""), async () => {
      if (waOpen && !(waOpen.account === account.id && waOpen.chat === chat.id)) await waClose();  // the one you left
      if (!chat.selected) {
        await waCall("select", { account: account.id, chat: chat.id, allowed: true });
        waTemp = { account: account.id, chat: chat.id };
        await loadWhatsApp();
      }
      await openWaChat(account.id, chat.id);  // opening marks it read
      await loadWhatsApp();
      $("wa-chat").scrollIntoView({ block: "start", behavior: "smooth" });
    });
    open.title = chat.selected ? "Open this conversation" : "Open this conversation (this also lets NOVA read it; untick to stop)";
    row.append(allow, open, node("span", "note", chat.unread ? `${chat.unread} unread` : ""));
    return row;
  };
  for (const chat of account.chats) if (!quiet(chat)) box.append(chatRow(chat));
  // Every conversation is still here when you want to read its history: folded away so the page stays short.
  if (account.chats.length) {
    const all = node("details", "wa-settings");
    all.open = waAllOpen;
    all.addEventListener("toggle", () => { waAllOpen = all.open; });
    all.append(node("summary", "", `All chats (${account.chats.length}) · click one to read its history`));
    const filter = node("input");
    filter.placeholder = "Find a chat by name";
    filter.setAttribute("aria-label", "Find a chat by name");
    const list = node("div");
    const fill = () => {
      const q = filter.value.trim().toLowerCase();
      list.replaceChildren(...account.chats.filter((c) => !q || c.name.toLowerCase().includes(q)).slice(0, 200).map(chatRow));
    };
    filter.oninput = fill;
    fill();
    // Tick or untick every chat shown (use the name filter to pick a few). Ticking lets NOVA read them, so it asks first.
    const shown = () => {
      const q = filter.value.trim().toLowerCase();
      return account.chats.filter((c) => !q || c.name.toLowerCase().includes(q)).map((c) => c.id);
    };
    const bulk = node("div", "row");
    const tickAll = waButton("Tick all", async () => {
      const ids = shown();
      bulk.parentNode.querySelector(".wa-bulk-ask")?.remove();  // only ever one question on screen
      const sure = node("div", "wa-draft wa-bulk-ask");
      sure.append(node("p", "warn", `Let NOVA read ${ids.length} conversation(s) on ${account.label}? NOVA still sends nothing without you.`));
      const row = node("div", "row");
      row.append(waButton("Yes, tick them", async () => {
        sure.firstChild.textContent = `Ticking ${ids.length} conversation(s)…`;
        await waCall("selectmany", { account: account.id, chats: ids, allowed: true });
        waAllOpen = true;
        await loadWhatsApp();
        showError("");
      }),
        waButton("Cancel", async () => { sure.remove(); }));
      sure.append(row);
      bulk.after(sure);
    });
    const untickAll = waButton("Untick all", async () => {
      await waCall("selectmany", { account: account.id, chats: shown(), allowed: false });
      if (waOpen?.account === account.id) { waOpen = null; $("wa-chat").replaceChildren(); }
      await loadWhatsApp();
    });
    bulk.append(tickAll, untickAll);
    all.append(filter, bulk, list);
    box.append(all);
  }
  return box;
}

// Close the open conversation. If only your click ticked it, it is unticked again (a tick you made yourself stays).
async function waClose() {
  const open = waOpen;
  waOpen = null;
  $("wa-chat").replaceChildren();
  if (open && waTemp && waTemp.account === open.account && waTemp.chat === open.chat) {
    waTemp = null;
    await waCall("select", { account: open.account, chat: open.chat, allowed: false });
  }
  await loadWhatsApp();
}

async function openWaChat(accountId, chatId) {
  const data = await waCall("messages", { account: accountId, chat: chatId });
  waOpen = { account: accountId, chat: chatId };
  placeWaChat();
  const { account, chat } = waName(accountId, chatId);
  const ids = { account: accountId, chat: chatId };
  const pane = $("wa-chat");
  pane.replaceChildren(node("h3", "", `${chat.name} — on ${account.label}`));
  pane.append(waButton("Close", () => waClose()));
  // Type and send straight away (what you type is the exact text sent). Newest messages come first.
  const reply = node("input");
  reply.placeholder = "Type your reply and press Send";
  reply.maxLength = 2000;
  reply.setAttribute("aria-label", "Your reply");
  const sendNow = waButton("Send", async () => {
    const text = reply.value.trim();
    if (!text) return;
    sendNow.disabled = true;  // one press, one message
    try {
      const draft = await waCall("compose", { ...ids, text });
      const target = { ...ids, draft: draft.id };
      const preview = await waCall("approve", { ...target, text: draft.text });
      await waCall("send", { ...target, text: preview.text, approval: preview.approval });
      showError("");
    } catch (err) { showError(err.message); }
    await loadWhatsApp().catch((err) => showError(err.message));
    await openWaChat(accountId, chatId).catch((err) => showError(err.message));
  });
  reply.onkeydown = (event) => { if (event.key === "Enter") { event.preventDefault(); sendNow.click(); } };
  const wish = reply;  // used by drafts made earlier
  pane.append(reply, sendNow);
  // Deleting removes this computer's saved copy only (not the phone, not WhatsApp), so it asks twice.
  const del = waButton("Delete messages…", async () => {
    const sure = node("div", "wa-draft");
    sure.append(node("p", "warn", `Delete all ${data.messages.length} saved messages in this conversation from this computer, and the drafts for it? This cannot be undone. Your phone and WhatsApp are not affected.`));
    const row = node("div", "row");
    row.append(waButton("Yes, delete", async () => {
      await waCall("delete", { ...ids, confirm: true });
      waOpen = null;
      $("wa-chat").replaceChildren();
      await loadWhatsApp();
    }), waButton("Keep them", async () => { sure.remove(); del.hidden = false; }));
    sure.append(row);
    del.hidden = true;
    del.after(sure);
  });
  pane.append(del);
  // Sent messages already show below as yours, so only drafts that still need attention are listed.
  for (const draft of data.drafts.slice().reverse()) if (draft.status !== "sent") pane.append(draftBox(draft, ids, wish));
  for (const m of data.messages.slice().reverse()) {
    const el = node("div", `wa-msg${m.mine ? " mine" : ""}`);
    el.append(node("div", "note", `${m.sender} · ${m.time}`), node("div", "", m.text));
    if (m.hidden_from_ai) el.append(node("div", "warn", "Contains text aimed at an AI. That part is hidden from Qwen."));
    pane.append(el);
  }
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
