// The prompt page has no script of its own. This isolated preload fills in the
// text and reports one answer.
const { ipcRenderer } = require("electron")

window.addEventListener("DOMContentLoaded", async () => {
  const text = await ipcRenderer.invoke("fill-prompt:details")
  if (!text) return
  for (const id of ["heading", "first", "second"]) document.getElementById(id).textContent = text[id] ?? ""
  const answer = approved => event => {
    if (!event.isTrusted) return
    for (const button of document.querySelectorAll("button")) button.disabled = true
    void ipcRenderer.invoke("fill-prompt:answer", approved)
  }
  document.getElementById("scan").addEventListener("click", answer(true))
  document.getElementById("cancel").addEventListener("click", answer(false))
})
