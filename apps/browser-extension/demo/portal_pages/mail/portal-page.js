(function () {
  var MESSAGES = [
    { from: "Öğrenci İşleri", time: "09:12", subject: "Not itiraz süreci hakkında",
      body: ["Merhaba,", "Dönem sonu not itirazları bu hafta cuma gününe kadar alınacaktır. İtirazlarınızı ilgili dersin öğretim üyesine iletebilirsiniz.", "Öğrenci İşleri Daire Başkanlığı"] },
    { from: "Dr. Ayşe Kaya", time: "08:47", subject: "Veri tabanı dersi proje teslimi",
      body: ["Merhaba,", "Proje tesliminde ER diyagramı ve örnek sorgular da yer almalı. Teslim tarihi değişmedi.", "Dr. Ayşe Kaya"] },
    { from: "Kütüphane", time: "08:30", subject: "Ödünç aldığınız kitabın süresi doluyor",
      body: ["Merhaba,", "Ödünç aldığınız bir kitabın iade süresi iki gün içinde dolacaktır. Süreyi kütüphane sayfasından uzatabilirsiniz."] },
    { from: "Bilgi İşlem", time: "Dün", subject: "Planlı bakım: cumartesi 02:00",
      body: ["Merhaba,", "Cumartesi 02:00 ile 04:00 arasında bazı kampüs hizmetleri kısa süreli erişilemez olabilir."] },
    { from: "Kariyer Merkezi", time: "Dün", subject: "Staj fuarı kayıtları açıldı",
      body: ["Merhaba,", "Bu dönemki staj fuarı için kayıtlar açıldı. Özgeçmişini hazırlamayı unutma."] },
    { from: "Mehmet Aksoy", time: "Pzt", subject: "Grup çalışması için toplantı",
      body: ["Selam,", "Perşembe öğleden sonra kütüphanede buluşalım mı? Sunum sırasını da konuşuruz."] }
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
  show(0)
})()
