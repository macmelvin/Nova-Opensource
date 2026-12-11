/* Applied before the page is drawn, so there is no flash of the wrong colours. */
function applyTheme(choice) {
  if (choice === "light" || choice === "dark") document.documentElement.dataset.theme = choice;
  else delete document.documentElement.dataset.theme; // follow the Mac
}
const savedTheme = () => localStorage.getItem("nova.theme") || "auto";
applyTheme(savedTheme());
