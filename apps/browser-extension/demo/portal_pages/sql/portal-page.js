// The panel never talks to a database. It shows a fixed sample result so the
// page looks alive during the demo.
(function () {
  var COLUMNS = ["kod", "ad", "ortalama"]
  var ROWS = [
    ["BG401", "Bilgi Güvenliği", "84,3"],
    ["CEN305", "Veri Tabanı Yönetimi", "79,6"],
    ["CEN301", "İşletim Sistemleri", "75,1"],
    ["CEN310", "Yazılım Mühendisliği", "72,8"],
    ["MAT201", "Ayrık Matematik", "69,4"]
  ]
  var out = document.getElementById("out")
  var info = document.getElementById("info")
  document.getElementById("run").addEventListener("click", function () {
    var table = document.createElement("table")
    var head = table.createTHead().insertRow()
    COLUMNS.forEach(function (name) {
      var th = document.createElement("th"); th.textContent = name; head.appendChild(th)
    })
    var body = table.createTBody()
    ROWS.forEach(function (row) {
      var tr = body.insertRow()
      row.forEach(function (cell) { tr.insertCell().textContent = cell })
    })
    out.className = ""
    out.textContent = ""
    out.appendChild(table)
    info.textContent = ROWS.length + " satır · 12 ms"
  })
})()
