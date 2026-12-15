/* The AI Brain map: NOVA at the top, your two brains, and the connections that feed them, drawn as flat cards in the
   app's own colours. Every status comes from what NOVA reports right now. Click a card to open it.
   Text is only set with textContent. */
const SVGNS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs = {}, text) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (text !== undefined) el.textContent = text;
  return el;
}

// One flat card: a name, what it is doing right now, and a small coloured dot for its state (on / demo / off).
function mapNode(g, cx, cy, w, h, label, sub, state, onClick) {
  const node = svgEl("g", { class: `bm-node ${state}`, tabindex: 0, role: "button", "aria-label": `${label}: ${sub}` });
  node.append(svgEl("rect", { x: cx - w / 2, y: cy - h / 2, width: w, height: h, rx: 12, class: "bm-disc" }));
  node.append(svgEl("circle", { cx: cx - w / 2 + 14, cy: cy - 8, r: 4.5, class: `bm-state ${state}` }));
  node.append(svgEl("text", { x: cx - w / 2 + 26, y: cy - 4, class: "bm-label" }, label));
  node.append(svgEl("text", { x: cx - w / 2 + 14, y: cy + 15, class: "bm-sub" }, sub));
  node.dataset.node = label.toLowerCase();
  node.dataset.center = `${cx},${cy},${w / 2},${h / 2}`;
  node.onclick = onClick;
  node.onkeydown = (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onClick(); } };
  g.append(node);
}

// A glowing sphere with a wireframe of dots and lines (fixed pattern, so it does not shimmer on redraw).
function mapOrb(g, cx, cy, r, hue, seed) {
  let x = seed;
  const rnd = () => (x = (x * 1664525 + 1013904223) % 4294967296) / 4294967296;
  const orb = svgEl("g", { class: "bm-orb" });
  orb.append(svgEl("circle", { cx, cy, r: r * 1.9, fill: `url(#glow-${hue})`, class: "bm-orb-glow" }));
  orb.append(svgEl("circle", { cx, cy, r, fill: `url(#body-${hue})`, stroke: `hsl(${hue} 90% 65%)`, "stroke-width": 1.5 }));
  const pts = Array.from({ length: Math.round(r / 2.2) }, () => {
    const a = rnd() * Math.PI * 2, d = Math.sqrt(rnd()) * r * 0.9;
    return [cx + Math.cos(a) * d, cy + Math.sin(a) * d];
  });
  const net = svgEl("g", { stroke: `hsl(${hue} 90% 80%)`, "stroke-width": 0.6, opacity: ".65" });
  pts.forEach((p, i) => {
    pts.map((q, j) => [j, Math.hypot(p[0] - q[0], p[1] - q[1])])
      .filter(([j, d]) => j > i && d < r * 0.7).sort((m, n) => m[1] - n[1]).slice(0, 3)
      .forEach(([j]) => net.append(svgEl("line", { x1: p[0], y1: p[1], x2: pts[j][0], y2: pts[j][1] })));
  });
  orb.append(net);
  for (const q of pts) orb.append(svgEl("circle", { cx: q[0], cy: q[1], r: 1.3, fill: "#fff", opacity: ".85" }));
  g.append(orb);
}

// A bigger card for NOVA itself and for each brain. Same look, with the orb on the left.
function mapBrain(g, cx, cy, w, h, title, tag, detail, accent, onClick) {
  const card = svgEl("g", { class: `bm-node bm-brain ${accent}`, tabindex: 0, role: "button", "aria-label": `${title}: ${detail || tag}` });
  const r = Math.round(h * 0.36), left = cx - w / 2, text = left + r * 2 + 40;
  card.append(svgEl("rect", { x: left, y: cy - h / 2, width: w, height: h, rx: 14, class: "bm-disc" }));
  mapOrb(card, left + r + 20, cy, r, { nova: 215, personal: 300, business: 42 }[accent], { nova: 11, personal: 23, business: 37 }[accent]);
  card.append(svgEl("text", { x: text, y: cy - (detail ? 8 : 2), class: "bm-title" }, title));
  card.append(svgEl("text", { x: text, y: cy + (detail ? 10 : 16), class: "bm-tag" }, tag));
  if (detail) card.append(svgEl("text", { x: text, y: cy + 28, class: "bm-sub", "data-files": accent }, detail));
  if (onClick) {
    card.onclick = onClick;
    card.onkeydown = (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onClick(); } };
  } else card.classList.add("static");
  g.append(card);
}

function mapLink(g, from, to, state, id) {
  g.append(svgEl("path", { id, d: `M${from[0]},${from[1]} L${to[0]},${to[1]}`, class: `bm-link ${state}` }));
}

// A red count on a node. It is added after the map is drawn, so a slow mail server never holds the map up.
function mapBadge(svg, name, count, more, what) {
  const node = svg.querySelector(`[data-node="${name}"]`);
  if (!node || !count) return;
  const [cx, cy, halfWidth, halfHeight] = node.dataset.center.split(",").map(Number);
  const text = `${count}${more ? "+" : ""}`, width = Math.max(24, 12 + text.length * 8), x = cx + halfWidth - 10, y = cy - halfHeight;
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

// What a brain's card says: still asking, reading the documents (the first look after NOVA starts), or the counts.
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

// The map is drawn straight away; every part fills in on its own as it arrives, so a slow one never holds up the rest.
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
    auto: "runs while open",
    chatgpt: accounts.openai && accounts.openai.has_key ? "answers inside NOVA" : "opens in your browser",
    tasks: "on this computer",
    gtasks: accounts.gtasks && accounts.gtasks.connected ? (accounts.gtasks.can_change ? "edit · asks first" : "read-only") : "not connected",
  };
  if (!seen) for (const key of Object.keys(sub)) { sub[key] = "checking…"; state[key] = "off"; }

  const svg = svgEl("svg", { viewBox: "0 0 760 500", class: "bm-svg", role: "img", "aria-label": "Map of NOVA and its connections" });
  const defs = svgEl("defs");
  for (const hue of [215, 300, 42]) {
    const glow = svgEl("radialGradient", { id: `glow-${hue}` });
    glow.append(svgEl("stop", { offset: "50%", "stop-color": `hsl(${hue} 95% 60%)`, "stop-opacity": ".65" }), svgEl("stop", { offset: "100%", "stop-color": `hsl(${hue} 95% 60%)`, "stop-opacity": "0" }));
    const body = svgEl("radialGradient", { id: `body-${hue}`, cx: "40%", cy: "35%" });
    body.append(svgEl("stop", { offset: "0%", "stop-color": `hsl(${hue} 80% 40%)`, "stop-opacity": ".95" }), svgEl("stop", { offset: "100%", "stop-color": `hsl(${hue} 70% 12%)` }));
    defs.append(glow, body);
  }
  svg.append(defs);

  const NOVA = [380, 60], PERSONAL = [190, 190], BUSINESS = [570, 190];
  const links = svgEl("g"), brains = svgEl("g"), nodes = svgEl("g");
  const personalAgents = [["calendar", "Calendar", [110, 340], "calendar"], ["whatsapp", "WhatsApp", [270, 340], "whatsapp"], ["tasks", "Smart Tasks", [110, 420], "tasks"], ["gtasks", "Google Tasks", [270, 420], state.gtasks === "on" ? "gtasks" : "setup"]];
  const businessAgents = [["email", "Email", [490, 340], "email"], ["auto", "Automation", [650, 340], "auto"], ["chatgpt", "Ask ChatGPT", [570, 420], "chat"]];
  mapLink(links, [NOVA[0], NOVA[1] + 44], [PERSONAL[0], PERSONAL[1] - 46], "on", "l-np");
  mapLink(links, [NOVA[0], NOVA[1] + 44], [BUSINESS[0], BUSINESS[1] - 46], "on", "l-nb");
  personalAgents.forEach(([k, , p]) => mapLink(links, [PERSONAL[0], PERSONAL[1] + 46], [p[0], p[1] - 31], state[k] === "on" ? "on" : "idle", `l-p-${k}`));
  businessAgents.forEach(([k, , p]) => mapLink(links, [BUSINESS[0], BUSINESS[1] + 46], [p[0], p[1] - 31], state[k] === "on" ? "on" : "idle", `l-b-${k}`));

  const pick = (workspace) => { const select = $("brain-workspace"); if ([...select.options].some((o) => o.value === workspace)) { select.value = workspace; loadBrain().catch((err) => showError(err.message)); } };
  mapBrain(brains, NOVA[0], NOVA[1], 320, 88, "NOVA", "Chief of staff · AI Brain", "", "nova", null);
  mapBrain(brains, PERSONAL[0], PERSONAL[1], 320, 92, "Personal", "Second brain", brainText(personal), "personal", () => pick("personal"));
  mapBrain(brains, BUSINESS[0], BUSINESS[1], 320, 92, "Business", "Business brain", brainText(business), "business", () => pick("business"));

  for (const [k, label, [x, y], view] of [...personalAgents, ...businessAgents]) {
    const open = k === "chatgpt" ? () => { showView("chat"); setTimeout(() => $("always-chatgpt").focus(), 80); } : () => showView(view);
    mapNode(nodes, x, y, 148, 62, label, sub[k], state[k], open);
  }
  svg.append(links, brains, nodes);

  // Cards beside the map: plain facts, in the same style as the rest of NOVA.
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
    card("AI Brain · Personal", [["Documents", "", "personal-docs"], ["Passages", "", "personal-passages"], ["Search", "keywords, with sources"]]),
    card("AI Brain · Business", [["Documents", "", "business-docs"], ["Passages", "", "business-passages"]]),
    card("Calendar", [["Status", settings.calendar.off ? "not connected" : settings.calendar.demo ? "demo data" : "connected"], ["Access", settings.calendar.can_change ? "read · changes ask first" : "read-only"]]),
    card("Email", [["Status", settings.email.demo ? "demo data" : `${settings.email.accounts} account(s)`], ["Sending", settings.email.can_send ? "asks first" : "off"]]),
    card("WhatsApp", [["Status", sub.whatsapp], ["Sending", "you press Send"]]),
    card("Smart Tasks", [["Status", "stored on this computer"]]),
    card("Google Tasks", [["Status", sub.gtasks], ["Shows", "tasks only"]]),
    card("Ask ChatGPT", [["Answers", sub.chatgpt], ["Sent", "only what you type"]]),
  );
  for (const [heading, key] of [["Email", "email"], ["WhatsApp", "whatsapp"]]) {
    const found = [...side.children].find((el) => el.firstChild.textContent === heading);
    const row = node("div", "bm-row");
    row.append(node("span", "", "Unread"), unread[key]);
    found.append(row);
  }
  const wrap = node("div", "bm-wrap");
  const stage = node("div", "bm-stage");
  stage.append(svg);
  if (!seen) side.replaceChildren(card("Connections", [["Status", "checking…"]]));
  wrap.append(stage, side);
  host.replaceChildren(wrap);
  applyBrainStatus("personal", personal);
  applyBrainStatus("business", business);
  if (fresh) mapUnread(svg, unread, !wa.customer);
}
