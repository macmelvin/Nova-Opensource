/* Settings: shows how NOVA is set up. Changes are made in the terminal, so a web page can't
   weaken them. */
function settingRow(name, value, help) {
  const row = node("div", "setting");
  row.append(node("div", "setting-name", name), node("div", "", value));
  if (help) row.append(node("div", "note", help));
  return row;
}

async function loadSettings() {
  const s = await (await api("/api/settings")).json();
  const rows = [
    settingRow("AI model", `${s.model} · runs on this computer`,
      "For the larger model, restart with: NOVA_MODEL=qwen3.5:9b ./run.sh"),
    settingRow("Passcode", s.passcode ? "On" : "Off — anyone using this Mac can open NOVA",
      `${s.passcode ? "Change" : "Set"} it in a terminal, in the NOVA folder: python3 -m nova.auth`),
    settingRow("Disk encryption (FileVault)", s.filevault,
      "Chats, tasks, memory and the document index are protected by this, not by NOVA."),
    settingRow("Web search", s.search || "Off",
      s.search && s.search.startsWith("Wikipedia") ? "For wider search, add a free Tavily key: tools/setup_search.sh" : ""),
    settingRow("Voice", s.voice ? "Ready" : "Speech input is not set up",
      s.voice ? "Hold the microphone button to talk." : "Run: tools/setup_voice.sh"),
    settingRow("WhatsApp", "Demo only — made-up messages", "No real number is connected and nothing is sent."),
    settingRow("Your data", s.data),
    settingRow("Version", s.build),
  ];
  $("settings-list").replaceChildren(...rows);
}
$("tab-settings").onclick = () => showView("settings");
