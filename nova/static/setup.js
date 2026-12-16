/* First-launch setup and software updates. Every action is a button you press. */
const setupCall = async (operation, body = {}) =>
  (await send("POST", `/api/setup/${operation}`, body)).json();

let setupTimer = null;

function suRestart(reason) {
  return bkRow(bkText(reason, "warn"), waButton("Restart NOVA now", async () => {
    await setupCall("restart");
    showError("NOVA is restarting. This page reloads in a few seconds.");
    setTimeout(() => location.reload(), 6000);
  }));
}

function suCheck(item) {
  const row = node("div", "service");
  const body = node("div", "task-body");
  body.append(node("div", "task-title", item.name), node("div", "task-meta", [item.detail, item.fix].filter(Boolean).join(" ")));
  const [cls, label] = { ok: ["operational", "Ready"], warning: ["degraded", "Note"], problem: ["unavailable", "Needs fixing"] }[item.state];
  row.append(body, node("span", `state ${cls}`, label));
  return row;
}

function suComputer(data) {
  const card = bkCard("1. This computer", ...data.checks.map(suCheck));
  const actions = [waButton("Check again", loadSetup)];
  if (!data.ollama.installed) {
    const link = node("a", "", "Download Ollama (free)");
    link.href = data.ollama.download_page;
    link.target = "_blank";
    link.rel = "noreferrer";
    actions.unshift(link);
  } else if (!data.ollama.running) {
    actions.unshift(waButton("Start Ollama", async () => { await setupCall("ollama"); await loadSetup(); }));
  }
  card.append(bkRow(...actions));
  return card;
}

function suModel(data) {
  const card = bkCard("2. AI model", bkText("Runs on this computer. Downloaded once; no charges."));
  for (const m of data.models) {
    const small = m.name.endsWith("4b");
    const text = `${small ? "Qwen 4B (recommended)" : "Qwen 9B (optional, better, slower)"} · ${m.gigabytes} GB download · ${m.memory} GB memory or more`;
    const action = !m.installed
      ? waButton("Download", async () => { await setupCall("pull", { model: m.name }); await loadSetup(); })
      : m.selected ? node("span", "state operational", "In use")
        : waButton("Use this one", async () => { await setupCall("model", { model: m.name }); await loadSetup(); });
    action.disabled = !data.ollama.running || data.download.active;
    card.append(bkRow(bkText(text, ""), action));
  }
  const d = data.download;
  if (d.active) {
    const bar = node("progress");
    if (d.total) { bar.max = d.total; bar.value = d.done; }
    card.append(bar, bkText(`${d.status}${d.total ? ` · ${(d.done / 1e9).toFixed(1)} of ${(d.total / 1e9).toFixed(1)} GB` : ""}`));
  }
  if (d.error) card.append(bkText(d.error, "warn"));
  return card;
}

function suChangePasscode() {
  const field = (auto, hint) => bkInput("password", "", { autocomplete: auto, placeholder: hint });
  const old = field("current-password", "Current passcode");
  const one = field("new-password", "New passcode");
  const two = field("new-password", "New passcode again");
  const box = node("details");
  box.append(node("summary", "", "Change passcode"), old, one, two, bkRow(waButton("Change passcode", async () => {
    if (one.value !== two.value) return showError("The new passcodes do not match.");
    try { await setupCall("changepasscode", { current: old.value, passcode: one.value }); await loadSetup(); }
    catch (err) { showError(err.message); }
  })));
  return box;
}

function suPasscode(data) {
  if (data.passcode) {
    const code = bkInput("password", "", { autocomplete: "current-password" });
    const [agree, box] = bkCheck(data.encrypted
      ? "Store my data unencrypted again"
      : "Encrypt my chats, tasks and memories. If I forget the passcode, only a backup can bring them back.", false);
    if (data.customer && data.encrypted) {
      return bkCard("3. Passcode and encryption",
        bkText("Set. Your data is encrypted on this computer, and NOVA locks after 8 hours without use.", ""),
        suChangePasscode());
    }
    return bkCard("3. Passcode and encryption",
      bkText("Set. NOVA locks after 8 hours without use.", ""),
      bkText(data.encrypted
        ? "Your chats, tasks, memories and document list are encrypted on this computer."
        : "Your stored data is not encrypted yet. Make a backup first (step 5), then turn it on.", ""),
      bkField("Your passcode", code), agree,
      bkRow(waButton(data.encrypted ? "Turn encryption off" : "Encrypt my data", async () => {
        await setupCall("encryption", { on: !data.encrypted, passcode: code.value,
                                        approved: box.checked });
        await loadSetup();
      })), suChangePasscode());
  }
  const one = bkInput("password", "", { autocomplete: "new-password", placeholder: "At least 8 characters" });
  const two = bkInput("password", "", { autocomplete: "new-password" });
  return bkCard("3. Passcode",
    bkText("Protects NOVA from others using this computer. There is no way to recover it, so keep it somewhere safe.", ""),
    bkField("New passcode", one), bkField("Type it again", two),
    bkRow(waButton("Set passcode", async () => {
      if (one.value !== two.value) throw new Error("The two don't match.");
      await setupCall("passcode", { passcode: one.value });
      await loadSetup();
    })),
    bkText("Also turn on FileVault in System Settings › Privacy & Security, so the whole disk is encrypted."));
}

function suData(data) {
  const card = bkCard("4. Your data", bkText(`Kept in ${data.folder}, apart from the app. Updating or removing NOVA leaves it in place.`, ""));
  const m = data.migration;
  if (m.pending) {
    card.append(suRestart(m.pending === "apply" ? "Your data is copied and checked. Restart to finish." : "Restart to undo the copy."));
    return card;
  }
  if (m.last) {
    card.append(bkText(`Copied from ${m.last.source}. That folder was not changed; a checked backup is in ${m.last.backup}.`),
      bkRow(waButton("Undo the copy", async () => { await setupCall("undomigrate"); await loadSetup(); })));
    return card;
  }
  if (!data.empty) return card;
  const folder = bkInput("text", "", { placeholder: "Your old NOVA folder", size: 40 });
  const found = node("div");
  card.append(node("h3", "", "Used NOVA before?"),
    bkText("Copy your data in. The old folder is only read. Quit the old NOVA first."),
    bkField("Old NOVA folder", folder),
    bkRow(waButton("Choose…", async () => { const { path } = await setupCall("choose"); if (path) folder.value = path; }),
      waButton("Look", async () => {
        const info = await setupCall("inspect", { folder: folder.value });
        const passcode = bkInput("password", "", { placeholder: "Old passcode", autocomplete: "off" });
        const [label, approve] = bkCheck("Copy this data into NOVA", false);
        found.replaceChildren(
          bkText(`Found ${info.chats} chats in ${info.files} files (${bkSize(info.bytes)}) in ${info.folder}.${info.in_use ? " The old NOVA is still running: quit it first." : ""}`, ""),
          ...(info.passcode ? [bkField("Its passcode", passcode)] : []), bkRow(label),
          bkRow(waButton("Back up, check and copy", async () => {
            await setupCall("migrate", { folder: info.folder, passcode: passcode.value, approved: approve.checked });
            await loadSetup();
          })));
      })),
    found);
  return card;
}

function suBackup(data) {
  return bkCard(data.customer ? "5. Backup (recommended)" : "5. Backup (optional)",
    bkText("Encrypted backups to a folder you choose, such as one inside OneDrive. Only your own recovery key opens them: write it down, because nobody else has a copy. To bring back a backup from another computer, use Restore on the same screen.", ""),
    bkRow(waButton("Set up backup or restore", async () => showView("backup"))));
}

function suStartup(data) {
  const s = data.startup;
  if (!s.available) return bkCard("6. Start at login (optional)", bkText("Available in the installed Mac app."));
  return bkCard("6. Start at login (optional)", bkText(s.on ? "NOVA starts when you log in. It starts locked." : "Off.", ""),
    bkRow(waButton(s.on ? "Turn off" : "Turn on", async () => { await setupCall("startup", { on: !s.on }); await loadSetup(); })));
}

function suUpdates(data) {
  const u = data.updates;
  const card = bkCard("Updates", bkText(`NOVA ${data.version}`, ""));
  if (u.state.note) card.append(bkText(u.state.note, "warn"));
  if (!u.possible) {
    card.append(bkText("This copy has no update key built in, so it can't verify updates. Install a newer NOVA by replacing the app; your data stays."));
    return card;
  }
  if (u.state.status === "new") card.append(suRestart(`Version ${u.state.current} is ready.`));
  if (u.newer && u.state.status !== "new") card.append(bkText(`Version ${u.newer} is available. Press Check for updates.`, "warn"));
  const [skipLabel, skip] = bkCheck("Update even if I have no backup set up", false);
  const folder = bkInput("text", u.folder, { placeholder: "Folder with the .novaupdate file", size: 40 });
  const list = node("div");
  card.append(bkField("Update folder", folder), bkRow(
    waButton("Choose…", async () => { const { path } = await setupCall("choose"); if (path) folder.value = path; }),
    waButton("Check for updates", async () => {
      const { updates } = await setupCall("findupdates", { folder: folder.value });
      list.replaceChildren(...updates.map((x) => x.problem ? bkText(`${x.file}: ${x.problem}`, "warn")
        : x.newer ? bkRow(bkText(`Version ${x.version}, signature checked.`, ""),
          waButton("Back up and install", async () => {
            await setupCall("update", { path: x.path, without_backup: skip.checked });
            await loadSetup();
          }))
          : bkText(`${x.file}: version ${x.version}, not newer than yours.`)));
      if (!updates.length) list.append(bkText("No update files there."));
    })), bkRow(skipLabel), list);
  if (u.state.current) {
    card.append(bkRow(waButton("Go back to the previous version", async () => { await setupCall("goback"); await loadSetup(); }),
      waButton("Restart NOVA", async () => { await setupCall("restart"); setTimeout(() => location.reload(), 6000); })));
  }
  return card;
}

function suFinish(data) {
  const ready = data.passcode && data.models.some((m) => m.installed && m.selected);
  const card = bkCard("Finish",
    bkText(ready ? "Ready." : "Set a passcode and download a model to get the most from NOVA.", ""),
    bkRow(waButton("Start using NOVA", async () => { await setupCall("finish"); showView("chat"); })),
    bkText(`To remove NOVA: turn off Start at login, quit NOVA, and move it to the Bin. Your data stays in ${data.folder} until you delete that folder yourself.`));
  return card;
}

// What you have typed stays when this screen is redrawn, until you submit or press Clear.
// It lives only in this page's memory, never in storage, and a refresh never touches a field you are in.
const suDraft = {};
function suKeep(key, input) {
  input.value = suDraft[key] || "";
  input.addEventListener("input", () => { suDraft[key] = input.value; });
  return input;
}
function suKeepBox(key, [wrap, box]) {
  box.checked = suDraft[key] === true;
  box.addEventListener("change", () => { suDraft[key] = box.checked; });
  return [wrap, box];
}
const suTyping = () => $("setup-cards").contains(document.activeElement)
  && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);

const acCall = async (operation, body = {}) =>
  (await send("POST", `/api/accounts/${operation}`, body)).json();

function suGmailSteps() {
  const box = node("div", "steps");
  box.append(node("p", "", "Gmail: 3 steps, about 2 minutes"));
  const list = node("ol");
  const link = node("a", "", "the App passwords page");
  link.href = "https://myaccount.google.com/apppasswords";
  link.target = "_blank";
  link.rel = "noreferrer";
  const second = node("li", "", "Open ");
  second.append(link, ", type NOVA as the name, and press Create.");
  list.append(node("li", "", "Turn on 2-Step Verification in your Google Account (Security)."), second,
    node("li", "", "Copy the 16-letter code and paste it below, with your Gmail address. Never use your normal Google password."));
  box.append(list, node("p", "task-meta", "No App passwords page? Turn on 2-Step Verification first. Work or school accounts may block it."));
  return box;
}

// Microsoft accounts can't sign in with a password from NOVA, so their mail comes in through Gmail.
function suOutlookSteps() {
  const box = node("div", "steps");
  box.append(node("p", "", "Outlook, Hotmail or Live (forward it to Gmail):"));
  const list = node("ol");
  const link = node("a", "", "outlook.live.com");
  link.href = "https://outlook.live.com";
  link.target = "_blank";
  link.rel = "noreferrer";
  const first = node("li", "", "Sign in at ");
  first.append(link, " and open Settings (the gear).");
  list.append(first,
    node("li", "", "Go to Mail, then Forwarding and IMAP."),
    node("li", "", "Turn on Enable forwarding and enter your Gmail address."),
    node("li", "", "Tick Keep a copy of forwarded messages, then press Save."),
    node("li", "", "Connect that Gmail address below, if it isn't already."));
  box.append(list, node("p", "task-meta", "Only new mail arrives, and replies from NOVA are sent from Gmail. Microsoft may ask you to verify it's you first. A work or school account may not allow forwarding."));
  return box;
}

async function suAccounts(data) {
  const card = bkCard("Email and calendar", bkText("Optional. Until you connect something, those tabs show made-up demo data.", ""));
  if (!data.passcode) { card.append(bkText("Set your passcode first (step 3).", "warn")); return card; }
  let a;
  try { a = await acCall("status"); } catch (err) { card.append(bkText(err.message, "warn")); return card; }
  const run = (operation, body, done) => async () => {
    try { await acCall(operation, typeof body === "function" ? body() : body); await loadSetup(); if (done) showError(done); }
    catch (err) { showError(err.message); }
  };
  if (a.blocked) card.append(bkText(a.blocked, "warn"));
  for (const m of a.mail) {
    const sendBox = suKeepBox(`send-ok:${m.address}`, bkCheck("I understand NOVA will then be able to send email from this account, one message at a time, only after I approve each one.", false));
    const code = suKeep(`send-code:${m.address}`, bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    card.append(bkRow(bkText(`${m.address}: ${m.can_send ? "can send, after you approve each message" : "read only"}`, ""),
      waButton("Disconnect", run("remove", { target: m.address }, "Disconnected. The saved password was deleted."))));
    if (!m.can_send) card.append(sendBox[1].parentNode ? sendBox[0] : sendBox[0], bkRow(code,
      waButton("Allow sending", run("allowsending", () => ({ address: m.address, passcode: code.value, approved: sendBox[1].checked })))));
    const delBox = suKeepBox(`del-ok:${m.address}`, bkCheck("I understand NOVA will then be able to move emails from this account to Trash, one at a time, only after I confirm each one.", false));
    const delCode = suKeep(`del-code:${m.address}`, bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    card.append(bkText(m.can_delete ? "Deleting: on. Each delete asks first and goes to Trash." : "Deleting: off.", ""));
    if (!m.can_delete) card.append(delBox[0], bkRow(delCode,
      waButton("Allow deleting", run("allowdelete", () => ({ address: m.address, passcode: delCode.value, approved: delBox[1].checked })))));
  }
  if (!a.mail.length) card.append(bkText("No email account connected.", ""));
  if (a.calendar) {
    const ok = suKeepBox("cal-ok", bkCheck("I understand NOVA will then be able to add, edit and cancel events, only after I approve each change.", false));
    const code = suKeep("cal-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    card.append(bkRow(bkText(`${a.calendar.source === "google" ? "Google" : "Apple"} Calendar: ${a.calendar.can_change ? "can change events, after you approve each change" : "read only"}`, ""),
      waButton("Disconnect", run("remove", { target: "calendar" }))));
    if (!a.calendar.can_change && a.calendar.source !== "google") card.append(ok[0], bkRow(code,
      waButton("Allow changes", run("allowchanges", () => ({ passcode: code.value, approved: ok[1].checked })))));
  }
  if (a.mail.length || a.calendar) card.append(bkRow(waButton("Make everything read only", run("readonly", {}, "Everything is read only."))));
  const address = suKeep("mail-address", bkInput("email", "", { placeholder: "you@gmail.com", autocomplete: "off" }));
  const password = suKeep("mail-password", bkInput("password", "", { autocomplete: "off", placeholder: "App password, not your normal password" }));
  const pass = suKeep("mail-passcode", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
  const imap = suKeep("mail-imap", bkInput("text", "", { placeholder: "imap.example.com (only if not Gmail, iCloud or Yahoo)" }));
  const smtp = suKeep("mail-smtp", bkInput("text", "", { placeholder: "smtp.example.com" }));
  card.append(node("h3", "", a.mail.length ? "Add another email account" : "Add an email account"),
    bkText("Connect as many accounts as you like: Gmail, iCloud, Yahoo or any IMAP provider. Each starts read-only.", ""),
    suGmailSteps(),
    bkText("iCloud: make an app-specific password at account.apple.com (Sign-In and Security). NOVA reads the inbox only, and keeps the password in the macOS Keychain.", ""),
    suOutlookSteps(),
    bkField("Email address", address), bkField("App password", password),
    bkField("Mail server (other providers)", imap), bkField("Sending server (other providers)", smtp),
    bkField("Your NOVA passcode", pass),
    bkRow(waButton("Connect email", async () => {
      try {
        await acCall("email", { address: address.value, password: password.value, passcode: pass.value,
                                imap_host: imap.value, smtp_host: smtp.value });
        for (const key of ["mail-address", "mail-password", "mail-passcode", "mail-imap", "mail-smtp"]) delete suDraft[key];
        await loadSetup();
        showError("Connected, read only.");
      } catch (err) { password.value = ""; delete suDraft["mail-password"]; showError(err.message); }
    }), waButton("Clear", () => {
      for (const key of ["mail-address", "mail-password", "mail-passcode", "mail-imap", "mail-smtp"]) delete suDraft[key];
      loadSetup();
    })));
  if (!a.calendar) {
    const code = suKeep("cal-connect-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
    if (!data.customer) {
      card.append(node("h3", "", "Use Google Calendar"));
      if (a.gtasks.has_client) {
        const api = node("a", "", "turn on the Google Calendar API");
        api.href = "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com";
        api.target = "_blank";
        api.rel = "noreferrer";
        const first = node("p", "", "Uses the same Google client as Google Tasks. First ");
        first.append(api, " in that same project (once).");
        const gcode = suKeep("gcal-connect-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
        card.append(first, bkText("Read only: NOVA can never add, change or cancel a Google event. Repeating events are not listed.", ""),
          bkField("Your NOVA passcode", gcode),
          bkRow(waButton("Connect Google Calendar", async () => {
            try { const { url } = await acCall("gcalendar", { passcode: gcode.value }); window.open(url, "_blank", "noopener"); }
            catch (err) { showError(err.message); }
          }), waButton("I have signed in", () => { delete suDraft["gcal-connect-code"]; loadSetup(); })));
      } else {
        card.append(bkText("First save your Google client under Google Tasks on this page, then come back here.", ""));
      }
    }
    card.append(node("h3", "", "Use Apple Calendar"),
      bkText("Covers iCloud, Google and Exchange calendars already added to this Mac. macOS will ask you to allow it. Read only to start.", ""),
      bkField("Your NOVA passcode", code),
      bkRow(waButton("Connect Apple Calendar", run("calendar", () => ({ passcode: code.value }), "Connected, read only."))));
  }
  return card;
}

async function suVoice() {
  const card = bkCard("Voice input (microphone)", bkText("Optional. Speech is turned into text on this computer; recordings are never saved.", ""));
  let v;
  try { v = await setupCall("voice"); } catch (err) { card.append(bkText(err.message, "warn")); return card; }
  const state = (ok, label) => node("span", `state ${ok ? "operational" : "unavailable"}`, label);
  card.append(bkRow(bkText("Speech program (whisper.cpp)", ""), state(v.program, v.program ? "Ready" : "Missing")),
    bkRow(bkText("Speech model (190 MB)", ""), state(v.model, v.model ? "Ready" : "Missing")));
  if (v.download.active) {
    const bar = node("progress");
    bar.max = v.download.total; bar.value = v.download.done;
    card.append(bar, bkText(`Downloading ${(v.download.done / 1e6).toFixed(0)} of ${(v.download.total / 1e6).toFixed(0)} MB`));
    setTimeout(() => { if (!$("setup-view").hidden && !suTyping()) loadSetup().catch(() => {}); }, 1500);
  }
  if (v.download.error) card.append(bkText(v.download.error, "warn"));
  if (!v.input && !v.download.active) card.append(bkText(v.detail, "warn"));
  const heard = bkText("", "");
  const actions = [waButton("Check again", loadSetup), waButton("Test microphone", () => testMicrophone((text) => { heard.textContent = text; }))];
  if (!v.model && !v.download.active) actions.unshift(waButton("Download speech model", async () => {
    try { await setupCall("getvoice"); await loadSetup(); } catch (err) { showError(err.message); }
  }));
  if ((!v.program || !v.ffmpeg) && !v.programs.active) {
    actions.push(waButton("Install voice programs", async () => {
      if (!v.brew) return showError("First install Homebrew (free): download the installer package from brew.sh and open it. Then press this again.");
      if (!confirm("Install the free whisper.cpp and ffmpeg programs with Homebrew?")) return;
      try { await setupCall("getprograms"); await loadSetup(); } catch (err) { showError(err.message); }
    }));
  }
  if (v.programs.active) {
    card.append(bkText("Installing the voice programs. This can take a few minutes…"));
    setTimeout(() => { if (!$("setup-view").hidden && !suTyping()) loadSetup().catch(() => {}); }, 3000);
  }
  if (v.programs.error) card.append(bkText(v.programs.error, "warn"));
  card.append(bkRow(...actions), heard);
  if (v.input) card.append(bkText("Ready. In Chat, hold the microphone button while you speak, or click it to start and click again to finish. Your browser asks once to allow the microphone; it must be allowed for this page, and your Mac's Privacy & Security › Microphone must allow the browser.", ""));
  return card;
}

async function loadSetup() {
  const data = await setupCall("status");
  const cards = [suComputer(data), suModel(data), suPasscode(data), suData(data), suBackup(data), suStartup(data), await suAccounts(data), await suSearch(data), ...(data.customer ? [] : [await suChatGPT(data), await suGoogleTasks(data)]), await suVoice(), suUpdates(data), suFinish(data)];
  $("setup-cards").replaceChildren(...cards);
  clearTimeout(setupTimer);
  if (data.download.active) setupTimer = setTimeout(() => { if (!$("setup-view").hidden && !suTyping()) loadSetup().catch(() => {}); }, 2000);
}
$("tab-setup").onclick = () => showView("setup");

// First launch of the installed app opens here. A customer copy has no WhatsApp, and
// stays on Setup until there is a passcode.
fetch("/api/version").then((r) => r.json()).then(async (v) => {
  if (v.customer) $("tab-whatsapp").hidden = true;
  const a = await (await fetch("/api/auth")).json();
  if (a.configured && !a.unlocked) return;
  const data = await setupCall("status");
  if (data.installed_app && (!data.done || (data.customer && !data.passcode))) showView("setup");
  else if (data.updates.newer) showError(`NOVA ${data.updates.newer} is available, in Setup & updates.`);
}).catch(() => {});


// Web search works with no setup; a free Tavily key is an optional, steadier backup.
async function suSearch(data) {
  const card = bkCard("Web search", bkText("NOVA asks before it searches, and only your question leaves this computer.", ""));
  if (!data.passcode) { card.append(bkText("Set your passcode first (step 3).", "warn")); return card; }
  let a;
  try { a = await acCall("status"); } catch (err) { card.append(bkText(err.message, "warn")); return card; }
  card.append(bkText(a.search.has_key ? `Using ${a.search.provider}. A key is saved on this computer.` : `Using ${a.search.provider}.`, ""));
  if (a.search.has_key) {
    card.append(bkRow(waButton("Remove key", async () => { try { await acCall("searchkeyremove"); await loadSetup(); showError("Key removed."); } catch (err) { showError(err.message); } })));
    return card;
  }
  const key = suKeep("search-key", bkInput("password", "", { autocomplete: "off", placeholder: "Tavily key (starts with tvly-)" }));
  const code = suKeep("search-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
  card.append(bkText("Optional backup: make a free key yourself at app.tavily.com (1,000 searches a month, no card). Paste it here once. NOVA never shows it again.", ""),
    bkField("Tavily key", key), bkField("Your NOVA passcode", code),
    bkRow(waButton("Save key", async () => {
      try {
        await acCall("searchkey", { key: key.value, passcode: code.value });
        for (const k of ["search-key", "search-code"]) delete suDraft[k];
        await loadSetup();
        showError("Saved. Tick the web search box in Chat to use it.");
      } catch (err) { key.value = ""; delete suDraft["search-key"]; showError(err.message); }
    })));
  return card;
}


// Optional: ChatGPT answers inside NOVA, with your own OpenAI API key. Paid per use by OpenAI; off until you add a key.
async function suChatGPT(data) {
  const card = bkCard("ChatGPT inside NOVA (optional, paid by OpenAI)",
    bkText("Without a key, Ask ChatGPT opens chatgpt.com in your browser. With your own OpenAI API key, the answer appears in NOVA instead. OpenAI charges per use, separately from a ChatGPT subscription. Only the single message you type is sent: never your memory, documents, chats, email or WhatsApp.", ""));
  if (!data.passcode) { card.append(bkText("Set your passcode first (step 3).", "warn")); return card; }
  let a;
  try { a = await acCall("status"); } catch (err) { card.append(bkText(err.message, "warn")); return card; }
  if (a.openai.has_key) {
    card.append(bkText(`A key is saved on this computer. Model: ${a.openai.model}.`, ""),
      bkRow(waButton("Remove key", async () => { try { await acCall("openaikeyremove"); await loadSetup(); showError("Key removed. Ask ChatGPT opens your browser again."); } catch (err) { showError(err.message); } })));
    return card;
  }
  const key = suKeep("openai-key", bkInput("password", "", { autocomplete: "off", placeholder: "OpenAI key (starts with sk-)" }));
  const model = suKeep("openai-model", bkInput("text", "", { autocomplete: "off", placeholder: "Model (blank = gpt-6-luna)" }));
  const code = suKeep("openai-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
  card.append(bkText("Make a key yourself at platform.openai.com (API keys). Paste it here once. NOVA never shows it again.", ""),
    bkField("OpenAI key", key), bkField("Model (optional)", model), bkField("Your NOVA passcode", code),
    bkRow(waButton("Save key", async () => {
      try {
        await acCall("openaikey", { key: key.value, model: model.value, passcode: code.value });
        for (const k of ["openai-key", "openai-model", "openai-code"]) delete suDraft[k];
        await loadSetup();
        showError("Saved. Ask ChatGPT now answers inside NOVA.");
      } catch (err) { key.value = ""; delete suDraft["openai-key"]; showError(err.message); }
    })));
  return card;
}

// Google Tasks (read-only). You make a free Google client ID yourself, so NOVA never holds anyone else's keys.
async function suGoogleTasks(data) {
  const card = bkCard("Google Tasks (optional, read-only)",
    bkText("Shows your Google tasks under Today. NOVA can only read them, never change or complete them. You sign in on Google's own page; NOVA stores the sign-in encrypted on this computer.", ""));
  if (!data.passcode) { card.append(bkText("Set your passcode first (step 3).", "warn")); return card; }
  let a;
  try { a = await acCall("status"); } catch (err) { card.append(bkText(err.message, "warn")); return card; }
  const g = a.gtasks;
  if (g.connected) {
    card.append(bkText(g.can_change ? "Connected, with editing on. You can edit and delete tasks on the Google Tasks page; each change asks first." : "Connected, read-only. Your Google tasks show under Today.", ""),
      bkRow(g.can_change
        ? waButton("Back to read-only", async () => { try { await acCall("gtasksreadonly"); await loadSetup(); } catch (err) { showError(err.message); } })
        : waButton("Turn on editing", async () => {
          if (!confirm("NOVA will ask Google for permission to change your tasks. Google also needs the broader Tasks scope added on your client's Data Access page. Continue?")) return;
          try { const { url } = await (await send("POST", "/api/gtasks/start", { write: true })).json(); window.open(url, "_blank", "noopener"); }
          catch (err) { showError(err.message); }
        }), waButton("Refresh status", () => loadSetup()),
      waButton("Disconnect", async () => { try { await acCall("gtasksremove"); await loadSetup(); } catch (err) { showError(err.message); } })));
    return card;
  }
  if (g.has_client) {
    card.append(bkText("Client saved. Now sign in with Google (read-only Tasks).", ""),
      bkRow(waButton("Sign in with Google", async () => {
        try { const { url } = await (await send("POST", "/api/gtasks/start", {})).json(); window.open(url, "_blank", "noopener"); }
        catch (err) { showError(err.message); }
      }), waButton("I have signed in", () => loadSetup()), waButton("Remove client", async () => { try { await acCall("gtasksremove"); await loadSetup(); } catch (err) { showError(err.message); } })));
    return card;
  }
  const id = suKeep("gt-id", bkInput("text", "", { autocomplete: "off", placeholder: "Client ID (…apps.googleusercontent.com)" }));
  const secret = suKeep("gt-secret", bkInput("password", "", { autocomplete: "off", placeholder: "Client secret" }));
  const code = suKeep("gt-code", bkInput("password", "", { autocomplete: "current-password", placeholder: "Your NOVA passcode" }));
  const steps = node("ol");
  const cloud = node("a", "", "Google Cloud Console");
  cloud.href = "https://console.cloud.google.com/";
  cloud.target = "_blank";
  cloud.rel = "noreferrer";
  const first = node("li", "", "Open the ");
  first.append(cloud, " and create a project (free).");
  steps.append(first,
    node("li", "", "Turn on the Google Tasks API. Also turn on the Calendar API if you want Google Calendar."),
    node("li", "", "Set up the consent screen as External, and add your own Gmail as a test user."),
    node("li", "", "Create credentials: OAuth client ID, type Desktop app. Copy the Client ID and the secret."));
  card.append(node("p", "", "One-time setup (about 5 minutes):"), steps,
    bkText("Paste the Client ID and secret below. You only do this once.", ""),
    bkField("Client ID", id), bkField("Client secret", secret), bkField("Your NOVA passcode", code),
    bkRow(waButton("Save client", async () => {
      try {
        await acCall("gtasksclient", { client_id: id.value, client_secret: secret.value, passcode: code.value });
        for (const k of ["gt-id", "gt-secret", "gt-code"]) delete suDraft[k];
        await loadSetup();
      } catch (err) { secret.value = ""; delete suDraft["gt-secret"]; showError(err.message); }
    })));
  return card;
}
