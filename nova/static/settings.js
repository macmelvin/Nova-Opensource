/* Settings: shows how NOVA is set up. Security settings are changed in the terminal, so a web
   page can't weaken them. Only the appearance is chosen here. */
const STATUS_LABELS = { ok: "Working", demo: "Demo only", off: "Not set up", none: "Not available" };

function settingRow(name, value, help, status) {
  const row = node("div", "setting");
  row.append(node("div", "setting-name", name));
  if (status) row.append(node("span", `chip ${status === "none" ? "off" : status}`, STATUS_LABELS[status]));
  row.append(node("div", "setting-value", value));
  if (help) row.append(node("div", "note", help));
  return row;
}

function appearanceRow() {
  const row = settingRow("Appearance", "");
  const group = node("div", "segmented");
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Appearance");
  for (const [value, label] of [["auto", "Match system"], ["light", "Light"], ["dark", "Dark"]]) {
    const choice = node("button", "", label);
    choice.type = "button";
    choice.setAttribute("aria-pressed", String(savedTheme() === value));
    choice.onclick = () => {
      localStorage.setItem("nova.theme", value);
      applyTheme(value);
      for (const other of group.children) other.setAttribute("aria-pressed", String(other === choice));
    };
    group.append(choice);
  }
  row.querySelector(".setting-value").append(group);
  return row;
}

const MODE_NAMES = { standalone: "Standalone", host: "Host", client: "Client" };

function deviceRows(s) {
  const d = s.device, r = s.remote;
  const rows = [
    settingRow("This installation", `${d.name} · ID ${d.id} · ${MODE_NAMES[d.mode] || "Unknown"}`,
      "Change in a terminal, in the NOVA folder: python3 -m nova.device"),
    settingRow("Scheduled work", d.scheduling ? "This computer runs reminders and automations."
      : `Not run here. ${d.why}`, "", d.scheduling ? "ok" : "off"),
    settingRow("Remote access", !r.enabled ? "Off. Only this computer can reach NOVA."
        : r.listening ? `On for paired devices at ${r.address}` : "Switched on. Restart NOVA to open it.",
      r.enabled ? "" : "Advanced. Turning it on is deliberately done in Terminal. This checks what is still needed: cd /Applications/NOVA.app/Contents/Resources/app && NOVA_HOME=\"$HOME/Library/Application Support/NOVA\" /usr/bin/python3 -B -m nova.remote", r.enabled ? "ok" : "off"),
  ];
  // Shutting devices out is offered here; letting them in is not.
  if (s.on_this_computer !== false) {
    const act = (label, path, body) => waButton(label, async () => {
      await send("POST", path, body);
      await loadSettings();
    });
    for (const p of r.devices) {
      const row = settingRow(p.name, `Paired ${p.added}${p.signed_in ? " · signed in now" : ""}`);
      row.append(act("Remove device", "/api/remote/revoke", { id: p.id }));
      rows.push(row);
    }
    if (r.enabled) {
      const row = settingRow("Shut out all devices", "Stops remote access straight away.");
      row.append(act("Turn off remote access", "/api/remote/disable", {}));
      rows.push(row);
    }
  }
  return rows;
}

async function loadSettings() {
  const s = await (await api("/api/settings")).json();
  const wiki = s.search && s.search.startsWith("Wikipedia");
  const group = (title) => node("h2", "settings-group", title);
  $("settings-list").replaceChildren(
    group("Look"),
    appearanceRow(),
    group("This computer"),
    settingRow("AI model", `${s.model} · runs on this computer`,
      "Choose the model in Setup & updates.", "ok"),
    settingRow("Passcode", s.passcode ? "On. NOVA locks after 8 idle hours." : "Off — anyone using this computer can open NOVA",
      `${s.passcode ? "Change" : "Set"} it in Setup & updates.`, s.passcode ? "ok" : "off"),
    settingRow(s.system === "mac" ? "Disk encryption (FileVault)" : "Disk encryption", s.filevault,
      "Chats, tasks, memory and the document index are protected by this, not by NOVA."),
    settingRow("Your data", s.data),
    group("Devices"),
    ...deviceRows(s),
    group("Features"),
    settingRow("Daily briefing, tasks and memory", "Stored on this computer.", "", "ok"),
    ...(s.customer ? [] : [settingRow("AI Brain", "Reads only the folders you add.", "", "ok")]),
    settingRow("Web search", s.search || "Off",
      wiki ? "Encyclopaedia only. For wider search, add a free Tavily key in Setup & updates." : "You approve each search before it is sent.",
      s.search ? "ok" : "off"),
    settingRow("Voice", s.voice ? "Hold the microphone button to talk." : "Speech input needs setting up.",
      s.voice ? "" : "Set it up in Setup & updates › Voice input.", s.voice ? "ok" : "off"),
    settingRow("Calendar", s.calendar.off ? "Not connected. Nothing is shown." : s.calendar.demo ? "Made-up events. Your real calendar is not connected."
        : `${s.calendar.source} · ${s.calendar.can_change ? "changes ask you first" : "read-only"}`,
      s.calendar.demo || s.calendar.off ? "To connect: Setup & updates › Email and calendar › Connect Google Calendar or Apple Calendar." : "",
      s.calendar.off ? "off" : s.calendar.demo ? "demo" : "ok"),
    settingRow("Email", s.email.demo ? "Made-up email. No real account is connected."
        : `${s.email.accounts} account(s) · ${s.email.can_send ? "sending asks you first" : "read-only"}`,
      s.email.demo ? "To connect: Setup & updates › Email and calendar. Gmail needs an app password." : "",
      s.email.demo ? "demo" : "ok"),
    settingRow("Automations", "Run while NOVA is open, after you first unlock it.",
      "They read and report. They can't send or delete.", "ok"),
    settingRow("MCP tools", "Local tool servers. Everything is off until you allow it.",
      "Add servers in a terminal, in the NOVA folder: python3 -m nova.mcpctl", "ok"),
    s.whatsapp.customer
      ? settingRow("WhatsApp", "Off in customer installations.", "", "none")
      : s.whatsapp.demo
        ? settingRow("WhatsApp", "Made-up messages. No real number is connected and nothing is sent.",
            "Optional: add your accounts in the WhatsApp screen (they need a bridge you set up).", "demo")
        : settingRow("WhatsApp", `${s.whatsapp.accounts} account(s) linked through your own bridge${s.whatsapp.view_only ? ` · ${s.whatsapp.view_only} view only` : ""}`,
            "NOVA reads only the chats you open and sends only what you send.", "ok"),
    group("Not available yet"),
    ...(s.limits || []).map((l) => settingRow(l.feature, l.why, "", "none")),
    node("p", "task-meta", `Version ${s.build}`),
  );
}
$("tab-settings").onclick = () => showView("settings");
