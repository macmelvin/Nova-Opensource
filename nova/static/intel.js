/* The Intelligence panel beside Chat: which engine answers, what the AI Brain holds, and the
   privacy rules in force. Everything shown is read from NOVA's real state. */
function intelRow(name, value, tone) {
  const row = node("div", "intel-row");
  row.append(node("span", "", name), node("span", tone || "", value));
  return row;
}

async function drawIntel() {
  const body = $("intel-body");
  try {
    const [settings, setup] = await Promise.all([
      api("/api/settings").then((r) => r.json()), send("POST", "/api/setup/status", {}).then((r) => r.json())]);
    let brain = null;
    try { if (!settings.customer) brain = await send("POST", "/api/brain/status", { workspace: "personal" }).then((r) => r.json()); } catch { /* locked */ }
    $("engine-pill").textContent = `Local · ${settings.model}`;
    const section = (title, ...rows) => { const s = node("section"); s.append(node("h3", "", title), ...rows); return s; };
    const engine = node("div", "intel-engine");
    engine.append(node("b", "", "Qwen (local)"), node("span", "pill ok", "ON THIS COMPUTER"),
      node("p", "task-meta", `${settings.model} answers every request. No cloud AI, no per-use charges.`));
    body.replaceChildren(
      section("AI engine", engine),
      ...(settings.customer ? [] : [section("AI Brain diagnostics",
        intelRow("mode", "read-only"),
        intelRow("documents", brain ? `${brain.files} files` : "sign in to see"),
        intelRow("passages", brain ? String(brain.passages) : "—"),
        intelRow("search", "keywords, with sources"))]),
      section("Privacy & accounts",
        intelRow("external_ai", "never", "ok"),
        intelRow("encryption", setup.encrypted ? "on" : "off", setup.encrypted ? "ok" : "warn"),
        intelRow("whatsapp", settings.whatsapp.customer ? "off" : settings.whatsapp.demo ? "demo until connected"
          : `${settings.whatsapp.accounts} linked${settings.whatsapp.view_only ? ` · ${settings.whatsapp.view_only} view only, no AI` : ""}`,
          settings.whatsapp.demo || settings.whatsapp.customer ? "" : "ok"),
        intelRow("web_search", settings.search ? "asks first" : "off"),
        intelRow("auto_send", "off", "ok"),
        intelRow("whatsapp_send", "you approve each one")),
      node("p", "task-meta", settings.whatsapp.demo || settings.whatsapp.customer
        ? "Real WhatsApp is not connected. An account left view only is never read, stored or summarised, and nothing is ever sent from it."
        : "WhatsApp accounts are linked through your own bridge. NOVA reads only chats you open, sends only what you confirm, and never touches an account left view only."));
  } catch (err) {
    body.replaceChildren(node("p", "task-meta", err.message));
  }
}

api("/api/settings").then((r) => r.json()).then((s) => { $("engine-pill").textContent = `Local · ${s.model}`; }).catch(() => {});

function setIntel(open) {
  document.body.classList.toggle("intel-on", open);
  $("intel").hidden = !open;
  $("intel-toggle").setAttribute("aria-expanded", String(open));
  localStorage.setItem("nova.intel", open ? "on" : "off");
  if (open) drawIntel();
}
$("intel-toggle").onclick = () => setIntel($("intel").hidden);
$("intel-close").onclick = () => setIntel(false);
if (localStorage.getItem("nova.intel") === "on") setIntel(true);
