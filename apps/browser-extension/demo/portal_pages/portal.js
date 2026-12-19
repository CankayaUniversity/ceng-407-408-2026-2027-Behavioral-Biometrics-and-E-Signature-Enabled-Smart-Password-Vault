// Shared by the three demo portals. Watches the session cookie so an ended
// session is visible at once, even in a tab that was left open.
(function () {
  var badge = document.getElementById("session-state")
  if (!badge) return
  var INTERVAL_MS = 2000
  function ended() {
    badge.textContent = "Oturum sonlandırıldı"
    badge.classList.add("ended")
    window.setTimeout(function () { window.location.replace("/login?expired=1") }, 600)
  }
  function check() {
    fetch("/session", { cache: "no-store", credentials: "same-origin" })
      .then(function (response) { if (response.status === 401) ended() })
      .catch(function () { /* the server is gone, keep the page as it is */ })
  }
  window.setInterval(check, INTERVAL_MS)
  document.addEventListener("visibilitychange", function () { if (!document.hidden) check() })
})()
