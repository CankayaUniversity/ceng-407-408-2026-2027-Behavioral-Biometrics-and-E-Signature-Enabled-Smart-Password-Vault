(function () {
  var MESSAGES = [
    { from: "Görkem Çelik", time: "09:12", subject: "Demo provası",
      body: ["Selam Doğukan,", "Sunumdan önce demoyu birlikte beş kez baştan sona deneyelim. İkinci bilgisayarı ben getiriyorum.", "Görkem"] },
    { from: "CENG 407", time: "08:47", subject: "Proje sunumları: 28 Aralık 09:30",
      body: ["Merhaba,", "Sunumlar pazartesi 09:30’da başlıyor. Her ekip en az iki bilgisayar getirmeli: biri slaytlar, biri demo için.", "Sunum dosyasını GitHub wiki’ye eklemeyi unutmayın."] },
    { from: "Oğuz Arda Orhan", time: "08:30", subject: "Kasa ve şifreleme slaytları",
      body: ["Selam,", "Kasa ve şifreleme anlatımını bitirdim. Süreyi tuttum, 3 dakika 20 saniye sürüyor.", "Oğuz"] },
    { from: "İbrahim Kaan Karaman", time: "Dün", subject: "Test sonuçları",
      body: ["Selam,", "Arka uç testlerinin hepsi geçti. Sonuç slaytını buna göre anlatacağım.", "Kaan"] },
    { from: "CENG 480", time: "Dün", subject: "Machine Learning: ders notları",
      body: ["Merhaba,", "Bu haftanın ders notları eklendi."] },
    { from: "CENG 393", time: "Pzt", subject: "Computer Networks: ders notları",
      body: ["Merhaba,", "Bu haftanın ders notları eklendi."] }
  ]
  var list = document.getElementById("messages")
  var reader = document.getElementById("reader")
  function show(index) {
    var mail = MESSAGES[index]
    reader.textContent = ""
    var title = document.createElement("h2"); title.textContent = mail.subject
    var meta = document.createElement("p"); meta.className = "meta"; meta.textContent = mail.from + " · " + mail.time
    reader.appendChild(title); reader.appendChild(meta)
    mail.body.forEach(function (line) {
      var p = document.createElement("p"); p.textContent = line; reader.appendChild(p)
    })
  }
  list.addEventListener("click", function (event) {
    var item = event.target.closest("li")
    if (!item) return
    Array.prototype.forEach.call(list.children, function (li) { li.classList.remove("on") })
    item.classList.add("on")
    item.classList.remove("unread")
    show(Number(item.dataset.id))
  })
  // A small compose form for the typing demo. Nothing is sent or stored.
  function compose() {
    reader.textContent = ""
    var form = document.createElement("form"); form.className = "compose-form"
    var title = document.createElement("h2"); title.textContent = "Yeni ileti"
    var to = document.createElement("input"); to.type = "text"; to.placeholder = "Kime"; to.setAttribute("aria-label", "Kime"); to.autocomplete = "off"
    var text = document.createElement("textarea"); text.placeholder = "İletinizi yazın"; text.setAttribute("aria-label", "İleti"); text.spellcheck = false
    var send = document.createElement("button"); send.type = "submit"; send.textContent = "Gönder"
    form.appendChild(title); form.appendChild(to); form.appendChild(text); form.appendChild(send)
    form.addEventListener("submit", function (event) {
      event.preventDefault()
      reader.textContent = ""
      var done = document.createElement("p"); done.textContent = "İleti gönderildi (demo)."; reader.appendChild(done)
    })
    reader.appendChild(form)
    text.focus()
  }
  document.querySelector(".compose").addEventListener("click", compose)
  show(0)
})()
