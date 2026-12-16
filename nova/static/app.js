/* NOVA text chat. All model output is inserted with textContent, never as HTML. */
const $ = (id) => document.getElementById(id);
let currentId = null;
let controller = null; // set while a reply is streaming

const BUILD = document.querySelector('meta[name="nova-build"]')?.content || "";

// Warns when the page and the running program are not the same version.
async function checkVersion() {
  let message = "";
  try {
    const response = await fetch("/api/version");
    const now = response.ok ? await response.json() : null;
    if (!now || now.restart_required) {
      message = "NOVA has been updated. Restart it: press Ctrl+C in the NOVA window, start NOVA again, then reload this page.";
    } else if (now.build !== BUILD) {
      message = "NOVA was restarted with a new version. Reload this page.";
    }
  } catch { return; } // not running: sending a message says so
  document.getElementById("update").textContent = message;
  document.getElementById("update").hidden = !message;
}
checkVersion();
setInterval(checkVersion, 30000);
window.addEventListener("focus", checkVersion);

// Timers keep screens up to date; a request made after a minute without a click or key press
// says so, and doesn't keep you signed in.
let lastTouched = Date.now();
for (const type of ["pointerdown", "keydown"]) {
  addEventListener(type, () => { lastTouched = Date.now(); }, true);
}

async function api(path, options = {}) {
  options.headers = { ...options.headers, "X-Nova-Build": BUILD };
  if (Date.now() - lastTouched > 60000) options.headers["X-Nova-Idle"] = "1";
  let response;
  try {
    response = await fetch(path, options);
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new Error("Cannot reach NOVA. Is it still running?");
  }
  if (response.status === 401 && path !== "/api/auth/login") showLock();
  if (response.status === 402) showLicence();
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || `Request failed (${response.status}).`);
  }
  return response;
}

function showLock() {
  const lock = document.getElementById("lock");
  if (!lock.hidden) return;
  lock.hidden = false;
  document.getElementById("lock-passcode").focus();
}
document.getElementById("lock-form").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await send("POST", "/api/auth/login", { passcode: document.getElementById("lock-passcode").value });
    location.reload();
  } catch (err) {
    document.getElementById("lock-error").textContent = err.message;
    document.getElementById("lock-passcode").value = "";
  }
};
document.getElementById("lock-now").onclick = async () => {
  await send("POST", "/api/auth/logout", {}).catch(() => {});
  location.reload();
};
fetch("/api/auth").then((r) => r.json()).then((a) => {
  document.getElementById("lock-now").hidden = !a.unlocked;
  document.body.classList.toggle("remote", !!a.remote); // hides what only works on the NOVA computer
  if (a.configured && !a.unlocked) showLock();
  else checkLicence();
}).catch(() => {});

// Personal edition only: asks NOVA whether this copy's licence is valid, and shows the code box if not.
async function checkLicence() {
  try {
    const status = await (await fetch("/api/licence")).json();
    if (status.enforced && !status.valid) showLicence(status.message);
    else if (status.enforced && status.warning) warnLicence(status.warning);
  } catch { /* NOVA not reachable: the usual error shows */ }
}
// A heads-up in the last days before the licence ends. It can be dismissed; it comes back the next day.
function warnLicence(text) {
  const today = new Date().toISOString().slice(0, 10);
  if (localStorage.getItem("nova-licence-warning-dismissed") === today || document.getElementById("licence-warn")) return;
  const bar = document.createElement("p");
  bar.id = "licence-warn";
  bar.setAttribute("role", "alert");
  const message = document.createElement("span");
  message.textContent = text;
  const close = document.createElement("button");
  close.type = "button";
  close.setAttribute("aria-label", "Dismiss");
  close.textContent = "×";
  close.onclick = () => { localStorage.setItem("nova-licence-warning-dismissed", today); bar.remove(); };
  bar.append(message, close);
  document.body.prepend(bar);
}
function showLicence(message) {
  const screen = document.getElementById("licence");
  if (!screen.hidden) return;
  screen.hidden = false;
  document.getElementById("licence-error").textContent = message || "";
  document.getElementById("licence-code").focus();
}
document.getElementById("licence-form").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const customer = document.getElementById("licence-customer").value.trim();
    if (customer) await send("POST", "/api/licence/customer", { customer_id: customer });
    const code = document.getElementById("licence-code").value;
    const status = code
      ? await (await send("POST", "/api/licence/activate", { code })).json()
      : await (await send("GET", "/api/licence")).json();
    if (status.valid) { location.reload(); return; }
    document.getElementById("licence-error").textContent = status.message || "That code did not work.";
  } catch (err) {
    document.getElementById("licence-error").textContent = err.message;
  }
};

const send = (method, path, body, signal) => api(path, {
  method, signal, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

function showError(message) {
  if (!$("lock").hidden) message = ""; // the lock screen already says why
  $("error-text").textContent = message || "";
  $("error").hidden = !message;
}

// Replies are formatted; what the user typed is shown exactly as typed.
function setText(el, role, text) {
  if (role === "assistant" && text) renderMarkdown(el, text);
  else el.textContent = text;
  // Qwen has no internet and may repeat planted text, so its links are never clickable.
  if (role === "assistant") defuseLinks(el);
}

function addMessage(role, text, extra) {
  $("messages").querySelector(".empty")?.remove();
  const el = document.createElement("div");
  el.className = `msg ${role} ${extra || ""}`;
  setText(el, role, text);
  $("messages").append(el);
  el.scrollIntoView({ block: "end" });
  return el;
}

function showEmpty() {
  const el = $("welcome-template").content.firstElementChild.cloneNode(true);
  const hour = new Date().getHours();
  el.querySelector(".greeting").textContent = `Good ${hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"}.`;
  $("messages").replaceChildren(el);
  wireHub(el);
  refreshHub();
}

// The orb with its three connection nodes. A node opens that connection's page. Once a service is really connected,
// its sidebar entry is tucked away (the node still opens it), and the node glows. Demo data is shown as not connected.
// WhatsApp is the exception: it stays in the sidebar, because that is where its unread count shows.
let hubState = null;
function applyHub() {
  const s = hubState;
  if (!s) return;
  const state = {
    email: s.email.demo ? "demo" : "on",
    calendar: s.calendar.off ? "off" : s.calendar.demo ? "demo" : "on",
    whatsapp: s.whatsapp.customer ? "off" : s.whatsapp.demo ? "demo" : "on",
  };
  for (const key of Object.keys(state)) {
    $(`tab-${key}`).hidden = state[key] === "off" || (state[key] === "on" && key !== "whatsapp");  // connected (or not part of this edition): out of the sidebar
    const chip = $(`tab-${key}`).querySelector(".chip"); if (chip) chip.hidden = state[key] !== "demo";
    for (const el of document.querySelectorAll(`[data-hub="${key}"]`)) {
      el.hidden = state[key] === "off";
      el.dataset.state = state[key];
      el.title = `${key[0].toUpperCase()}${key.slice(1)}: ${state[key] === "on" ? "connected. Click to open" : "not connected yet (demo data). Click to connect"}`;
    }
    for (const line of document.querySelectorAll(`[data-line="${key}"]`)) {
      line.dataset.state = state[key];
      line.style.display = state[key] === "off" ? "none" : "";
    }
  }
  if (s.customer) {  // the AI Brain is not part of the customer edition
    $("tab-brain").hidden = true;
    $("use-brain").checked = false;
    $("use-brain").closest("label").hidden = true;
    for (const tile of document.querySelectorAll('[data-do="documents"]')) tile.hidden = true;
  }
  const label = document.querySelector(".nav-label");
  const group = ["whatsapp", "email", "calendar"].map((k) => $(`tab-${k}`));
  if (label && label.textContent.includes("Accounts")) label.hidden = group.every((b) => b.hidden);
}
function wireHub(root) {
  for (const button of root.querySelectorAll("[data-hub]")) button.onclick = () => showView(button.dataset.hub);
  applyHub();
}
async function refreshHub() {
  try { hubState = await (await fetch("/api/settings")).json(); applyHub(); } catch { /* locked: try again after unlock */ }
}
refreshHub();
setInterval(refreshHub, 60000);

async function refreshList() {
  const chats = await (await api("/api/conversations")).json();
  $("list").replaceChildren(...chats.map((chat) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = chat.title;
    button.disabled = Boolean(controller);
    button.setAttribute("aria-current", String(chat.id === currentId));
    button.onclick = () => openChat(chat.id).catch((err) => showError(err.message));
    item.append(button);
    return item;
  }));
  const current = chats.find((chat) => chat.id === currentId);
  $("title").textContent = current ? current.title : "New chat";
  $("rename").hidden = $("delete").hidden = !current;
}

async function openChat(id) {
  const chat = await (await api(`/api/conversations/${id}`)).json();
  currentId = id;
  hush();
  showView("chat");
  showEmpty();
  for (const m of chat.messages) {
    const el = addMessage(m.role, m.content, m.complete === false ? "partial" : m.truncated ? "truncated" : "");
    if (m.role === "assistant") setOrigin(el, m.origin || (m.sources ? "documents" : "model"));
    if (m.sources) showSources(el, m.sources);
  }
  await refreshList();
}

function newChat() {
  hush();
  $("use-web").checked = false;
  showView("chat");
  currentId = null;
  showError("");
  showEmpty();
  refreshList().catch((err) => showError(err.message));
  $("input").focus();
}

function setBusy(busy) {
  document.body.classList.toggle("replying", busy);  // the orb pulses for the whole reply, not just before the first word
  $("send").hidden = busy;
  $("stop").hidden = !busy;
  for (const el of [$("new"), $("rename"), $("delete"), ...$("list").querySelectorAll("button")]) {
    el.disabled = busy;
  }
}

async function ask(text, webQuery) {
  showError("");
  controller = new AbortController();
  voiceNewReply();
  setBusy(true);
  let question = null;
  let answer = null;
  let received = "";
  let sources = null; // set when the answer comes from documents
  try {
    if (!currentId) currentId = (await (await send("POST", "/api/conversations", {})).json()).id;
    question = addMessage("user", text);
    answer = addMessage("assistant", "", "waiting");
    setOrigin(answer, "model");
    $("input").value = "";
    const response = await send("POST", "/api/chat",
      webQuery ? { conversation_id: currentId, message: text, web_query: webQuery }
        : { conversation_id: currentId, message: text, brain: $("use-brain").checked,
          workspace: $("chat-workspace").value },
      controller.signal);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    let finished = false;
    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines.filter(Boolean)) {
        const event = JSON.parse(line);
        if (event.type === "error") throw new Error(event.message);
        if (event.type === "done") {
          finished = true;
          if (event.sources) sources = event.sources; // now marked with which ones were cited
          voiceFeed(received, true);
          if (event.truncated) answer.classList.add("truncated");
        }
        if (event.type === "info") {
          if (event.sources) { sources = event.sources; setOrigin(answer, event.origin); }
          else if (event.memories) setOrigin(answer, "memory");
          if (event.dropped) {
            question.before(node("div", "notice",
              `This chat is long: the oldest ${event.dropped} messages were not sent to the model.`));
          }
          if (event.memories) {
            const used = node("details", "notice");
            used.append(node("summary", "", `Using ${event.memories} saved ${event.memories === 1 ? "memory" : "memories"}`),
              ...(event.used || []).map((m) => node("div", "", `“${m.text}” · ${m.source}, ${m.date}`)));
            answer.before(used);
          }
        }
        if (event.type === "delta") {
          received += event.text;
          answer.classList.remove("waiting");
          setText(answer, "assistant", received);
          answer.scrollIntoView({ block: "end" });
          voiceFeed(received);
        }
      }
    }
    if (!finished) throw new Error("The reply was cut off.");
  } catch (err) {
    if (err.name !== "AbortError") showError(err.message);
    hush();
    if (received) {
      answer.classList.add("partial");
    } else {
      // Nothing came back, so nothing was saved: give the text back.
      question?.remove();
      answer?.remove();
      $("input").value = text;
    }
  } finally {
    answer?.classList.remove("waiting");
    if (sources && answer?.isConnected) {
      dropUnknownCitations(answer, sources.length);
      showSources(answer, sources);
      answer.scrollIntoView({ block: "start" });
    }
    controller = null;
    setBusy(false);
    // After Stop the server needs a moment to save the partial reply.
    setTimeout(() => refreshList().catch(() => {}), 300);
  }
}

async function checkStatus() {
  let status;
  try {
    status = await (await api("/api/status")).json();
  } catch (err) {
    status = { ready: false, detail: err.message };
  }
  $("status").textContent = status.ready ? `● ${status.model} · local` : status.detail;
  $("status").classList.toggle("bad", !status.ready);
}

$("form").onsubmit = (event) => {
  event.preventDefault();
  const text = $("input").value.trim();
  if (!text || controller) return;
  if ($("always-chatgpt").checked) { openChatGPT(text); return; }  // your tick: this message goes to ChatGPT, not Qwen
  hush();
  voiceStatus("");
  if (TASK_TRIGGER.test(text)) addTaskFromChat(text);
  else handleMessage(text);
};

// Memory instructions are handled by NOVA itself; everything else goes to the model.
let checking = false;
async function handleMessage(text) {
  if (checking) return;
  checking = true;
  let result;
  try {
    const web = await (await send("POST", "/api/web/prepare",
      { message: text, toggle: $("use-web").checked })).json();
    if (web.web) { showError(""); return confirmSearch(text, web); }
    result = await (await send("POST", "/api/memory/command", { text })).json();
  } catch (err) {
    showError(err.message); // e.g. refusing to store a password; the text stays in the box
    return;
  } finally {
    checking = false;
  }
  showError("");
  if (result.action === "task") return addTaskFromChat(result.text);
  if (result.action) {
    $("input").value = "";
    addMessage("user", text);
    showMemoryResult(result);
    voiceNewReply();
    say($("messages").lastElementChild.querySelector("p")?.textContent || "");
    return;
  }
  await ask(text);
  if (result.suggestion) offerToRemember(result.suggestion);
}

// Task requests open a form to confirm. The confirmation shown afterwards comes from
// the saved task, not from the model.
async function addTaskFromChat(text) {
  showError("");
  $("send").disabled = true;
  $("send").textContent = "Reading…";
  try {
    await draftFromText(text, (task) => {
      const saved = `Task saved: ${task.title} (${dueText(task)})`;
      addMessage("assistant", "", "saved").textContent = `✓ ${saved}`;
      voiceNewReply();
      say(saved);
    });
    $("input").value = "";
  } catch (err) { showError(err.message); }
  $("send").disabled = false;
  $("send").textContent = "Send";
}
$("input").onkeydown = (event) => {
  // isComposing: Enter is confirming Chinese/Japanese input, not sending.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("form").requestSubmit();
  }
};
$("stop").onclick = () => { controller?.abort(); hush(); };
$("new").onclick = newChat;
$("rename").onclick = async () => {
  const title = prompt("New name for this chat", $("title").textContent)?.trim();
  if (!title) return;
  try {
    await send("PATCH", `/api/conversations/${currentId}`, { title });
    await refreshList();
  } catch (err) { showError(err.message); }
};
$("delete").onclick = async () => {
  if (!confirm("Delete this chat? This cannot be undone.")) return;
  try {
    await api(`/api/conversations/${currentId}`, { method: "DELETE" });
    newChat();
  } catch (err) { showError(err.message); }
};

showEmpty();
refreshList().catch((err) => showError(err.message));
checkStatus();
setInterval(checkStatus, 15000);


// "Ask ChatGPT": your own click (or the "Always ask ChatGPT" tick) opens chatgpt.com in the browser with the typed
// message. NOVA sends nothing itself, adds no memory or documents, and needs no key. Hidden in customer installations.
let chatgptKey = false;  // true once you have saved an OpenAI key: answers then appear here instead of in your browser
async function openChatGPT(text) {
  showError("");
  try { chatgptKey = !!(await (await fetch("/api/chatgpt")).json()).has_key; } catch { /* keep the last answer */ }
  if (!chatgptKey) {
    window.open("https://chatgpt.com/?q=" + encodeURIComponent(text.slice(0, 3000)), "_blank", "noopener,noreferrer");
    return;
  }
  $("input").value = "";
  addMessage("user", text);
  document.body.classList.add("replying");
  const pending = addMessage("assistant", "ChatGPT is answering…");
  try {
    const reply = await (await send("POST", "/api/chatgpt", { message: text })).json();
    setText(pending, "assistant", reply.reply);
    pending.append(node("div", "task-meta", "Answered by ChatGPT (OpenAI). Not saved in NOVA's history."));
  } catch (err) { pending.remove(); showError(err.message); }
  finally { document.body.classList.remove("replying"); }
}
(() => {
  const always = $("always-chatgpt");
  always.checked = localStorage.getItem("nova-always-chatgpt") === "1";
  const refresh = () => { $("input").placeholder = always.checked
    ? "Messages go to ChatGPT (ticked). Untick to use local Qwen." : "Message NOVA · 给 NOVA 发消息"; };
  always.onchange = () => { localStorage.setItem("nova-always-chatgpt", always.checked ? "1" : "0"); refresh(); };
  refresh();
  const learn = () => fetch("/api/chatgpt").then((r) => r.ok ? r.json() : {}).then((v) => { chatgptKey = !!v.has_key; }).catch(() => {});
  learn();
  window.addEventListener("hashchange", learn);
  fetch("/api/version").then((r) => r.json()).then((v) => {
    if (v.customer) { always.checked = false; always.closest("label").hidden = true; refresh(); }
  }).catch(() => {});
})();

wireHub(document.querySelector(".hub-mini"));  // the small buttons in the chat header work from every conversation

// A floating "contact us on WhatsApp" button. It appears only in builds that include a support number.
// The number comes from the program, never from this file, and nothing is sent until you click it.
(function supportButton() {
  fetch("/api/version").then((r) => r.json()).then((v) => {
    const number = String(v.support_whatsapp || "");
    if (!/^[0-9]{8,15}$/.test(number) || document.getElementById("support-whatsapp")) return;
    const link = document.createElement("a");
    link.id = "support-whatsapp";
    link.href = "https://wa.me/" + number;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.title = "Message support on WhatsApp";
    link.setAttribute("aria-label", "Message support on WhatsApp");
    link.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path fill="currentColor" ' +
      'd="M12 2a10 10 0 0 0-8.6 15l-1.3 4.9 5-1.3A10 10 0 1 0 12 2zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.700 6.700 0 0 1-3.300-2.900c-.2-.4.200-.4.700-1.300.1-.2 0-.3 0-.5l-.8-1.800c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.300 3 3 0 0 0-.9 2.200c0 1.300.9 2.500 1 2.700.1.200 1.800 2.800 4.400 3.900 1.600.7 2.200.7 3 .6.500-.1 1.500-.6 1.700-1.200.2-.6.2-1.100.1-1.200-.1-.1-.2-.2-.5-.3z"/></svg>' +
      '<span>Support</span>';
    document.body.appendChild(link);
  }).catch(() => {});
})();
