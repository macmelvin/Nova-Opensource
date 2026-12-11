document.getElementById("pair-form").onsubmit = async (event) => {
  event.preventDefault();
  const result = document.getElementById("pair-result");
  result.textContent = "Pairing…";
  try {
    const response = await fetch("/api/remote/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: document.getElementById("pair-code").value,
                             name: document.getElementById("pair-name").value }),
    });
    if (response.ok) return location.reload();
    result.textContent = (await response.json()).error;
  } catch (err) {
    result.textContent = "Could not reach NOVA.";
  }
};
