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

function suPasscode(data) {
  if (data.passcode) {
    const code = bkInput("password", "", { autocomplete: "current-password" });
    const [agree, box] = bkCheck(data.encrypted
      ? "Store my data unencrypted again"
      : "Encrypt my chats, tasks and memories. If I forget the passcode, only a backup can bring them back.", false);
    if (data.customer && data.encrypted) {
      return bkCard("3. Passcode and encryption",
        bkText("Set. Your data is encrypted on this computer, and NOVA locks after 8 hours without use.", ""));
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
      })));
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

async function loadSetup() {
  const data = await setupCall("status");
  const cards = [suComputer(data), suModel(data), suPasscode(data), suData(data), suBackup(data), suStartup(data), suUpdates(data), suFinish(data)];
  $("setup-cards").replaceChildren(...cards);
  clearTimeout(setupTimer);
  if (data.download.active) setupTimer = setTimeout(() => { if (!$("setup-view").hidden) loadSetup().catch(() => {}); }, 2000);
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
