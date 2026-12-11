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
  for (const [value, label] of [["auto", "Match Mac"], ["light", "Light"], ["dark", "Dark"]]) {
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

async function loadSettings() {
  const s = await (await api("/api/settings")).json();
  const wiki = s.search && s.search.startsWith("Wikipedia");
  const group = (title) => node("h2", "settings-group", title);
  $("settings-list").replaceChildren(
    group("Look"),
    appearanceRow(),
    group("This computer"),
    settingRow("AI model", `${s.model} · runs on this computer`,
      "For the larger model, restart with: NOVA_MODEL=qwen3.5:9b ./run.sh", "ok"),
    settingRow("Passcode", s.passcode ? "On. NOVA locks after 8 idle hours." : "Off — anyone using this Mac can open NOVA",
      `${s.passcode ? "Change" : "Set"} it in a terminal, in the NOVA folder: python3 -m nova.auth`, s.passcode ? "ok" : "off"),
    settingRow("Disk encryption (FileVault)", s.filevault,
      "Chats, tasks, memory and the document index are protected by this, not by NOVA."),
    settingRow("Your data", s.data),
    group("Features"),
    settingRow("Daily briefing, tasks and memory", "Stored on this computer.", "", "ok"),
    settingRow("AI Brain", "Reads only the folders you add.", "", "ok"),
    settingRow("Web search", s.search || "Off",
      wiki ? "Encyclopaedia only. For wider search, add a free Tavily key: tools/setup_search.sh" : "You approve each search before it is sent.",
      s.search ? "ok" : "off"),
    settingRow("Voice", s.voice ? "Hold the microphone button to talk." : "Speech input needs setting up.",
      s.voice ? "" : "Run: tools/setup_voice.sh", s.voice ? "ok" : "off"),
    settingRow("Calendar", s.calendar.demo ? "Made-up events. Your real calendar is not connected."
        : `Apple Calendar · ${s.calendar.can_change ? "changes ask you first" : "read-only"}`,
      s.calendar.demo ? "To connect, in a terminal in the NOVA folder: python3 -m nova.connect" : "",
      s.calendar.demo ? "demo" : "ok"),
    settingRow("Email", s.email.demo ? "Made-up email. No real account is connected."
        : `${s.email.accounts} account(s) · ${s.email.can_send ? "sending asks you first" : "read-only"}`,
      s.email.demo ? "To connect, in a terminal in the NOVA folder: python3 -m nova.connect" : "",
      s.email.demo ? "demo" : "ok"),
    settingRow("Automations", "Run while NOVA is open, after you first unlock it.",
      "They read and report. They can't send or delete.", "ok"),
    settingRow("MCP tools", "Local tool servers. Everything is off until you allow it.",
      "Add servers in a terminal, in the NOVA folder: python3 -m nova.mcpctl", "ok"),
    settingRow("WhatsApp", "Made-up messages. No real number is connected and nothing is sent.", "", "demo"),
    group("Not available yet"),
    settingRow("Smart Inbox", "Planned.", "", "none"),
    settingRow("System Health", "Planned.", "", "none"),
    settingRow("Live WhatsApp", "On hold until there is a suitable connector and you approve it.", "", "none"),
    node("p", "task-meta", `Version ${s.build}`),
  );
}
$("tab-settings").onclick = () => showView("settings");
