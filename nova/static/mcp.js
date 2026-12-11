/* MCP tools. Everything from a server or a tool is inserted with textContent. Choosing a tool
   never runs it: every run is shown in full and confirmed. */
const mcpCall = async (operation, body = {}) =>
  (await send("POST", `/api/mcp/${operation}`, body)).json();
const argumentText = (args) => (Object.keys(args).length
  ? Object.entries(args).map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join("\n")
  : "(no details needed)");

async function loadMcp() {
  let data;
  try { data = await mcpCall("overview"); }
  catch (err) {
    $("mcp-ready").hidden = true;
    $("mcp-servers").replaceChildren(node("p", "empty", err.message));
    return;
  }
  $("mcp-ready").hidden = false;
  $("mcp-pending").replaceChildren(...data.pending.map(pendingCard));
  $("mcp-servers").replaceChildren(...data.servers.map(serverCard));
  const history = node("section", "brief-card");
  history.append(node("h2", "", "Recent activity"));
  if (!data.history.length) history.append(node("p", "task-meta", "Nothing has run yet."));
  for (const h of data.history.slice(0, 12)) {
    history.append(node("p", h.error ? "warn" : "task-meta",
      [h.time, h.server, h.tool || "connection", h.status, `${h.ms} ms`, h.error].filter(Boolean).join(" · ")));
  }
  $("mcp-history").replaceChildren(history);
}

function pendingCard(proposal) {
  const card = node("section", "brief-card pending");
  card.append(node("h2", "", "Waiting for your approval"),
    node("p", "", `${proposal.tool} on ${proposal.server_name}${proposal.writes ? " · can change things" : " · read-only"}`),
    node("pre", "mcp-args", argumentText(proposal.arguments)));
  const row = node("div", "row");
  row.append(
    waButton("Review and run", async () => confirmTool(await mcpCall("review", { proposal: proposal.id }))),
    waButton("Dismiss", async () => { await mcpCall("dismiss", { proposal: proposal.id }); await loadMcp(); }),
  );
  card.append(row);
  return card;
}

function confirmTool(preview) {
  $("tc-heading").textContent = preview.writes ? "Run this tool? It can change things." : "Run this tool?";
  $("tc-tool").textContent = `${preview.tool} on ${preview.server_name}`;
  $("tc-args").textContent = argumentText(preview.arguments);
  $("tc-demo").textContent = preview.server === "demo" ? "Demo server: nothing real is changed or sent." : "";
  const go = $("tc-run");
  go.disabled = false;
  go.onclick = async () => {
    go.disabled = true; // one press, one run
    $("mcp-confirm").close();
    $("mcp-result").replaceChildren(node("p", "task-meta", "Running…"));
    try {
      const result = await mcpCall("run", { proposal: preview.id, approval: preview.approval });
      const card = node("section", "brief-card");
      card.append(node("h2", "", `${result.ok ? "Result" : "The tool reported an error"} · ${result.tool}`));
      if (result.warning) card.append(node("p", "warn", result.warning));
      card.append(node("pre", "mcp-args", result.output || "(no output)"));
      $("mcp-result").replaceChildren(card);
      showError("");
    } catch (err) {
      $("mcp-result").replaceChildren();
      showError(err.message);
    }
    await loadMcp();
  };
  $("mcp-confirm").showModal();
}

function serverCard(server) {
  const card = node("section", "brief-card");
  const [label, kind] = server.blocked ? ["Blocked", "off"] : !server.approved ? ["Not approved", "off"]
    : !server.enabled ? ["Off", "off"] : server.connected ? ["Connected", "ok"] : ["Not connected", "demo"];
  const title = node("h3", "", server.name + (server.demo ? " (made-up data)" : ""));
  title.append(" ", node("span", `chip ${kind}`, label));
  card.append(title, node("p", "task-meta mono", server.command),
    node("p", "task-meta", `Network ${server.network ? "allowed" : "blocked"} · ${server.sandboxed ? "runs sandboxed" : "not sandboxed"} · ${server.allowed} tool(s) allowed`));
  if (server.blocked) { card.append(node("p", "warn", server.blocked)); return card; }
  if (!server.approved) {
    card.append(node("p", "task-meta", `To approve it, in a terminal in the NOVA folder: python3 -m nova.mcpctl approve ${server.id}`));
    return card;
  }
  const row = node("div", "row");
  row.append(
    waButton(server.enabled ? "Switch off" : "Switch on", async () => {
      await mcpCall("enable", { server: server.id, enabled: !server.enabled });
      await loadMcp();
    }),
    waButton("Test connection", async () => {
      try {
        const result = await mcpCall("test", { server: server.id });
        showError("");
        await loadMcp();
        $("mcp-result").replaceChildren(node("p", "task-meta", `${server.name} answered: ${result.tools} tools, protocol ${result.version}.`));
      } catch (err) { await loadMcp(); throw err; }
    }),
  );
  card.append(row);
  if (!server.tools.length) card.append(node("p", "task-meta", "Test the connection to see its tools."));
  else if (!server.enabled) card.append(node("p", "task-meta", "Switch the server on to use allowed tools."));
  for (const tool of server.tools) {
    const line = node("div", "mcp-tool");
    const text = node("div", "task-body");
    text.append(node("div", "task-title", tool.name),
      node("div", "task-meta", `${tool.writes ? "Can change things. " : ""}${tool.description}`));
    const select = node("select");
    select.setAttribute("aria-label", `Permission for ${tool.name}`);
    const options = tool.writes ? [["off", "Off"], ["write", "Allow, ask each time"]]
      : [["off", "Off"], ["read", "Read-only"], ["write", "Treat as making changes"]];
    for (const [value, name] of options) {
      const option = node("option", "", name);
      option.value = value;
      select.append(option);
    }
    select.value = tool.permission;
    select.onchange = () => waRun(select, async () => {
      await mcpCall("allow", { server: server.id, tool: tool.name, mode: select.value });
      await loadMcp();
    });
    line.append(text, select);
    card.append(line);
  }
  return card;
}

$("tc-cancel").onclick = () => $("mcp-confirm").close();
$("mcp-ask-form").onsubmit = (event) => {
  event.preventDefault();
  waRun($("mcp-ask"), async () => {
    const request = $("mcp-request").value.trim();
    if (!request) return;
    $("mcp-result").replaceChildren(node("p", "task-meta", "Qwen is choosing a tool…"));
    try {
      const result = await mcpCall("ask", { request });
      $("mcp-result").replaceChildren(node("p", "task-meta",
        result.proposal ? "Qwen suggests the tool below. Nothing has run yet." : result.message));
      if (result.proposal) $("mcp-request").value = "";
    } catch (err) { $("mcp-result").replaceChildren(); throw err; }
    await loadMcp();
  });
};
$("tab-mcp").onclick = () => showView("mcp");
