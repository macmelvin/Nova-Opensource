/* Memory tab and the cards shown in chat. Everything shown comes from stored data, not the model. */
function button(label, onClick) {
  const el = node("button", "", label);
  el.type = "button";
  el.onclick = onClick;
  return el;
}

function card(text, items = [], actions = []) {
  $("messages").querySelector(".empty")?.remove();
  const el = node("div", "msg assistant card");
  el.append(node("p", "", text));
  if (items.length) {
    const list = node("ul");
    list.append(...items);
    el.append(list);
  }
  if (actions.length) {
    const row = node("div", "row");
    row.append(...actions);
    el.append(row);
  }
  $("messages").append(el);
  el.scrollIntoView({ block: "end" });
  return el;
}

// Runs an action from a card and replaces the card with the outcome.
function act(el, work, done) {
  return async () => {
    try {
      await work();
      el.replaceChildren(node("p", "", done));
      showError("");
      loadMemory().catch(() => {});
    } catch (err) { showError(err.message); }
  };
}

const forgetMemory = (id) => api(`/api/memory/${id}`, { method: "DELETE" });

function showMemoryResult(result) {
  const say = (en, zh) => (result.chinese ? zh : en);
  if (result.action === "saved") {
    const extra = result.sensitive ? say(" This is sensitive; you can delete it in the Memory tab.", "这属于敏感信息，可在“记忆”页删除。") : "";
    const el = card((result.created ? say("✓ Remembered: ", "✓ 已记住：") : say("I already remember: ", "我已经记得：")) + result.item.text + extra);
    if (result.created) {
      const row = node("div", "row");
      row.append(button(say("Undo", "撤销"), act(el, () => forgetMemory(result.item.id), say("Removed.", "已撤销。"))));
      el.append(row);
    }
    loadMemory().catch(() => {});
  } else if (result.action === "recall") {
    if (!result.items.length) return card(say("I don't have anything saved about that.", "我没有保存相关的记忆。"));
    card(say("Here is what I have saved:", "我记得这些：") + (result.enabled ? "" : say(" (memory is turned off)", "（记忆已关闭）")),
      result.items.map((m) => node("li", "", m.text)));
  } else if (result.action === "forget") {
    if (!result.items.length) return card(say("I found nothing saved that matches.", "没有找到相关的记忆。"));
    const el = card(say("Delete which memory? This cannot be undone.", "要删除哪一条？删除后无法恢复。"));
    const list = node("ul");
    for (const m of result.items) {
      const li = node("li", "", m.text + " ");
      li.append(button(say("Forget", "忘记"), async () => {
        try {
          await forgetMemory(m.id);
          li.replaceChildren(node("s", "", m.text), say(" — forgotten", " — 已忘记"));
          loadMemory().catch(() => {});
        } catch (err) { showError(err.message); }
      }));
      list.append(li);
    }
    el.append(list);
  } else if (result.action === "conflict" || result.action === "correct") {
    const el = card(say(`New: “${result.text}”`, `新内容：“${result.text}”`));
    const row = node("div", "row");
    for (const old of result.items) {
      row.append(button(say(`Replace “${old.text}”`, `替换“${old.text}”`),
        act(el, () => send("POST", "/api/memory", { text: result.text, replace_id: old.id }), say("✓ Updated.", "✓ 已更新。"))));
    }
    row.append(button(result.items.length ? say("Keep both", "两条都保留") : say("Save as new", "保存为新记忆"),
      act(el, () => send("POST", "/api/memory", { text: result.text, keep_both: true }), say("✓ Saved.", "✓ 已保存。"))),
      button(say("Cancel", "取消"), () => el.remove()));
    el.append(row);
  }
}

function offerToRemember(text) {
  const chinese = /[一-鿿]/.test(text);
  const el = card(chinese ? `要记住“${text}”吗？` : `Remember this? “${text}”`);
  el.classList.add("offer");
  const row = node("div", "row");
  row.append(
    button(chinese ? "记住" : "Remember", async () => {
      try {
        const response = await send("POST", "/api/memory", { text, suggested: true });
        await response.json();
        el.replaceChildren(node("p", "", chinese ? "✓ 已记住。" : "✓ Remembered."));
        loadMemory().catch(() => {});
      } catch (err) { showError(err.message); }
    }),
    button(chinese ? "不用" : "No thanks", () => el.remove()));
  el.append(row);
}

function memoryRow(m) {
  const row = node("li", `task ${m.enabled ? "" : "off"}`);
  const body = node("div", "task-body");
  body.append(node("div", "task-title", m.text),
    node("div", "task-meta", `${m.source} · ${m.updated.slice(0, 10)}`
      + (m.withheld ? " · not used: it reads like an instruction"
        : m.waiting ? " · not used until you approve it" : "")));
  const change = async (fields) => {
    try {
      await send("PATCH", `/api/memory/${m.id}`, fields);
      showError("");
    } catch (err) { showError(err.message); }
    await loadMemory();
  };
  const toggle = (label, key) => {
    const wrap = node("label", "inline");
    const box = node("input");
    box.type = "checkbox";
    box.checked = m[key];
    box.onchange = () => change({ [key]: box.checked });
    wrap.append(box, label);
    return wrap;
  };
  row.append(body, toggle("On", "enabled"), toggle("Use first", "pinned"),
    ...(m.waiting && !m.withheld ? [button("Approve", () => change({ approve: true }))] : []),
    button("Edit", () => {
      const text = prompt("Edit memory", m.text)?.trim();
      if (text) change({ text });
    }),
    button("Delete", async () => {
      if (!confirm(`Delete this memory? "${m.text}"`)) return;
      try { await forgetMemory(m.id); } catch (err) { showError(err.message); }
      await loadMemory();
    }));
  return row;
}

async function loadMemory() {
  const data = await (await api("/api/memory")).json();
  $("memory-enabled").checked = data.enabled;
  if (!data.items.length) {
    $("memory-list").replaceChildren(node("div", "empty", "Nothing saved yet. In chat, try: Remember that I prefer short answers"));
    return;
  }
  const list = node("ul");
  list.append(...[...data.items].reverse().map(memoryRow));
  $("memory-list").replaceChildren(list);
}

$("memory-enabled").onchange = async () => {
  try { await send("PATCH", "/api/memory-settings", { enabled: $("memory-enabled").checked }); }
  catch (err) { showError(err.message); }
  await loadMemory();
};
$("memory-form").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("memory-input").value.trim();
  if (!text) return;
  try {
    await send("POST", "/api/memory", { text });
    $("memory-input").value = "";
    showError("");
  } catch (err) { showError(err.message); }
  await loadMemory();
};
$("tab-memory").onclick = () => showView("memory");
