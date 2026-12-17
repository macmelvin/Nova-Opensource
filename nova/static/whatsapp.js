/* WhatsApp tab. Message text is only ever inserted with textContent: no HTML, no links. */
let waAccounts = [];
let waSettingsOpen; // undefined until the first draw
let waAllOpen = false;
const waTemp = {}; // account -> chat ticked only because you clicked it to read: closing it unticks it again
const waOpen = {}; // account -> the conversation on screen in that account's column
const waCols = new Map(); // account -> {box, list, pane}: one column per account, side by side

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

const WA_STATES = {
  off: "Not connected.", starting: "Starting…", connecting: "Connecting…", connected: "Connected.",
  waiting_qr: "On your phone: WhatsApp › Settings › Linked devices › Link a device, then scan this code.",
  disconnected: "Lost the connection. Reconnecting…", logged_out: "Your phone unlinked NOVA. Press Connect to link it again.",
  expired: "The code expired. Press Connect for a new one.", error: "Could not link.",
  older: "A bridge you started earlier is still running for this account.",
};
let waLinkTimer = null;

function waLink(s) {
  const box = node("div", "wa-link");
  const link = s.link || { state: "off" };
  box.append(node("p", link.state === "connected" ? "task-meta" : "warn", WA_STATES[link.state] || link.state));
  if (link.state === "error" && link.detail) box.append(node("p", "warn", link.detail));
  if (link.qr) {
    const image = node("img", "wa-qr");
    image.alt = "WhatsApp linking code";
    image.src = `/api/wa/qr?slot=${s.id}&t=${Date.now()}`;
    box.append(image);
  }
  if (link.code) box.append(node("p", "", `On your phone choose “Link with phone number instead” and type: ${link.code}`));
  const call = (operation, body) => async () => {
    try { await send("POST", `/api/wa/${operation}`, Object.assign({ slot: s.id }, body())); await drawBridge(); }
    catch (err) { showError(err.message); await drawBridge(); }
  };
  if (link.running) {
    box.append(waButton("Disconnect", call("bridgedisconnect", () => ({}))));
    if (link.state !== "connected") box.append(waButton("New code", call("bridgeconnect", () => ({}))));
  } else if (link.state === "older") {
    box.append(waButton("Take over", call("bridgeconnect", () => ({ replace: true }))));
  } else {
    const number = suKeep(`wa-number:${s.id}`, bkInput("tel", "", { placeholder: "Optional: phone number to get a code instead of QR", autocomplete: "off" }));
    box.append(number, waButton("Connect", call("bridgeconnect", () => ({ number: number.value }))));
  }
  return box;
}

async function drawBridge() {
  const area = $("wa-bridge");
  let b;
  try { b = await send("POST", "/api/wa/bridgestatus", {}).then((r) => r.json()); }
  catch (err) { area.replaceChildren(); return; }
  const card = node("div", "wa-account");
  card.append(node("h3", "", "Real WhatsApp accounts (optional, off until you add one)"),
    node("p", "warn", `Risk: ${b.risk}`),
    node("p", "task-meta", "Add an account, press Connect, then scan the QR code in WhatsApp › Settings › Linked devices. Everything stays on this computer."));
  if (!b.program) card.append(node("p", "warn", "This copy of NOVA has no WhatsApp connector inside it. Install the latest Personal edition."));
  if (!b.risk_accepted) {
    // Nothing can be added or connected until this is ticked and the passcode given (the server checks both too).
    const [ackWrap, ack] = suKeepBox("wa-risk-ack", bkCheck(b.accept, false));
    const code = suKeep("wa-risk-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    card.append(node("p", "warn", "You must accept this before NOVA will add or connect any WhatsApp account."), ackWrap, code,
      waButton("Accept and continue", async () => {
        try {
          await send("POST", "/api/wa/bridgeriskaccept", { risk_ack: ack.checked, passcode: code.value });
          delete suDraft["wa-risk-ack"]; delete suDraft["wa-risk-code"];
          await loadWhatsApp();
        } catch (err) { code.value = ""; delete suDraft["wa-risk-code"]; showError(err.message); }
      }));
    area.replaceChildren(card);
    return;
  }
  for (const s of b.slots) {
    const row = node("div", "wa-row");
    row.append(node("b", "", s.name || s.label), node("span", "task-meta", s.restricted
      ? " · paused: NOVA does not read, store, summarise or send for this account" : (s.pausable ? " · read by NOVA, you can pause it" : "")));
    card.append(row);
    if (s.added) {
      card.append(waLink(s), waButton(`Remove ${s.label}`, async () => { await send("POST", "/api/wa/bridgeremove", { slot: s.id }); await loadWhatsApp(); }));
      const nameBox = suKeep(`wa-name:${s.id}`, bkInput("text", s.name || "", { placeholder: `Name for ${s.label}, e.g. its number`, maxLength: 40, autocomplete: "off" }));
      card.append(nameBox, waButton("Rename", async () => {
        try { await send("POST", "/api/wa/bridgerename", { slot: s.id, name: nameBox.value }); delete suDraft[`wa-name:${s.id}`]; await loadWhatsApp(); }
        catch (err) { showError(err.message); }
      }));
      if (s.pausable) {
        const code2 = suKeep(`wa-acode:${s.id}`, bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
        const pauseOrResume = s.access ? "Pause" : "Resume";
        card.append(node("p", "task-meta", s.access
          ? `NOVA reads ${s.label}. Pausing stops reading and deletes what NOVA kept for it.`
          : `NOVA has paused reading ${s.label}. Resuming starts reading it again.`),
          code2, waButton(`${pauseOrResume} reading ${s.label}`, async () => {
            try { await send("POST", "/api/wa/bridgeaccess", { slot: s.id, allow: !s.access, passcode: code2.value }); delete suDraft[`wa-acode:${s.id}`]; await loadWhatsApp(); }
            catch (err) { code2.value = ""; showError(err.message); }
          }));
      }
      continue;
    }
    const [ackWrap, ack] = suKeepBox(`wa-ack:${s.id}`, bkCheck("I accept that WhatsApp may suspend this number.", false));
    const code = suKeep(`wa-code:${s.id}`, bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    const phrase = suKeep(`wa-phrase:${s.id}`, bkInput("text", "", { placeholder: `Type: ${s.phrase}`, autocomplete: "off" }));
    card.append(ackWrap, code, phrase,
      waButton(`Add ${s.label}`, async () => {
        try {
          await send("POST", "/api/wa/bridgeadd", { slot: s.id, risk_ack: ack.checked,
                                                     passcode: code.value, confirm: phrase.value });
          for (const k of ["ack", "code", "phrase"]) delete suDraft[`wa-${k}:${s.id}`];
          await loadWhatsApp();
        } catch (err) { code.value = ""; delete suDraft[`wa-code:${s.id}`]; showError(err.message); }
      }));
  }
  clearTimeout(waLinkTimer);
  if (b.slots.some((s) => s.link?.running && s.link.state !== "connected")) {
    waLinkTimer = setTimeout(() => { if (!$("whatsapp-view").hidden && !suTyping()) drawBridge(); }, 2500);
  }
  const note = node("div", "wa-account");
  let n = {};
  try { n = await waCall("notifystatus"); } catch (err) { n = {}; }
  note.append(node("h3", "", "Notifications"),
    node("p", "task-meta", "A macOS notification when a chat you ticked gets a new message, while NOVA is open and unlocked. Paused accounts are never included. A notification banner cannot take a reply: use Quick reply below, which drafts for you to check and confirm."));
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

let waFilter = "unread"; // "unread" | "waiting" | "all"

// `settings` false refreshes only the chats: clicking around must not rebuild Account settings each time.
async function loadWhatsApp(settings = true) {
  if (settings) drawBridge();
  let data;
  try { data = await (await api("/api/wa")).json(); }
  catch (err) {
    $("wa-ready").hidden = true;
    $("wa-results").replaceChildren();
    $("wa-accounts").replaceChildren(node("p", "empty", err.message));
    waCols.clear();
    return;
  }
  waAccounts = data.accounts;
  waFillNewChatAccounts();
  $("wa-badge").hidden = !data.synthetic;
  const chip = document.querySelector("#tab-whatsapp .chip"); if (chip) chip.hidden = !data.synthetic;
  $("wa-note").textContent = data.synthetic ? "Made-up messages. No real number is connected and nothing is sent."
    : "Real accounts through your own bridge. NOVA reads only the conversations you open and sends only what you send.";
  $("wa-ready").hidden = false;
  drawWaList();
  for (const account of waAccounts) {
    if (account.restricted) delete waOpen[account.id];
    if (!waOpen[account.id]) waPlaceholder(account.id);
  }
}

function waColumn(id) {
  if (!waCols.has(id)) {
    const box = node("section", "wa-col");
    const list = node("aside", "wa-side");
    const pane = node("div", "wa-main");
    box.append(list, pane);
    waCols.set(id, { box, list, pane });
  }
  return waCols.get(id);
}

function waPlaceholder(id) {
  const account = waAccounts.find((a) => a.id === id);
  waColumn(id).pane.replaceChildren(node("div", "wa-empty", account?.restricted
    ? "NOVA has paused reading this account. Resume it in Account settings below."
    : "Click a chat to read it. Your reply goes out when you press Send."));
}

// The chat list on the left: avatars, names and unread badges. No message text is shown for chats you have not opened.
// The number of chats with something unread, on the sidebar button, so you see it from any page.
function waSideCount(accounts) {
  const tab = $("tab-whatsapp");
  const count = accounts.reduce((sum, a) => sum + a.chats.filter((c) => c.unread).length, 0);
  let badge = tab.querySelector(".wa-badge-count");
  if (!count) { if (badge) badge.remove(); return; }
  if (!badge) { badge = node("span", "wa-badge-count"); tab.append(badge); }
  badge.textContent = count > 99 ? "99+" : String(count);
  badge.title = `${count} unread chat${count === 1 ? "" : "s"}`;
}

function drawWaList() {
  waSideCount($("wa-badge").hidden ? waAccounts : []);  // no count for made-up demo chats
  $("wa-f-unread").classList.toggle("on", waFilter === "unread");
  $("wa-f-waiting").classList.toggle("on", waFilter === "waiting");
  $("wa-f-groups").classList.toggle("on", waFilter === "groups");
  $("wa-f-all").classList.toggle("on", waFilter === "all");
  const boxes = waAccounts.map((account) => {
    const column = waColumn(account.id);
    const top = column.list.scrollTop;
    column.list.replaceChildren(accountBox(account));
    column.list.scrollTop = top;
    return column.box;
  });
  // Columns are only moved when the set of accounts changes, so an open conversation keeps its place.
  const area = $("wa-accounts");
  if (area.children.length !== boxes.length || boxes.some((box, i) => area.children[i] !== box)) area.replaceChildren(...boxes);
}
$("wa-f-unread").onclick = () => { waFilter = "unread"; drawWaList(); };
$("wa-f-waiting").onclick = () => { waFilter = "waiting"; drawWaList(); };
$("wa-f-groups").onclick = () => { waFilter = "groups"; drawWaList(); };
$("wa-f-all").onclick = () => { waFilter = "all"; drawWaList(); };
$("wa-filter").oninput = () => drawWaList();

function waAvatar(name) {
  const letters = (String(name).match(/[\p{L}\p{N}]/gu) || ["#"]).slice(0, 2).join("").toUpperCase();
  const el = node("span", "wa-avatar", letters);
  let hue = 0;
  for (const ch of String(name)) hue = (hue * 31 + ch.codePointAt(0)) % 360;
  el.style.background = `hsl(${hue} 42% 46%)`;
  return el;
}

function accountBox(account) {
  const box = node("div", "wa-account");
  box.dataset.waAccount = account.id;
  const head = node("div", "wa-acc-head");
  head.append(node("h3", "", account.label));
  box.append(head);
  if (account.number === "bridge not started") box.append(node("p", "warn", "Not connected. Open Account settings below and press Connect."));
  if (account.restricted) {
    box.append(node("p", "task-meta", "Paused. NOVA does not read, store, summarise or send for this account."));
    return box;
  }
  if (!account.chats.length) { box.append(node("p", "task-meta", "No conversations yet. Connect the account and link your phone first.")); return box; }
  const q = $("wa-filter").value.trim().toLowerCase();
  const shown = account.chats.filter((c) => (waFilter === "all" || (waFilter === "waiting" ? c.waiting : waFilter === "groups" ? c.group : c.unread)) && (!q || c.name.toLowerCase().includes(q)));
  // Tick or untick what is shown. Ticking lets NOVA read those chats, so it asks first.
  const more = node("details", "wa-more");
  more.append(node("summary", "", "⋯"));
  const menu = node("div", "wa-menu");
  menu.append(waButton("Tick all shown", async () => {
    menu.querySelector(".wa-bulk-ask")?.remove();
    const sure = node("div", "wa-draft wa-bulk-ask");
    sure.append(node("p", "warn", `Let NOVA read ${shown.length} conversation(s) on ${account.label}? NOVA sends nothing without you.`));
    const row = node("div", "row");
    row.append(waButton("Yes, tick them", async () => {
      sure.firstChild.textContent = `Ticking ${shown.length} conversation(s)…`;
      await waCall("selectmany", { account: account.id, chats: shown.map((c) => c.id), allowed: true });
      await loadWhatsApp();
    }), waButton("Cancel", async () => { sure.remove(); }));
    sure.append(row);
    menu.append(sure);
  }), waButton("Untick all shown", async () => {
    await waCall("selectmany", { account: account.id, chats: shown.map((c) => c.id), allowed: false });
    if (waOpen[account.id]) { delete waOpen[account.id]; waPlaceholder(account.id); }
    await loadWhatsApp();
  }));
  more.append(menu);
  head.append(more);
  if (!shown.length) box.append(node("p", "task-meta", waFilter === "unread" ? "No new messages." : waFilter === "waiting" ? "Nobody is waiting for a reply." : "No chats found."));
  for (const chat of shown.slice(0, 300)) box.append(chatItem(account, chat));
  return box;
}

function chatItem(account, chat) {
  const active = waOpen[account.id] === chat.id;
  const item = node("button", `wa-item${active ? " active" : ""}`);
  item.type = "button";
  item.title = "Open this conversation (NOVA reads it only while it is open)";
  const text = node("span", "wa-item-name", chat.name + (chat.group ? " (group)" : ""));
  item.append(waAvatar(chat.name), text);
  if (chat.unread) item.append(node("span", "wa-badge-count", String(chat.unread)));
  // Opening is your decision to let NOVA read it: it ticks the chat, shows the thread and marks it read.
  item.onclick = () => waRun(item, async () => {
    if (waOpen[account.id] && waOpen[account.id] !== chat.id) await waClose(account.id, false);  // the one you left
    if (!chat.selected) {
      await waCall("select", { account: account.id, chat: chat.id, allowed: true });
      waTemp[account.id] = chat.id;
    }
    await openWaChat(account.id, chat.id);  // opening marks it read
    await loadWhatsApp(false);
  });
  return item;
}

// Close an account's open conversation. If only your click ticked it, it is unticked again (a tick you made stays).
async function waClose(accountId, refresh = true) {
  const chat = waOpen[accountId];
  delete waOpen[accountId];
  waPlaceholder(accountId);
  if (chat && waTemp[accountId] === chat) {
    delete waTemp[accountId];
    await waCall("select", { account: accountId, chat, allowed: false });
  }
  if (refresh) await loadWhatsApp(false);
}

const waDay = (stamp) => String(stamp).slice(0, 10);
function waDayLabel(day) {
  const d = new Date();
  const iso = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  const yesterday = new Date(d.getTime() - 86400000);
  return day === iso(d) ? "Today" : day === iso(yesterday) ? "Yesterday" : day;
}

// Pictures, video and voice notes. Nothing is fetched until you press Show, and only those three kinds are ever shown.
const WA_KIND = { image: "Photo", video: "Video", audio: "Voice note", document: "File" };
const waKb = (bytes) => bytes ? ` · ${bytes > 1048576 ? (bytes / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(bytes / 1024)) + " KB"}` : "";
const waQuery = (values) => new URLSearchParams(values).toString();

function waMediaElement(kind, url) {
  const el = node(kind === "image" ? "img" : kind === "video" ? "video" : "audio", "wa-media");
  if (kind !== "image") el.controls = true;
  else el.alt = "Picture";
  el.src = url;
  return el;
}

function waMedia(message, ids) {
  const box = node("div", "wa-media-box");
  const info = message.media;
  if (info.type === "document") {
    box.append(node("div", "task-meta", `File: ${info.name}. NOVA does not open files from chats.`));
    return box;
  }
  const show = button(`${WA_KIND[info.type]} · Show${waKb(info.size)}`, () => {
    const element = waMediaElement(info.type, `/api/wa/file?${waQuery({ ...ids, id: message.id })}`);
    element.onerror = () => { element.replaceWith(node("div", "warn", "Could not load this. Is the bridge running?")); };
    show.replaceWith(element);
  });
  box.append(show);
  return box;
}

// Choose a file, or record a voice note. Either becomes a draft: you still review it and press Send.
async function waUpload(ids, blob, name, voice) {
  const query = waQuery({ ...ids, name, voice: voice ? "1" : "0" });
  await (await api(`/api/wa/attach?${query}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: blob })).json();
  await openWaChat(ids.account, ids.chat);
}

function waRecorder(ids, micButton) {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { micButton.hidden = true; return; }
  let recorder = null;
  micButton.onclick = async () => {
    if (recorder) { recorder.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      recorder = new MediaRecorder(stream);
      recorder.ondataavailable = (event) => chunks.push(event.data);
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        const type = recorder.mimeType;
        recorder = null;
        micButton.textContent = "🎙";
        micButton.classList.remove("recording");
        if (!chunks.length) return;
        try { await waUpload(ids, new Blob(chunks, { type }), "voice note", true); showError(""); }
        catch (err) { showError(err.message); }
      };
      recorder.start();
      micButton.textContent = "⏹";
      micButton.classList.add("recording");
      micButton.title = "Press again to stop. You can listen and review before it is sent.";
    } catch { showError("NOVA could not use the microphone. Allow it for NOVA in System Settings."); }
  };
}

const WA_EMOJIS = ["😀", "😂", "🤣", "😊", "😍", "😘", "😎", "🤔", "😅", "😭", "😡", "😱", "🙄", "😴", "🥳", "🤗",
  "👍", "👎", "👌", "🙏", "👏", "💪", "🤝", "✌️", "❤️", "💔", "🔥", "🎉", "✅", "❌", "⭐", "☕"];

// Message text as plain text, except web addresses, which become links. Only http and https are linked;
// nothing opens by itself, and the link goes to a new tab with no link back to NOVA.
function waText(text) {
  const box = node("div", "wa-text");
  const pattern = /https?:\/\/[^\s<>"']+/g;
  let last = 0, match;
  while ((match = pattern.exec(text))) {
    const url = match[0].replace(/[.,;:!?)\]]+$/, "");
    box.append(document.createTextNode(text.slice(last, match.index)));
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = url;
    box.append(link);
    last = match.index + url.length;
    pattern.lastIndex = last;
  }
  box.append(document.createTextNode(text.slice(last)));
  return box;
}

// The emojis others (or you) put on a message, each shown once with how many.
function waReact(bubble, reactions = []) {
  const counts = new Map();
  for (const one of reactions) counts.set(one, (counts.get(one) || 0) + 1);
  const text = [...counts].map(([emoji, n]) => (n > 1 ? `${emoji} ${n}` : emoji)).join("  ");
  let line = bubble.querySelector(".wa-reactions");
  if (!text) { if (line) line.remove(); return; }
  if (!line) { line = node("div", "wa-reactions"); bubble.append(line); }
  line.textContent = text;
}

async function openWaChat(accountId, chatId) {
  const data = await waCall("messages", { account: accountId, chat: chatId });
  waOpen[accountId] = chatId;
  const { account, chat } = waName(accountId, chatId);
  const ids = { account: accountId, chat: chatId };
  const pane = waColumn(accountId).pane;

  // Header: who it is, which of your numbers it is on, and Close.
  const header = node("div", "wa-main-head");
  const who = node("div", "wa-who");
  who.append(node("strong", "", chat.name), node("span", "task-meta", `on ${account.label}`));
  const tools = node("div", "wa-head-tools");
  const del = waButton("🗑", async () => {
    const sure = node("div", "wa-draft");
    sure.append(node("p", "warn", `Delete all ${data.messages.length} saved messages in this conversation from this computer, and the drafts for it? This cannot be undone. Your phone and WhatsApp are not affected.`));
    const row = node("div", "row");
    row.append(waButton("Yes, delete", async () => {
      await waCall("delete", { ...ids, confirm: true });
      delete waOpen[accountId]; delete waTemp[accountId];
      waPlaceholder(accountId);
      await loadWhatsApp();
    }), waButton("Keep them", async () => { sure.remove(); }));
    sure.append(row);
    header.after(sure);
  });
  const close = waButton("✕", () => waClose(accountId));
  for (const [el, label] of [[del, "Delete messages…"], [close, "Close"]]) { el.title = label; el.setAttribute("aria-label", label); }
  tools.append(del, close);
  header.append(waAvatar(chat.name), who, tools);

  // Thread: oldest at the top, newest at the bottom, like WhatsApp.
  const thread = node("div", "wa-thread");
  thread.waChat = chatId;
  thread.waShown = new Map();  // message id -> bubble on screen, so a refresh only adds what is new
  thread.waDay = "";
  thread.waAdd = (messages) => {
    let added = 0;
    for (const m of messages) {
      if (thread.waShown.has(m.id)) { waReact(thread.waShown.get(m.id), m.reactions); continue; }
      if (!thread.waShown.size) thread.replaceChildren();  // drops the "no saved messages" line
      added++;
      const day = waDay(m.time);
      if (day !== thread.waDay) { thread.append(node("div", "wa-day", waDayLabel(day))); thread.waDay = day; }
      const bubble = node("div", `wa-bubble ${m.mine ? "out" : "in"}`);
      if (chat.group && !m.mine) bubble.append(node("div", "wa-from", m.sender));
      if (m.media) bubble.append(waMedia(m, ids));
      if (m.text) bubble.append(waText(m.text));
      if (m.text && !m.mine) {
        const found = waSuggestEvent(m.text, new Date(m.time));
        if (found) bubble.append(waButton(`Add to calendar: ${found.start.slice(0, 16)}`, () => openEventDialog(null, found)));
      }
      if (m.hidden_from_ai) bubble.append(node("div", "warn", "Contains text aimed at an AI. That part is hidden from Qwen."));
      bubble.append(node("div", "wa-time", String(m.time).slice(11, 16)));
      bubble.append(waActions(accountId, chatId, m));
      if (m.starred) bubble.classList.add("starred");
      bubble.onclick = (event) => {
        if (waSelection.on && !event.target.closest("button, a, details")) waToggleSelect(accountId, chatId, m.id, bubble);
      };
      if (waSelection.on && waSelection.ids.has(m.id)) bubble.classList.add("selected");
      waReact(bubble, m.reactions);
      thread.waShown.set(m.id, bubble);
      thread.append(bubble);
    }
    return added;
  };
  if (!thread.waAdd(data.messages)) thread.append(node("div", "wa-empty", "No saved messages in this conversation yet."));

  // Composer: type, press Enter or Send. What you type is exactly what is sent.
  const composer = node("div", "wa-composer");
  const reply = node("input");
  reply.placeholder = "Type a message";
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
  reply.onkeydown = (event) => { if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); sendNow.click(); } };
  const attach = button("📎", () => picker.click());
  attach.title = "Send a picture or video";
  attach.setAttribute("aria-label", "Attach a picture or video");
  const picker = node("input");
  picker.type = "file";
  picker.accept = "image/*,video/mp4,video/quicktime,.heic,audio/*,application/pdf,.pdf";
  picker.hidden = true;
  picker.onchange = async () => {
    const file = picker.files[0];
    picker.value = "";
    if (!file) return;
    try { await waUpload(ids, file, file.name, false); showError(""); } catch (err) { showError(err.message); }
  };
  const mic = button("🎙", () => {});
  mic.title = "Record a voice note";
  mic.setAttribute("aria-label", "Record a voice note");
  waRecorder(ids, mic);
  const emojis = node("div", "wa-emojis");
  emojis.hidden = true;
  for (const one of WA_EMOJIS) {
    emojis.append(button(one, () => { reply.setRangeText(one, reply.selectionStart, reply.selectionEnd, "end"); reply.focus(); }));
  }
  const smile = button("😊", () => { emojis.hidden = !emojis.hidden; reply.focus(); });
  smile.title = "Add an emoji";
  smile.setAttribute("aria-label", "Add an emoji");
  composer.append(smile, attach, mic, picker, reply, sendNow);

  pane.replaceChildren(header, thread);
  // Drafts that still need attention (failed or unclear) sit just above the box; sent ones are already in the thread.
  for (const draft of data.drafts.slice().reverse()) if (draft.status !== "sent") pane.append(draftBox(draft, ids, reply));
  pane.append(emojis, quickReplies(reply), composer);
  thread.scrollTop = thread.scrollHeight;
  reply.focus();
}

const WA_STATUS = { draft: "Draft, not sent", sending: "Sending…", sent: "Sent", failed: "Failed", unknown: "Unknown" };

function draftBox(draft, ids, wish) {
  const box = node("div", `wa-draft ${draft.status}`);
  box.append(node("div", "note", WA_STATUS[draft.status] + (draft.note ? ` — ${draft.note}` : "")));
  if (draft.attachment) {
    const kind = draft.attachment.kind;
    box.append(node("div", "task-meta", `${WA_KIND[kind]} · ${draft.attachment.name}${waKb(draft.attachment.size)}. Not sent until you review it and press Send.`));
    if (draft.status !== "sent" && kind !== "document") box.append(waMediaElement(kind, `/api/wa/staged?${waQuery({ ...ids, draft: draft.id })}`));
  }
  const text = node("textarea");
  text.value = draft.text;
  text.rows = 3;
  text.maxLength = 2000;
  text.placeholder = draft.attachment ? "Optional caption" : "";
  text.setAttribute("aria-label", draft.attachment ? "Caption" : "Reply text");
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
    ...(draft.attachment ? [] : [waButton("Regenerate", async () => {
      box.firstChild.textContent = "Writing…";
      await waCall("suggest", { ...target, wish: wish.value });
      await refresh();
    })]),
    waButton("Discard", async () => { await waCall("discard", target); await refresh(); }),
  );
  box.append(row);
  return box;
}

// The last step: shows the account, the recipient and the exact words.
function confirmWaSend(preview, target, done) {
  $("wa-from").textContent = preview.from;
  $("wa-to").textContent = preview.to + (preview.group ? " (a group: everyone in it will see this)" : "");
  $("wa-text").textContent = (preview.attachment
    ? `[${WA_KIND[preview.attachment.kind]}: ${preview.attachment.name}${waKb(preview.attachment.size)}]\n` : "") + preview.text;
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
function waNothingFound() {
  const ticked = waAccounts.map((a) => `${a.label}: ${(a.chats || []).filter((c) => c.selected).length}`).join(", ");
  return `Nothing found. Search looks only in chats you've ticked (${ticked}). Use ⋯ on an account to tick more.`;
}
$("wa-search-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("wa-search"), async () => {
    const query = $("wa-query").value.trim();
    if (!query) return $("wa-results").replaceChildren();
    const { results } = await waCall("search", { query });
    $("wa-results").replaceChildren(...(results.length ? results.map((m) => {
      const el = node("button", "wa-msg result");
      el.type = "button";
      el.append(node("span", "task-meta", `${m.account_label} · ${m.chat_name} · ${m.sender} · ${m.time}`), node("span", "", m.text || "[picture, video or voice note]"));
      el.onclick = () => openWaChat(m.account, m.chat).catch((err) => showError(err.message));
      return el;
    }) : [node("p", "empty", waNothingFound())]));
  });
};
$("tab-whatsapp").onclick = () => showView("whatsapp");

// New messages reach this computer on their own, so the screen has to look for them. Only while you can see NOVA,
// and always marked as "not you", so it never keeps NOVA unlocked. Away from this page only the sidebar count is
// kept up to date, less often.
let waChecking = false, waTick = 0;
async function waRefresh() {
  if (waChecking || document.hidden || !$("lock").hidden || $("tab-whatsapp").hidden) return;
  const here = !$("whatsapp-view").hidden && waAccounts.length > 0;
  if (!here && waTick++ % 3) return;
  waChecking = true;
  const idle = { "X-Nova-Idle": "1" };
  try {
    const data = await (await api("/api/wa", { headers: idle })).json();
    waSideCount(data.synthetic ? [] : data.accounts);
    if (!here) return;
    if (JSON.stringify(data.accounts) !== JSON.stringify(waAccounts)) {
      waAccounts = data.accounts;
      waFillNewChatAccounts();
      drawWaList();
    }
    for (const [account, chat] of Object.entries(waOpen)) {
      const thread = waColumn(account).pane.querySelector(".wa-thread");
      if (!thread || thread.waChat !== chat) continue;
      const fresh = await (await api("/api/wa/messages", { method: "POST",
        headers: { ...idle, "Content-Type": "application/json" }, body: JSON.stringify({ account, chat }) })).json();
      if (waOpen[account] !== chat || !thread.isConnected) continue;  // you moved on while it loaded
      const atEnd = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 60;
      if (thread.waAdd(fresh.messages) && atEnd) thread.scrollTop = thread.scrollHeight;
    }
  } catch { /* NOVA busy or restarting: the next look tries again */ }
  finally { waChecking = false; }
}
setInterval(waRefresh, 5000);
setTimeout(waRefresh, 1500);
document.addEventListener("visibilitychange", waRefresh);

// Hover over a picture in a chat to see it large. One floating copy, shown only while the pointer is over the picture.
let waZoom = null;
document.addEventListener("mouseover", (event) => {
  const picture = event.target.closest && event.target.closest(".wa-thread img.wa-media");
  if (!picture) return;
  if (!waZoom) {
    waZoom = node("img", "wa-zoom");
    waZoom.alt = "Picture, enlarged";
    document.body.append(waZoom);
  }
  waZoom.src = picture.src;
  waZoom.hidden = false;
});
document.addEventListener("mouseout", (event) => {
  const picture = event.target.closest && event.target.closest(".wa-thread img.wa-media");
  if (picture && waZoom) waZoom.hidden = true;
});


// Quick replies: saved phrases on this computer. Tapping one only fills the reply box; you still press Send.
const WA_QUICK_KEY = "nova.waQuickReplies";
const WA_QUICK_DEFAULT = ["Thanks, I'll get back to you.", "Yes, that works.", "Can we talk later?"];

function waQuickList() {
  try {
    const saved = JSON.parse(localStorage.getItem(WA_QUICK_KEY) || "null");
    return Array.isArray(saved) ? saved.filter((x) => typeof x === "string" && x) : WA_QUICK_DEFAULT.slice();
  } catch (err) { return WA_QUICK_DEFAULT.slice(); }
}

function waQuickSave(list) {
  localStorage.setItem(WA_QUICK_KEY, JSON.stringify(list.slice(0, 20)));
}

function quickReplies(replyBox) {
  const row = node("div", "wa-quick");
  const list = waQuickList();
  for (const phrase of list) {
    const chip = node("span", "wa-quick-chip");
    const use = waButton(phrase.length > 40 ? phrase.slice(0, 40) + "…" : phrase, () => {
      replyBox.value = phrase;
      replyBox.focus();
    });
    use.title = "Put this in the reply box. You still press Send.";
    const remove = waButton("×", () => { waQuickSave(waQuickList().filter((x) => x !== phrase)); row.replaceWith(quickReplies(replyBox)); });
    remove.setAttribute("aria-label", "Remove quick reply");
    chip.append(use, remove);
    row.append(chip);
  }
  const add = node("input");
  add.placeholder = "New quick reply";
  add.maxLength = 200;
  add.setAttribute("aria-label", "New quick reply");
  const save = waButton("Save quick reply", () => {
    const text = add.value.trim();
    if (!text) return;
    waQuickSave([...waQuickList(), text]);
    row.replaceWith(quickReplies(replyBox));
  });
  row.append(add, save);
  return row;
}

// Start a chat with a phone number. It opens an empty chat; nothing is sent until you approve a message in it.
function waFillNewChatAccounts() {
  const select = $("wa-new-account");
  const keep = select.value;
  select.replaceChildren(...waAccounts.filter((a) => !a.restricted && a.number !== "bridge not started").map((a) => {
    const option = node("option", "", a.label);
    option.value = a.id;
    return option;
  }));
  if (keep) select.value = keep;
}

async function startNewChat(accountId, number) {
  const chat = await waCall("newchat", { account: accountId, number });
  const account = waAccounts.find((a) => a.id === accountId);
  if (account && !account.chats.some((c) => c.id === chat.id)) {
    account.chats.unshift({ id: chat.id, name: chat.name, group: false, selected: true, unread: 0, waiting: false, preview: "", time: "" });
  }
  await openWaChat(accountId, chat.id);
}

$("wa-new-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("wa-new-start"), async () => {
    const accountId = $("wa-new-account").value;
    const number = $("wa-new-number").value.trim();
    if (!accountId || !number) return showError("Choose an account and type a phone number.");
    await startNewChat(accountId, number);
    $("wa-new-number").value = "";
  });
};

$("wa-find-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("wa-find-start"), async () => {
    const { results } = await waCall("findcontact", { query: $("wa-find-name").value.trim() });
    $("wa-find-results").replaceChildren(...(results.length ? results.map((r) => {
      const button = waButton(`${r.name} · ${r.number} (${r.label})`, () => startNewChat(r.account, r.number));
      return button;
    }) : [node("p", "task-meta", "No saved contact has that name. Type their number above instead.")]));
  });
};

// Finds a simple date and time in a message, such as "tomorrow 7pm", "Sat 3pm" or "20 Dec at 2:30pm".
// Only a suggestion: the calendar dialog still shows it and waits for you to save.
const WA_DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
function waSuggestEvent(text, base = new Date()) {
  const lower = String(text || "").toLowerCase();
  const time = lower.match(/\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/);
  if (!time) return null;
  let hour = Number(time[1]) % 12 + (time[3] === "pm" ? 12 : 0);
  const minute = Number(time[2] || 0);
  if (Number(time[1]) < 1 || Number(time[1]) > 12 || minute > 59) return null;
  const day = new Date(base.getFullYear(), base.getMonth(), base.getDate());
  let found = false;
  if (/\btoday\b/.test(lower)) found = true;
  if (/\b(tomorrow|tmr|tmrw)\b/.test(lower)) { day.setDate(day.getDate() + 1); found = true; }
  const weekday = lower.match(/\b(sun|mon|tue|wed|thu|fri|sat)[a-z]*\b/);
  if (!found && weekday) {
    const want = WA_DAYS.indexOf(weekday[1]);
    day.setDate(day.getDate() + ((want - day.getDay() + 7) % 7 || 7));
    found = true;
  }
  const dated = lower.match(/\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b/);
  if (!found && dated) {
    const month = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].indexOf(dated[2]);
    day.setMonth(month, Number(dated[1]));
    if (day < base) day.setFullYear(day.getFullYear() + 1);
    found = true;
  }
  if (!found) return null;
  const pad = (n) => String(n).padStart(2, "0");
  const start = `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())} ${pad(hour)}:${pad(minute)}`;
  const endHour = (hour + 1) % 24;
  const end = `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())} ${pad(endHour)}:${pad(minute)}`;
  return { title: String(text).replace(/\s+/g, " ").trim().slice(0, 60), start, end };
}

// Message actions: a "⋯" menu on each message. Anything that reaches a friend (delete for everyone, reactions)
// needs a second tap. Forwarding only fills the reply box: you still press Send yourself.
const WA_REACTIONS = ["👍", "❤️", "😂", "😮", "😢", "🙏"];
let waSelection = { on: false, account: "", chat: "", ids: new Set() };

function waButtonTwoStep(label, confirmLabel, action) {
  // The first tap asks; the second tap does it. No browser pop-up needed.
  let armed = false;
  const button = waButton(label, async () => {
    if (!armed) { armed = true; button.textContent = confirmLabel; return; }
    armed = false;
    await action();
  });
  return button;
}

function waActions(accountId, chatId, m) {
  const box = node("details", "wa-msg-actions");
  box.append(node("summary", "", "⋯"));
  const menu = node("div", "wa-menu");
  const ids = { account: accountId, chat: chatId, message: m.id };
  const refresh = () => openWaChat(accountId, chatId).catch((err) => showError(err.message));
  const act = (label, fn) => menu.append(waButton(label, async () => {
    try { await fn(); box.open = false; } catch (err) { showError(err.message); }
  }));
  act(m.starred ? "Unstar" : "Star", () => waCall("star", { ...ids, on: !m.starred }).then(refresh));
  act("Copy", () => navigator.clipboard.writeText(m.text || ""));
  act("Select", () => { waSelectStart(accountId, chatId); waToggleSelect(accountId, chatId, m.id, null); refresh(); });
  if (m.media) {
    const download = node("a", "", "Save to Downloads");
    download.href = `/api/wa/file?${waQuery({ account: accountId, chat: chatId, id: m.id })}`;
    download.download = "";
    menu.append(download);
  }
  if (m.text) act("Forward…", () => waForward(accountId, chatId, m));
  const picks = node("div", "wa-reaction-pick");
  for (const emoji of WA_REACTIONS) {
    picks.append(waButtonTwoStep(emoji, `Tap ${emoji} again to react`, () =>
      waCall("react", { ...ids, reaction: emoji }).then(() => { box.open = false; refresh(); }).catch((err) => showError(err.message))));
  }
  menu.append(picks);
  if (m.mine) {
    menu.append(waButtonTwoStep("Delete for everyone", "Tap again to delete for everyone", () =>
      waCall("revoke", { ...ids, confirmed: true }).then(refresh).catch((err) => showError(err.message))));
  }
  menu.append(waButtonTwoStep("Delete for me", "Tap again to hide it in NOVA", () =>
    waCall("hide", ids).then(refresh).catch((err) => showError(err.message))));
  box.append(menu);
  // The menu is placed on screen from the button's position, so it is never hidden below the chat.
  box.addEventListener("toggle", () => {
    if (!box.open) return;
    const at = box.querySelector("summary").getBoundingClientRect();
    const height = menu.offsetHeight || 260;
    const top = at.bottom + height + 8 > window.innerHeight ? at.top - height - 4 : at.bottom + 4;
    menu.style.position = "fixed";
    menu.style.left = `${Math.max(8, Math.min(at.left, window.innerWidth - 220))}px`;
    menu.style.top = `${Math.max(8, top)}px`;
  });
  return box;
}

async function waForward(accountId, chatId, m) {
  const account = waAccounts.find((a) => a.id === accountId);
  const targets = (account?.chats || []).filter((c) => c.id !== chatId);
  const pick = node("div", "wa-forward");
  pick.append(node("p", "task-meta", "Forward to (opens that chat with the text ready; press Send there):"));
  for (const c of targets.slice(0, 30)) {
    pick.append(waButton(c.name, async () => {
      await waCall("select", { account: accountId, chat: c.id, allowed: true });
      await waCall("compose", { account: accountId, chat: c.id, text: m.text });
      await openWaChat(accountId, c.id);
    }));
  }
  pick.append(waButton("Cancel", async () => pick.remove()));
  $("wa-bridge")?.before(pick);
}

// Select several messages in one chat, then act on them together from the bar above the thread.
function waSelectStart(accountId, chatId) {
  if (waSelection.chat !== chatId) waSelection = { on: true, account: accountId, chat: chatId, ids: new Set() };
  waSelection.on = true;
}

function waToggleSelect(accountId, chatId, id, bubble) {
  waSelectStart(accountId, chatId);
  if (waSelection.ids.has(id)) waSelection.ids.delete(id); else waSelection.ids.add(id);
  if (bubble) bubble.classList.toggle("selected", waSelection.ids.has(id));
  waRenderSelectBar();
}

function waRenderSelectBar() {
  document.querySelector(".wa-select-bar")?.remove();
  if (!waSelection.on) return;
  const bar = node("div", "wa-select-bar");
  const count = waSelection.ids.size;
  bar.append(node("span", "", `${count} selected`));
  const each = async (fn) => {
    if (!count) return;
    try {
      for (const id of waSelection.ids) await fn(id);
      waClearSelection();
      await openWaChat(waSelection.account, waSelection.chat);
    } catch (err) { showError(err.message); }
  };
  bar.append(waButton("Copy", async () => {
    const texts = [...document.querySelectorAll(".wa-bubble.selected .wa-text")].map((el) => el.textContent);
    await navigator.clipboard.writeText(texts.join("\n"));
  }));
  bar.append(waButton("Star", () => each((id) => waCall("star", { account: waSelection.account, chat: waSelection.chat, message: id, on: true }))));
  bar.append(waButtonTwoStep("Delete for me", "Tap again to hide them in NOVA", () =>
    each((id) => waCall("hide", { account: waSelection.account, chat: waSelection.chat, message: id }))));
  bar.append(waButton("Done", async () => { waClearSelection(); await openWaChat(waSelection.account, waSelection.chat); }));
  document.querySelector(".wa-thread")?.before(bar);
}

function waClearSelection() {
  waSelection = { on: false, account: "", chat: "", ids: new Set() };
  document.querySelector(".wa-select-bar")?.remove();
}

// Starred messages from every account, in one list. Text and times only.
async function waShowStarred() {
  const data = await waCall("starred");
  const panel = node("div", "wa-starred");
  panel.append(node("p", "task-meta", data.starred.length ? "Starred messages" : "Nothing starred yet. Use ⋯ on a message, then Star."));
  for (const item of data.starred.slice(0, 200)) {
    const row = node("div", "wa-starred-row");
    row.append(node("span", "task-meta", `${item.name || "Chat"} · ${String(item.time).slice(0, 16)}`), node("p", "", item.text));
    row.append(waButton("Open chat", () => openWaChat(item.account, item.chat)));
    panel.append(row);
  }
  panel.append(waButton("Close", async () => panel.remove()));
  $("wa-results").replaceChildren(panel);
}

$("wa-f-starred").onclick = () => waShowStarred().catch((err) => showError(err.message));
