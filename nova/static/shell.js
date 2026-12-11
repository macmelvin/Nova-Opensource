/* Sidebar, welcome cards and other things that belong to the whole window. */
const narrow = window.matchMedia("(max-width: 820px)");

function sidebarOpen() {
  return narrow.matches ? document.body.classList.contains("side-open")
    : !document.body.classList.contains("side-off");
}
function setSidebar(open) {
  document.body.classList.toggle(narrow.matches ? "side-open" : "side-off", narrow.matches ? open : !open);
  for (const el of document.querySelectorAll(".side-toggle")) el.setAttribute("aria-expanded", String(open));
}
// Only the overlay on small screens closes by itself.
function closeSidebar() {
  if (narrow.matches && sidebarOpen()) setSidebar(false);
}

for (const header of document.querySelectorAll("main > header")) {
  const toggle = $("new").querySelector("svg").cloneNode(true);
  toggle.innerHTML = '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>';
  const button = node("button", "side-toggle");
  button.type = "button";
  button.setAttribute("aria-label", "Show or hide the sidebar");
  button.setAttribute("aria-controls", "side");
  button.setAttribute("aria-expanded", String(!narrow.matches));
  button.append(toggle);
  button.onclick = () => setSidebar(!sidebarOpen());
  header.prepend(button);
}
$("scrim").onclick = () => setSidebar(false);
$("new").addEventListener("click", closeSidebar);
$("list").addEventListener("click", closeSidebar);
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeSidebar(); });

$("skip").onclick = (event) => {
  event.preventDefault();
  const view = document.querySelector("main:not([hidden])");
  view.tabIndex = -1;
  view.focus();
};
$("error-close").onclick = () => showError("");

$("messages").addEventListener("click", (event) => {
  const tile = event.target.closest("[data-do]");
  if (!tile) return;
  const what = tile.dataset.do;
  if (what === "briefing") {
    $("input").value = "Give me today's briefing";
    $("form").requestSubmit();
  } else if (what === "tasks") showView("tasks");
  else if (what === "replies") showView("inbox");
  else if (what === "documents") showView("brain");
  else {
    $("use-web").checked = true;
    $("use-brain").checked = false;
    $("input").placeholder = "What should I search for?";
    $("input").focus();
  }
});

// The message box grows with what you type.
function fitInput() {
  const box = $("input");
  box.style.height = "38px";
  box.style.height = `${Math.min(box.scrollHeight, 160)}px`;
  box.style.overflowY = box.scrollHeight > 160 ? "auto" : "hidden";
}
$("input").addEventListener("input", fitInput);
$("form").addEventListener("submit", () => setTimeout(fitInput));
