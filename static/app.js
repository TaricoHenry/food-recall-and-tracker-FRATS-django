// Small helpers. Every page also works without this file.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) return event.preventDefault();
  if (form.method === "post") {
    // The server ignores repeats too; this only avoids a second click.
    setTimeout(() => form.querySelectorAll("button").forEach((b) => (b.disabled = true)), 0);
    window.addEventListener("pageshow", () => form.querySelectorAll("button").forEach((b) => (b.disabled = false)), { once: true });
  }
});

function say(text, tone) {
  const note = document.createElement("p");
  note.className = `note ${tone}`;
  note.textContent = text;
  document.getElementById("messages").replaceChildren(note);
  note.scrollIntoView({ block: "center" });
}

// Exports: say "ready" only once the whole file has arrived.
document.addEventListener("click", async (event) => {
  const link = event.target.closest("a[data-export]");
  if (!link) return;
  event.preventDefault();
  if (link.getAttribute("aria-busy")) return;
  link.setAttribute("aria-busy", "true");
  try {
    const response = await fetch(link.href, { headers: { "X-Requested-With": "fetch" } });
    const type = response.headers.get("Content-Type") || "";
    if (!response.ok || response.redirected || type.startsWith("text/html")) {
      const body = type.includes("json") ? await response.json() : {};
      throw new Error(body.error || "The file couldn't be created. Nothing was saved. Try again.");
    }
    const file = await response.blob();
    const name = (response.headers.get("Content-Disposition") || "").match(/filename="(.+?)"/)?.[1] || "report";
    const save = document.createElement("a");
    save.href = URL.createObjectURL(file);
    save.download = name;
    save.click();
    setTimeout(() => URL.revokeObjectURL(save.href), 60000);
    say(`${name} is ready and has been sent to your downloads.`, "success");
  } catch (error) {
    say(error instanceof TypeError ? "The connection was lost. Nothing was saved. Try again." : error.message, "error");
  } finally {
    link.removeAttribute("aria-busy");
  }
});

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-remove-line]")) {
    const lines = document.querySelectorAll(".order-line");
    const line = event.target.closest(".order-line");
    if (lines.length > 1) line.remove();
    else line.querySelectorAll("select, input").forEach((x) => (x.value = ""));
  }
});
