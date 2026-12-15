/* The AI Brain map: NOVA at the centre, your two brains, and the connections that feed them.
   Every status comes from what NOVA reports right now. Click a node to open it. Text is only set with textContent. */
const SVGNS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs = {}, text) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (text !== undefined) el.textContent = text;
  return el;
}

// A glowing sphere with a wireframe of dots and lines (deterministic, so it does not shimmer on redraw).
function orbArt(g, cx, cy, r, hue, seed) {
  let x = seed;
  const rnd = () => (x = (x * 1664525 + 1013904223) % 4294967296) / 4294967296;
  g.append(svgEl("circle", { cx, cy, r: r * 1.35, fill: `url(#glow-${hue})`, opacity: ".9" }));
  g.append(svgEl("circle", { cx, cy, r, fill: `url(#body-${hue})`, stroke: `hsl(${hue} 90% 65%)`, "stroke-width": 2 }));
  const pts = Array.from({ length: Math.round(r / 3.2) }, () => {
    const a = rnd() * Math.PI * 2, d = Math.sqrt(rnd()) * r * 0.93;
    return [cx + Math.cos(a) * d, cy + Math.sin(a) * d];
  });
  const net = svgEl("g", { stroke: `hsl(${hue} 90% 80%)`, "stroke-width": 0.7, opacity: ".6" });
  pts.forEach((p, i) => {
    pts.map((q, j) => [j, Math.hypot(p[0] - q[0], p[1] - q[1])])
      .filter(([j, d]) => j > i && d < r * 0.62).sort((a, b) => a[1] - b[1]).slice(0, 3)
      .forEach(([j]) => net.append(svgEl("line", { x1: p[0], y1: p[1], x2: pts[j][0], y2: pts[j][1] })));
  });
  g.append(net);
  for (const p of pts) g.append(svgEl("circle", { cx: p[0], cy: p[1], r: 1.7, fill: "#fff", opacity: ".85" }));
}

function mapNode(g, cx, cy, r, label, sub, state, onClick, hue) {
  const node = svgEl("g", { class: `bm-node ${state}`, tabindex: 0, role: "button", "aria-label": `${label}: ${sub}` });
  node.append(svgEl("circle", { cx, cy, r: r + 7, class: "bm-halo" }));
  node.append(svgEl("circle", { cx, cy, r, class: "bm-disc", stroke: hue ? `hsl(${hue} 85% 62%)` : "" }));
  const words = label.split(" ");  // two short lines fit inside the circle
  if (words.length > 1) words.forEach((w, i) => node.append(svgEl("text", { x: cx, y: cy + (i ? 10 : -2), class: "bm-label" }, w)));
  else node.append(svgEl("text", { x: cx, y: cy + 4, class: "bm-label" }, label));
  node.append(svgEl("text", { x: cx, y: cy + r + 18, class: "bm-sub" }, sub));
  node.dataset.node = label.toLowerCase();
  node.dataset.center = `${cx},${cy},${r}`;
  node.onclick = onClick;
  node.onkeydown = (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onClick(); } };
  g.append(node);
}

function mapLink(g, from, to, state, id, bend = 0) {
  const mx = (from[0] + to[0]) / 2 + bend, my = (from[1] + to[1]) / 2;
  const path = svgEl("path", { id, d: `M${from[0]},${from[1]} Q${mx},${my} ${to[0]},${to[1]}`, class: `bm-link ${state}` });
  g.append(path);
  if (state === "on") {
    const dot = svgEl("circle", { r: 3.2, class: "bm-dot" });
    dot.append(svgEl("animateMotion", { dur: `${3 + (id.length % 3)}s`, repeatCount: "indefinite", path: path.getAttribute("d") }));
    g.append(dot);
  }
}

// A red count on a node. It is added after the map is drawn, so a slow mail server never holds the map up.
function mapBadge(svg, name, count, more, what) {
  const node = svg.querySelector(`[data-node="${name}"]`);
  if (!node || !count) return;
  const [cx, cy, r] = node.dataset.center.split(",").map(Number);
  const text = `${count}${more ? "+" : ""}`, width = Math.max(24, 12 + text.length * 8), x = cx + r * 0.75, y = cy - r * 0.75;
  const badge = svgEl("g", { class: "bm-badge" });
  badge.append(svgEl("title", {}, `${text} ${what}`),
    svgEl("rect", { x: x - width / 2, y: y - 12, width, height: 24, rx: 12 }), svgEl("text", { x, y: y + 4 }, text));
  node.append(badge);
  node.setAttribute("aria-label", `${node.getAttribute("aria-label")}, ${text} ${what}`);
}

function mapUnread(svg, rows, whatsappOn) {
  if (whatsappOn) waCall("overview").then((found) => {
    const chats = found.accounts.flatMap((a) => a.chats || []).filter((c) => c.unread).length;
    mapBadge(svg, "whatsapp", chats, false, "chats with unread messages");
    rows.whatsapp.textContent = `${chats} chat(s)`;
  }).catch(() => { rows.whatsapp.textContent = "could not check"; });
  mailCall("unread").then((found) => {
    mapBadge(svg, "email", found.unread, found.partial, "unread emails");
    rows.email.textContent = `${found.unread}${found.partial ? "+" : ""}`;
  }).catch(() => { rows.email.textContent = "could not check"; });
}

let brainSeen = null; // what the last visit found, shown at once while it is checked again

// What a brain says under its orb: still asking, reading the documents (the first look after NOVA starts), or the counts.
function brainText(found) {
  if (found === undefined) return "checking…";
  if (found && found.indexing) return "reading your documents…";
  return found ? `${found.files} files · ${found.passages} passages` : "no folders yet";
}

// Updates only the brain numbers on the map, so the rest of it is never redrawn or emptied.
function applyBrainStatus(workspace, found) {
  const host = $("brain-map");
  for (const el of host.querySelectorAll(`[data-files="${workspace}"]`)) el.textContent = brainText(found);
  const reading = found === undefined || (found && found.indexing);
  const docs = host.querySelector(`[data-brain="${workspace}-docs"]`), passages = host.querySelector(`[data-brain="${workspace}-passages"]`);
  if (docs) docs.textContent = reading ? (found === undefined ? "checking…" : "reading…") : found ? `${found.files} files` : "none";
  if (passages) passages.textContent = reading ? (found === undefined ? "checking…" : "reading…") : found ? String(found.passages) : "0";
}

let brainDraw = 0; // a newer visit makes an older one stop

// The orbs are drawn straight away; every part fills in on its own as it arrives, so a slow one never holds up the rest.
async function drawBrainMap() {
  const mine = ++brainDraw;
  paintBrainMap(brainSeen, false);
  const settings = (async () => {
    try { return await (await api("/api/settings")).json(); } catch (err) { throw new Error(`settings: ${err.message}`); }
  })();
  const accounts = send("POST", "/api/accounts/status", {}).then((r) => r.json()).catch(() => ({})); // locked
  const [s, a] = await Promise.all([settings, accounts]);
  if (mine !== brainDraw) return;
  brainSeen = { settings: s, accounts: a, personal: brainSeen ? brainSeen.personal : undefined, business: brainSeen ? brainSeen.business : undefined };
  paintBrainMap(brainSeen, true);
  const load = (workspace) => {
    const slow = setTimeout(() => { if (mine === brainDraw && brainSeen[workspace] === undefined) applyBrainStatus(workspace, { indexing: true }); }, 2500);
    send("POST", "/api/brain/status", { workspace }).then((r) => r.json()).catch(() => null).then((found) => {
      clearTimeout(slow);
      if (mine !== brainDraw) return;
      brainSeen[workspace] = found;
      applyBrainStatus(workspace, found);
      if (found && found.indexing) setTimeout(() => { if (mine === brainDraw) load(workspace); }, 4000);
    });
  };
  load("personal");
  load("business");
}

function paintBrainMap(seen, fresh) {
  const host = $("brain-map");
  const { settings, accounts, personal, business } = seen
    || { settings: { calendar: {}, email: {}, whatsapp: {} }, accounts: {}, personal: undefined, business: undefined };
  const wa = settings.whatsapp || {};
  const state = {
    calendar: settings.calendar.off ? "off" : settings.calendar.demo ? "demo" : "on",
    email: settings.email.demo ? "demo" : "on",
    whatsapp: wa.customer ? "off" : wa.demo ? "demo" : "on",
    auto: "on",
    chatgpt: accounts.openai && accounts.openai.has_key ? "on" : "demo",
    tasks: "on",
    gtasks: accounts.gtasks && accounts.gtasks.connected ? "on" : "off",
  };
  const sub = {
    calendar: settings.calendar.off ? "not connected" : settings.calendar.demo ? "demo data" : settings.calendar.can_change ? "read · asks first" : "read-only",
    email: settings.email.demo ? "demo data" : `${settings.email.accounts} account(s)`,
    whatsapp: wa.customer ? "off in this edition" : wa.demo ? "demo data" : `${wa.accounts} linked${wa.view_only ? ` · ${wa.view_only} view only` : ""}`,
    auto: "runs while NOVA is open",
    chatgpt: accounts.openai && accounts.openai.has_key ? "answers inside NOVA" : "opens in your browser",
    tasks: "stored on this computer",
    gtasks: accounts.gtasks && accounts.gtasks.connected ? (accounts.gtasks.can_change ? "edit · asks first" : "read-only") : "not connected",
  };
  if (!seen) for (const key of Object.keys(sub)) { sub[key] = "checking…"; state[key] = "off"; }

  const svg = svgEl("svg", { viewBox: "0 0 900 690", class: "bm-svg", role: "img", "aria-label": "Map of NOVA and its connections" });
  const defs = svgEl("defs");
  for (const hue of [215, 300, 42]) {
    const glow = svgEl("radialGradient", { id: `glow-${hue}` });
    glow.append(svgEl("stop", { offset: "55%", "stop-color": `hsl(${hue} 95% 60%)`, "stop-opacity": ".45" }), svgEl("stop", { offset: "100%", "stop-color": `hsl(${hue} 95% 60%)`, "stop-opacity": "0" }));
    const body = svgEl("radialGradient", { id: `body-${hue}`, cx: "40%", cy: "35%" });
    body.append(svgEl("stop", { offset: "0%", "stop-color": `hsl(${hue} 80% 40%)`, "stop-opacity": ".9" }), svgEl("stop", { offset: "100%", "stop-color": `hsl(${hue} 70% 10%)` }));
    defs.append(glow, body);
  }
  svg.append(defs);
  let seed = 7;
  const stars = svgEl("g", { fill: "#fff" });
  for (let i = 0; i < 70; i++) {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    const sx = (seed % 900), sy = ((seed >> 8) % 640);
    stars.append(svgEl("circle", { cx: sx, cy: sy, r: (seed % 3) * 0.4 + 0.5, opacity: ((seed >> 4) % 6) / 10 + 0.15 }));
  }
  svg.append(stars);

  const NOVA = [450, 140], PERSONAL = [225, 350], BUSINESS = [675, 350];
  const links = svgEl("g"), orbs = svgEl("g"), nodes = svgEl("g");
  mapLink(links, NOVA, PERSONAL, "on", "l-np", -30);
  mapLink(links, NOVA, BUSINESS, "on", "l-nb", 30);
  const personalAgents = [["calendar", "CALENDAR", [90, 510], "calendar"], ["whatsapp", "WHATSAPP", [170, 590], "whatsapp"], ["tasks", "SMART TASKS", [285, 590], "tasks"], ["gtasks", "GOOGLE TASKS", [385, 510], state.gtasks === "on" ? "gtasks" : "setup"]];
  const businessAgents = [["email", "EMAIL", [535, 500], "email"], ["auto", "AUTOMATION", [665, 570], "auto"], ["chatgpt", "ASK CHATGPT", [805, 520], "chat"]];
  personalAgents.forEach(([k, , p]) => mapLink(links, PERSONAL, p, state[k] === "on" ? "on" : "idle", `l-p-${k}`, k === "calendar" ? -20 : 10));
  businessAgents.forEach(([k, , p]) => mapLink(links, BUSINESS, p, state[k] === "on" ? "on" : "idle", `l-b-${k}`, k === "chatgpt" ? 20 : -10));

  const novaG = svgEl("g", { class: "bm-orb big" }), pG = svgEl("g", { class: "bm-orb" }), bG = svgEl("g", { class: "bm-orb slow" });
  orbArt(novaG, NOVA[0], NOVA[1], 98, 215, 11); orbArt(pG, PERSONAL[0], PERSONAL[1], 66, 300, 23); orbArt(bG, BUSINESS[0], BUSINESS[1], 66, 42, 37);
  orbs.append(novaG, pG, bG);
  const title = (g, x, y, a, b, w) => {
    g.append(svgEl("rect", { x: x - w / 2, y: y - 22, width: w, height: 44, rx: 22, class: "bm-pill" }),
      svgEl("text", { x, y: y - 2, class: "bm-title" }, a), svgEl("text", { x, y: y + 14, class: "bm-tag" }, b));
  };
  title(orbs, NOVA[0], NOVA[1] + 4, "N O V A", "CHIEF OF STAFF · AI BRAIN", 220);
  title(orbs, PERSONAL[0], PERSONAL[1] + 2, "PERSONAL", "SECOND BRAIN", 120);
  title(orbs, BUSINESS[0], BUSINESS[1] + 2, "BUSINESS", "BUSINESS BRAIN", 128);
  orbs.append(svgEl("text", { x: PERSONAL[0], y: PERSONAL[1] + 88, class: "bm-sub", "data-files": "personal" }, brainText(personal)),
    svgEl("text", { x: BUSINESS[0], y: BUSINESS[1] + 88, class: "bm-sub", "data-files": "business" }, brainText(business)));
  const pick = (workspace) => { const select = $("brain-workspace"); if ([...select.options].some((o) => o.value === workspace)) { select.value = workspace; loadBrain().catch((err) => showError(err.message)); } };
  pG.onclick = () => pick("personal"); bG.onclick = () => pick("business");
  [pG, bG].forEach((g) => { g.style.cursor = "pointer"; });

  const hue = { on: 150, demo: 42, off: 215 };
  for (const [k, label, [x, y], view] of [...personalAgents, ...businessAgents]) {
    const open = k === "chatgpt" ? () => { showView("chat"); setTimeout(() => $("always-chatgpt").focus(), 80); } : () => showView(view);
    mapNode(nodes, x, y, 36, label, sub[k], state[k], open, hue[state[k]]);
  }
  svg.append(links, orbs, nodes);

  // Cards beside the map, in the same style: plain facts, no decoration.
  const card = (heading, rows) => {
    const el = node("div", "bm-card");
    el.append(node("div", "bm-card-title", heading));
    for (const [name, value, key] of rows) {
      const r = node("div", "bm-row"), b = node("b", "", value);
      if (key) b.dataset.brain = key;
      r.append(node("span", "", name), b);
      el.append(r);
    }
    return el;
  };
  const side = node("div", "bm-side");
  const unread = { email: node("b", "", "checking…"), whatsapp: node("b", "", wa.customer ? "off" : "checking…") };
  side.append(
    card("AI BRAIN · PERSONAL", [["Documents", "", "personal-docs"], ["Passages", "", "personal-passages"], ["Search", "keywords, with sources"]]),
    card("AI BRAIN · BUSINESS", [["Documents", "", "business-docs"], ["Passages", "", "business-passages"]]),
    card("AGENT · CALENDAR", [["Status", settings.calendar.off ? "not connected" : settings.calendar.demo ? "demo data" : "connected"], ["Access", settings.calendar.can_change ? "read · changes ask first" : "read-only"]]),
    card("AGENT · EMAIL", [["Status", settings.email.demo ? "demo data" : `${settings.email.accounts} account(s)`], ["Sending", settings.email.can_send ? "asks first" : "off"]]),
    card("AGENT · WHATSAPP", [["Status", sub.whatsapp], ["Sending", "you press Send"]]),
    card("AGENT · SMART TASKS", [["Status", "stored on this computer"]]),
    card("AGENT · GOOGLE TASKS", [["Status", sub.gtasks], ["Shows", "tasks only"]]),
    card("AGENT · ASK CHATGPT", [["Answers", sub.chatgpt], ["Sent", "only what you type"]]),
  );
  for (const [heading, key] of [["AGENT · EMAIL", "email"], ["AGENT · WHATSAPP", "whatsapp"]]) {
    const found = [...side.children].find((el) => el.firstChild.textContent === heading);
    const row = node("div", "bm-row");
    row.append(node("span", "", "Unread"), unread[key]);
    found.append(row);
  }
  const wrap = node("div", "bm-wrap");
  const stage = node("div", "bm-stage");
  stage.append(svg);
  if (!seen) side.replaceChildren(card("CONNECTIONS", [["Status", "checking…"]]));
  wrap.append(stage, side);
  host.replaceChildren(wrap);
  applyBrainStatus("personal", personal);
  applyBrainStatus("business", business);
  if (fresh) mapUnread(svg, unread, !wa.customer);
}
