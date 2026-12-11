// The Control Centre. Every figure comes from /api/dashboard, which reads NOVA's real state.
// A feature that is not built is shown as "Not built", never as working.
const DASH_MARK = { working: ["ok", "Working"], partial: ["warn", "Not tested with a real account"], not_built: ["off", "Not built"],
  ok: ["ok", ""], warn: ["warn", ""], off: ["off", ""], operational: ["ok", "Operational"], degraded: ["warn", "Degraded"],
  unavailable: ["bad", "Unavailable"], demo: ["off", "Demo only"], unconfigured: ["off", "Not set up"], untested: ["warn", "Not tested yet"],
  online: ["ok", "Online"], paired: ["off", "Paired, signed out"], unknown: ["off", "Unknown"] };

function dashDot(state, text) {
  const [cls, label] = DASH_MARK[state] || ["off", state];
  return node("span", `dash-dot ${cls}`, text || label);
}
function dashCard(title, big, note, cls) {
  const card = node("div", `dash-card ${cls || ""}`);
  card.append(node("span", "stat-label", title), node("b", "dash-big", big), node("span", "task-meta", note));
  return card;
}
function dashPanel(title, ...kids) {
  const panel = node("section", "dash-panel");
  panel.append(node("h2", "", title), ...kids);
  return panel;
}
function dashRow(left, right, sub) {
  const row = node("div", "dash-row");
  const text = node("div", "");
  text.append(node("b", "", left));
  if (sub) text.append(node("small", "task-meta", sub));
  row.append(text, right);
  return row;
}

async function loadDashboard() {
  const d = await api("/api/dashboard").then((r) => r.json());
  const c = d.cards;
  $("dash-overall").textContent = (DASH_MARK[d.overall] || ["", d.overall])[1];
  $("dash-overall").className = `state ${(DASH_MARK[d.overall] || ["off"])[0]}`;
  $("dash-edition").textContent = `${d.edition} edition · version ${d.version} · ${d.generated}`;
  const body = $("dash-body");
  const hero = node("div", "dash-hero");
  hero.append(node("h2", "", "NOVA Control Centre"), node("p", "task-meta", "Your central hub for email, WhatsApp, devices and local AI. Everything runs on this computer."));
  const cards = node("div", "dash-cards");
  cards.append(
    dashCard("WhatsApp accounts", c.accounts.customer ? "Off" : String(c.accounts.added),
      c.accounts.customer ? "Not available in customer installations" : c.accounts.demo ? "None linked; the screen shows made-up demo data" : "Linked through your own bridge"),
    dashCard("Active devices", String(c.devices.count), `${c.devices.signed_in} signed in now`),
    dashCard("Bridge status", c.accounts.customer ? "Off" : c.bridge.added ? `${c.bridge.running}/${c.bridge.added} running` : "None added",
      c.bridge.ports.filter(Boolean).length ? `Ports ${c.bridge.ports.filter(Boolean).join(" / ")}` : "Checked on this computer only"),
    dashCard("AI engine", c.engine.ready ? "Online" : "Not ready", `${c.engine.name} · ${c.engine.model || "no model chosen"}`));

  const devices = dashPanel("Connected devices", ...d.devices.map((x) => dashRow(x.name, dashDot(x.state), x.role)));
  const quick = node("div", "dash-quick");
  const go = (label, view, off) => { const b = node("button", "", label); b.type = "button"; if (off) { b.disabled = true; b.title = off; } else b.onclick = () => showView(view); quick.append(b); };
  go("Pause notifications", "", "Not built: NOVA does not notify on WhatsApp messages yet");
  go("Manage devices", "settings"); go("Register new device", "settings"); go("View system health", "health");
  go("Add WhatsApp account", "whatsapp", c.accounts.customer ? "Off in customer installations" : "");
  const actions = dashPanel("Quick actions", quick);

  const accounts = dashPanel("WhatsApp accounts", ...(c.accounts.customer
    ? [node("p", "task-meta", "WhatsApp is switched off in this edition.")]
    : c.accounts.slots.map((s) => dashRow(s.label,
        s.restricted ? dashDot("off", s.added ? "View only · no AI" : "Not added · no AI") : dashDot(s.added ? (s.bridge_running ? "ok" : "warn") : "off", s.added ? (s.bridge_running ? "Bridge running" : "Bridge not running") : "Not added"),
        s.restricted ? "Excluded from AI processing" : s.added ? `Port ${s.port}` : "Optional; off until you add it"))));

  const security = dashPanel("Security & control", ...d.security.map((s) => dashRow(s.name, dashDot(s.state, s.detail))));
  const services = dashPanel("System health", ...d.services.map((s) => dashRow(s.name, dashDot(s.state))));
  const modes = dashPanel("AI second brain (local Qwen)", ...d.modes.map((m) => dashRow(`${m.name} · ${m.text}`, dashDot(m.state), m.detail)));
  const can = dashPanel("What NOVA can do", ...d.capabilities.map((x) => dashRow(x.text, dashDot(x.state))));
  const limits = dashPanel("Restrictions", ...d.restrictions.map((x) => dashRow(x.text, dashDot(x.enforced ? "ok" : "off", x.enforced ? "Enforced" : "Off"))));
  const flowBox = (title, sub, state) => { const b = node("div", "flow-box"); b.append(node("b", "", title), node("small", "task-meta", sub), dashDot(state)); return b; };
  const acc = c.accounts.slots || [];
  const a1 = acc.find((s) => !s.restricted), a2 = acc.find((s) => s.restricted);
  const col = node("div", "flow-col");
  col.append(flowBox("WhatsApp · Account 1", a1 && a1.added ? "Through your own bridge" : "Not linked", a1 && a1.added ? (a1.bridge_running ? "ok" : "warn") : "off"),
    flowBox("WhatsApp · Account 2", "View only · never read by AI", "off"));
  const arrow = () => node("span", "flow-arrow", "→");
  const flow = dashPanel("How it works", node("p", "task-meta", "Messages reach NOVA only through accounts you add. The AI is Qwen on this computer; nothing goes to a cloud AI."));
  const row = node("div", "flow");
  row.append(col, arrow(), flowBox("NOVA", `${d.edition} edition · this computer`, "ok"), arrow(),
    flowBox("Local Qwen", `${c.engine.model || "no model"} · Chat · Smart Inbox · AI Brain`, c.engine.ready ? "ok" : "warn"));
  flow.append(row);
  const modesPanel = dashPanel("Notification modes", node("p", "task-meta", "Full, Private and Off modes need native notifications, which are not built yet."),
    ...[["Full mode", "Sender and message in the notification"], ["Private mode", "No message content shown"], ["Off", "No notifications"]].map(([n, t]) => dashRow(n, dashDot("not_built"), t)));
  const release = node("p", "warn", d.release.text);
  const grid = node("div", "dash-grid");
  grid.append(devices, actions, accounts, security, services, modes, modesPanel, can, limits);
  body.replaceChildren(hero, cards, flow, grid, release);
}
$("tab-dashboard").onclick = () => showView("dashboard");
$("dash-refresh").onclick = () => loadDashboard().catch((err) => showError(err.message));

showView("dashboard"); // NOVA opens on the Control Centre, as in the BCOS design
