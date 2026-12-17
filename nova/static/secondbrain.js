// Second Brain: your own notes, tags, pictures, PDFs and short videos. Everything from the server is shown with
// textContent, never as HTML. PDFs and videos are offered as downloads, never opened inline.
let secondTag = "";
let secondTimer = null;

const secondQuery = () => new URLSearchParams({ q: $("second-query").value.trim(), tag: secondTag }).toString();

async function loadSecond() {
  const data = await (await api(`/api/second?${secondQuery()}`)).json();
  $("second-count").textContent = `${data.total} ${data.total === 1 ? "entry" : "entries"}`;
  const chips = [node("button", "wa-chip" + (secondTag ? "" : " on"), "All")];
  chips[0].type = "button";
  chips[0].onclick = () => { secondTag = ""; loadSecond().catch(() => {}); };
  for (const tag of data.tags) {
    const chip = node("button", "wa-chip" + (secondTag === tag ? " on" : ""), `#${tag}`);
    chip.type = "button";
    chip.onclick = () => { secondTag = tag; loadSecond().catch(() => {}); };
    chips.push(chip);
  }
  $("second-tagchips").replaceChildren(...chips);
  const list = $("second-list");
  if (!data.items.length) {
    list.replaceChildren(node("p", "empty", data.total ? "Nothing matches." : "Nothing saved yet. Write a note above, or add a picture, PDF or video."));
    return;
  }
  list.replaceChildren(...data.items.map(secondCard));
}

function secondCard(item) {
  const card = node("article", "second-card");
  const top = node("div", "second-top");
  const pin = node("button", "wa-chip", item.pinned ? "★ Pinned" : "☆ Pin");
  pin.type = "button";
  pin.title = item.pinned ? "Unpin" : "Pin to the top";
  pin.onclick = async () => { await send("POST", "/api/second/update", { id: item.id, pinned: !item.pinned }); loadSecond().catch(() => {}); };
  const remove = node("button", "wa-chip", "Delete");
  remove.type = "button";
  remove.onclick = async () => {
    if (!confirm("Delete this entry and its files? This cannot be undone.")) return;
    await send("POST", "/api/second/delete", { id: item.id });
    loadSecond().catch(() => {});
  };
  top.append(node("span", "task-meta", item.created.replace("T", " ").slice(0, 16)), pin, remove);
  card.append(top);
  if (item.text) card.append(node("p", "second-text", item.text));
  if (item.tags.length) {
    const tags = node("div", "wa-chips");
    for (const tag of item.tags) {
      const chip = node("button", "wa-chip", `#${tag}`);
      chip.type = "button";
      chip.onclick = () => { secondTag = tag; loadSecond().catch(() => {}); };
      tags.append(chip);
    }
    card.append(tags);
  }
  for (const file of item.files) card.append(secondFile(item.id, file));
  return card;
}

function secondFile(itemId, file) {
  const wrap = node("div", "second-file");
  const link = `/api/second/file?id=${encodeURIComponent(itemId)}&file=${encodeURIComponent(file.id)}`;
  if (file.kind === "image") {
    const picture = node("img", "second-picture");
    picture.src = link;
    picture.alt = file.name;
    picture.loading = "lazy";
    wrap.append(picture);
  } else {
    const download = node("a", "", `${file.kind === "video" ? "Video" : "PDF"} · ${file.name}`);
    download.href = link;
    download.download = file.name;
    wrap.append(download);
  }
  const gone = node("button", "wa-chip", "Remove file");
  gone.type = "button";
  gone.onclick = async () => {
    await send("POST", "/api/second/filedelete", { id: itemId, file: file.id });
    loadSecond().catch(() => {});
  };
  wrap.append(gone);
  return wrap;
}

$("second-form").onsubmit = (event) => {
  event.preventDefault();
  const text = $("second-text").value.trim();
  const files = [...$("second-files").files];
  if (!text && !files.length) return showError("Write a note, or choose a file to keep.");
  waRun($("second-form").querySelector("button"), async () => {
    const tags = $("second-tags").value;
    const item = await (await send("POST", "/api/second/item", { text: text || "Saved files", tags })).json();
    for (const file of files) {
      const query = new URLSearchParams({ id: item.id, name: file.name }).toString();
      await api(`/api/second/file?${query}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    }
    $("second-text").value = "";
    $("second-tags").value = "";
    $("second-files").value = "";
    await loadSecond();
  });
};

$("second-query").oninput = () => {
  clearTimeout(secondTimer);
  secondTimer = setTimeout(() => loadSecond().catch(() => {}), 300);
};

$("tab-second").onclick = () => showView("second");
