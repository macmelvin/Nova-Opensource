/* System Health. Everything shown comes from /api/health. It is only asked for while this
   screen is open and visible, once a minute, and asking never keeps you signed in. */
const healthCall = async (operation, body = {}) =>
  (await send("POST", `/api/health/${operation}`, body)).json();
const OVERALL = { operational: "All working", degraded: "Needs attention", unavailable: "Something is down" };

const gb = (n) => (n === null || n === undefined ? "unknown"
  : n >= 1073741824 ? `${(n / 1073741824).toFixed(1)} GB` : `${Math.round(n / 1048576)} MB`);
const known = (value, unit = "") => (value === null || value === undefined ? "unknown" : `${value}${unit}`);
function uptime(seconds) {
  const d = Math.floor(seconds / 86400), h = Math.floor(seconds / 3600) % 24, m = Math.floor(seconds / 60) % 60;
  return [d ? `${d} d` : "", h ? `${h} h` : "", `${m} min`].filter(Boolean).join(" ");
}

function factCard(title, facts) {
  const card = node("section", "brief-card");
  card.append(node("h2", "", title));
  const list = node("dl", "facts");
  for (const [name, value] of facts) list.append(node("dt", "", name), node("dd", "", value));
  card.append(list);
  return card;
}

async function loadHealth() {
  const data = await (await api("/api/health")).json();
  const overall = $("health-overall");
  overall.textContent = OVERALL[data.overall];
  overall.className = `state ${data.overall}`;
  $("health-time").textContent = `Checked ${data.generated.slice(11)}`;

  $("health-warnings").replaceChildren(...data.warnings.map((w) => {
    const box = node("div", `health-warning ${w.level}`);
    box.append(node("strong", "", `${w.level === "critical" ? "Problem" : "Warning"}: ${w.title}`));
    if (w.advice) box.append(node("p", "", w.advice));
    return box;
  }));

  const services = node("section", "brief-card");
  services.append(node("h2", "", "Services"));
  for (const s of data.services) {
    const row = node("div", "service");
    const body = node("div", "task-body");
    body.append(node("div", "task-title", s.name), node("div", "task-meta", s.summary));
    row.append(body, node("span", `state ${s.state}`, s.label));
    services.append(row);
  }

  const r = data.resources, d = data.device, m = data.model;
  const computer = factCard("This computer", [
    ["Device", `${d.system} ${d.release} · ${d.model || d.machine} · ${known(d.cores)} processors`],
    ["Processor in use", known(r.cpu_percent, "%")],
    ["Memory", `${gb(r.memory.used_bytes)} of ${gb(d.memory_bytes)} in use`],
    ["Memory pressure", r.memory.pressure || "unknown"],
    ["Swap", `${gb(r.swap.used_bytes)} in use`],
    ["Disk", `${gb(r.disk.free_bytes)} free of ${gb(r.disk.total_bytes)}`],
  ]);
  const app = factCard("NOVA", [
    ["Running for", uptime(data.nova.uptime_seconds)],
    ["Version", data.nova.version],
    ["Memory used by NOVA", gb(data.nova.memory_bytes)],
  ]);
  const late = m.latency;
  const model = factCard("AI model", [
    ["Selected", m.selected],
    ["Ollama", m.reachable ? "Answering" : "Not answering"],
    ["Installed", m.installed.map((x) => `${x.name} (${gb(x.bytes)})`).join(", ") || "unknown"],
    ["In memory now", m.loaded.map((x) => `${x.name}: ${gb(x.bytes)}, ${gb(x.gpu_bytes)} on graphics`).join(", ") || "none (loads when needed)"],
    ["Ollama's memory", gb(r.model_bytes)],
    ["Typical reply", late.replies ? `${late.median_seconds} s over the last ${late.replies}` : "no replies since NOVA started"],
    ["Speed", known(late.tokens_per_second, " tokens a second")],
    ["Failed requests", String(late.failures)],
  ]);

  const h = data.automations;
  const history = node("section", "brief-card");
  history.append(node("h2", "", "Automation runs"),
    node("p", "task-meta", `Recent: ${h.done} done · ${h.failed} failed · ${h.missed} missed · ${h.interrupted} interrupted`));
  const runState = { done: "operational", failed: "unavailable" };
  for (const run of h.runs.slice(0, 10)) {
    const row = node("div", "service");
    const body = node("div", "task-body");
    body.append(node("div", "task-title", run.name),
      node("div", "task-meta", [run.time, run.reason, run.error].filter(Boolean).join(" · ")));
    row.append(body, node("span", `state ${runState[run.status] || "degraded"}`, run.status));
    history.append(row);
  }
  if (!h.runs.length) history.append(node("p", "empty", "No runs yet."));

  const i = data.installation;
  const devices = factCard("Devices and ownership", [
    ["This installation", `${i.name} · ID ${i.id}`],
    ["Mode", i.mode],
    ["Scheduled work", i.scheduling ? "Runs on this computer" : `Not here. ${i.why}`],
    ["Remote access", !i.remote ? "Off" : i.listening ? "On, encrypted" : "On, restart NOVA to open it"],
    ["Paired devices", `${i.paired} (${i.signed_in} signed in)`],
  ]);

  $("health-cards").replaceChildren(services, devices, computer, model, app, history);
  healthAutoTest(data);

  // Don't overwrite a number while it is being typed.
  if (!$("health-limits").contains(document.activeElement)) {
    $("health-limit-fields").replaceChildren(...Object.entries(data.thresholds).map(([name, value]) => {
      const label = node("label", "field", data.threshold_labels[name]);
      const input = node("input");
      input.type = "number";
      input.name = name;
      input.value = value;
      input.required = true;
      label.append(input);
      return label;
    }));
  }
}

// Email and calendar are read once, read-only, the first time this page opens in a session (nothing is sent or kept).
let healthAutoTested = false;
async function healthAutoTest(data) {
  if (healthAutoTested) return;
  const waiting = (data.services || []).some((s) => ["email", "calendar"].includes(s.id) && s.state === "untested");
  if (!waiting) return;
  healthAutoTested = true;
  try { await healthCall("connections"); await loadHealth(); } catch { /* the button still works */ }
}

$("health-refresh").onclick = () => waRun($("health-refresh"), loadHealth);
$("health-test-model").onclick = () => waRun($("health-test-model"), async () => {
  $("health-result").textContent = "Asking the model…";
  try {
    const { seconds } = await healthCall("model");
    $("health-result").textContent = `The model answered in ${seconds} s.`;
  } catch (err) { $("health-result").textContent = ""; throw err; }
  await loadHealth();
});
$("health-test-connections").onclick = () => waRun($("health-test-connections"), async () => {
  $("health-result").textContent = "Reading calendar and email once…";
  try {
    await healthCall("connections");
    $("health-result").textContent = "Calendar and email tested.";
  } catch (err) { $("health-result").textContent = ""; throw err; }
  await loadHealth();
});
$("health-limits").onsubmit = async (event) => {
  event.preventDefault();
  const thresholds = Object.fromEntries([...$("health-limit-fields").querySelectorAll("input")]
    .map((i) => [i.name, Number(i.value)]));
  try {
    await healthCall("thresholds", { thresholds });
    $("health-saved").textContent = "Saved.";
    document.activeElement.blur();
    await loadHealth();
  } catch (err) { $("health-saved").textContent = err.message; }
};
// The report is shown first; downloading it is your choice.
$("health-report").onclick = () => waRun($("health-report"), async () => {
  const { report } = await healthCall("report");
  $("health-report-text").textContent = report;
  const link = $("health-download");
  if (link.href) URL.revokeObjectURL(link.href);
  link.href = URL.createObjectURL(new Blob([report], { type: "text/plain" }));
  $("health-report-box").hidden = false;
});
$("tab-health").onclick = () => showView("health");
setInterval(() => {
  if (!$("health-view").hidden && document.visibilityState === "visible") loadHealth().catch(() => {});
}, 60000);
