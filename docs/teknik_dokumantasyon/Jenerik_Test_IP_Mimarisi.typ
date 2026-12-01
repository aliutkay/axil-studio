// Kart arayüzlerinin test ve doğrulaması için katmanlı, jenerik FPGA IP mimarisi — Typst kaynağı
// Derleme (bu klasörde):  py -c "import typst; typst.compile('Jenerik_Test_IP_Mimarisi.typ', output='Jenerik_Test_IP_Mimarisi.pdf')"

#let title-short = [Jenerik Test ve Doğrulama IP Mimarisi]
#let rev = "Rev. 5"
#let rev-date = "30 Kasım 2026"

#set document(
  title: "Kart Arayüzlerinin Test ve Doğrulaması için Katmanlı, Jenerik FPGA IP Mimarisi",
  keywords: ("FPGA IP kütüphanesi", "sürücü IP", "komut sıralayıcı", "ara bağlantı", "test ve doğrulama"),
)
#let body-header = {
  set text(8.5pt, fill: luma(90))
  title-short
  h(1fr)
  [Teknik Rapor · #rev]
  v(-6pt)
  line(length: 100%, stroke: 0.4pt + luma(150))
}
#let page-footer = context {
  set text(8.5pt, fill: luma(90))
  align(center, counter(page).display())
}
#set page(paper: "a4", margin: (x: 2.3cm, top: 2.6cm, bottom: 2.4cm), numbering: none, header: none, footer: none)
#set text(font: "New Computer Modern", size: 10pt, lang: "tr")
#set par(justify: true, leading: 0.62em, first-line-indent: 0em, spacing: 0.95em)
#set heading(numbering: "1.1")
#show heading.where(level: 1): it => {
  v(1.0em)
  set text(14pt, weight: "bold")
  block(below: 0.8em, it)
}
#show heading.where(level: 2): it => {
  v(0.6em)
  set text(11.5pt, weight: "bold")
  block(below: 0.5em, it)
}
#set figure(gap: 0.8em)
#show figure.caption: it => {
  set text(9.5pt)
  set par(justify: true)
  block(width: 100%, inset: (x: 0.6cm))[*#it.supplement #context it.counter.display(it.numbering).* #it.body]
}
#show figure.where(kind: table): set figure(supplement: [Tablo])
#show figure.where(kind: table): set figure.caption(position: top)
#show figure.where(kind: image): set figure(supplement: [Şekil])
#set table(stroke: none, inset: (x: 5pt, y: 3.6pt))
#show table: set text(9pt)
#show table: set par(justify: false)
#set ref(supplement: it => {
  if it.func() == heading { [Bölüm] } else { it.supplement }
})
#show raw: set text(font: "DejaVu Sans Mono", size: 8.6pt)

// ------------------------------------------------------------------ yardımcılar
#let toprule = table.hline(stroke: 0.8pt)
#let midrule = table.hline(stroke: 0.45pt)
#let botrule = table.hline(stroke: 0.8pt)

#let c-l3  = rgb("#FBE3CF")
#let c-l2  = rgb("#D9EEF7")
#let c-arb = rgb("#E6E0F3")
#let c-l1  = rgb("#D6EFE6")
#let c-l0  = rgb("#F2F2F2")
#let ink   = rgb("#1A1A1A")

#let bx(body, fill: white, h: auto) = rect(
  width: 100%, height: h, inset: (x: 6pt, y: 7pt), radius: 3pt, stroke: 0.6pt + luma(110), fill: fill,
  align(center + horizon, text(9pt, fill: ink, body)),
)
#let bar(body) = rect(
  width: 100%, inset: (x: 4pt, y: 3pt), radius: 1pt, fill: luma(70),
  align(center, text(7.5pt, fill: white, weight: "bold", tracking: 0.8pt, body)),
)
#let side(body) = align(left + horizon, text(8.5pt, fill: luma(70), body))
#let arr = align(center + horizon, text(12pt, fill: luma(90))[→])
#let darr = align(center + horizon, text(10pt, fill: luma(110))[↓])

// ------------------------------------------------------------------ kapak
#v(4.6cm)
#align(center)[
  #text(9pt, tracking: 2pt, fill: luma(90))[TEKNİK RAPOR]
  #v(0.9cm)
  #line(length: 70%, stroke: 0.6pt + luma(120))
  #v(0.6cm)
  #text(17pt, weight: "bold")[Kart Arayüzlerinin Test ve Doğrulaması için \ Katmanlı, Jenerik FPGA IP Mimarisi]
  #v(0.6cm)
  #line(length: 70%, stroke: 0.6pt + luma(120))
  #v(1.2cm)
  #text(11pt)[Dondurulmuş Arayüz IP'leri · Entegre Sürücü IP'leri · \ Senaryoya Özgü Konfigürasyon ve Veri Toplama]
  #v(5.0cm)
  #text(10.5pt)[#rev \ #rev-date]
]

// ------------------------------------------------------------------ ön kısım
#pagebreak()
#set page(numbering: "i", footer: page-footer)
#counter(page).update(1)

#heading(numbering: none, outlined: true)[Özet]
Kartlardaki arayüzlerin ve bu arayüzlere bağlı entegrelerin testinde kullanılan FPGA kodları bugüne kadar her projede, entegrenin test senaryosundaki durumuna ve koşullarına göre yeniden hazırlanmış; çoğunlukla sistem FPGA projesinden alınarak elle uyarlanmıştır. Aynı uyarlama yükü sistem FPGA projelerinde de yaşanmakta; kütüphanedeki bir IP'nin her projede yeniden düzenlenmesi yeniden doğrulama gerektirmekte ve projelerin çıkış tarihini ötelemektedir.

Bu raporda, söz konusu sorunu kökünden çözmek üzere tasarlanan katmanlı ve jenerik bir FPGA IP mimarisi ele alınmaktadır. Mimarinin temel fikri, değişim sıklığı farklı olan üç bilgiyi birbirinden ayırmaktır: *arayüz standardının kuralları*, *bir entegrenin nasıl sürüleceği* ve *test senaryosu*. Standardın kuralları, yapılandırma yazmaçları ve hata bayrakları bulunan, doğrulandıktan sonra dondurulan *arayüz IP'lerinde* yaşar. Entegre bilgisi, her entegre için bir kez yazılan ve entegrenin özelliklerini kendi yazmaç yapısıyla kapsayan *sürücü IP'lerinde* yaşar. Senaryo ise sürücülerin üstündeki programlanabilir bir *komut sıralayıcıda* yaşar: sıralayıcı test senaryosuna göre sürücülere komut gönderir, sonuçları toplar ve değerlendirir. Tüm bloklar yaygın bir standart veri yolu mimarisi üzerinde, komut sıralayıcıların ve ara bağlantıların oluşturduğu hiyerarşik bir yapıda birleştirilir. Proje ve senaryoya göre değişen tek şey, sıralayıcılara yüklenen programlar ve parametrelerdir.

Rapor; mimarinin katmanlarını, çalışma mantığını, çözdüğü sorunları ve sağladığı avantajları anlatmakta, mimariyi haberleşme, video ve ayrık/analog arayüz örnekleri üzerinden değerlendirmektedir.

#v(0.3em)
*Anahtar kelimeler:* FPGA IP kütüphanesi, kart arayüzleri, sürücü IP'si, komut sıralayıcı, hiyerarşik veri yolu, test ve doğrulama, yeniden kullanılabilirlik.

#v(1.2em)
#[
  #set text(10pt)
  #set par(leading: 0.55em, spacing: 0.7em)
  #outline(title: [İçindekiler], indent: 1.2em, depth: 2)
]

// ================================================================== GÖVDE
#pagebreak()
#set page(numbering: "1", header: body-header, footer: page-footer)
#counter(page).update(1)

= Giriş <sec:giris>

== Problem tanımı

Bu raporda, bir kartın dış dünyaya ve kart üzerindeki entegrelere açılan tüm elektriksel arayüzler için *kart arayüzleri* (giriş/çıkış arayüzleri) terimi kullanılmaktadır. Bu kapsama haberleşme arayüzleri (I²C, SPI, RS-232/422/485, ARINC-429, CAN, Ethernet), video giriş ve çıkışları, ayrık giriş/çıkışlar ile ADC/DAC gibi analog dönüştürücü arayüzleri girer.

Kart arayüzleri ve bunlara bağlı entegreler, FPGA üzerinde koşan test kodlarıyla sınanır. Mevcut uygulamada bu kodlar her projede, entegrenin test senaryosundaki durumuna ve koşullarına göre hazırlanmakta; başlangıç noktası olarak da çoğunlukla sistem FPGA projesinin ilgili bölümü alınmaktadır. Sistem projesindeki kod ise sistemin ihtiyacına göre şekillenmiştir. Örneğin bir I²C bloğu yalnızca o karttaki sıcaklık algılayıcısını sabit bir adreste ve sabit bir periyotla okumak üzere yazılmıştır; protokol mantığı, entegrenin kullanım biçimi ve sistemin ihtiyacı aynı durum makinesinde iç içedir. Bu blok teste alındığında, testin istediği her şey (farklı hız, hatalı yanıta karşı davranış, tekrar, süre ölçümü) bu yapının içine elle eklenir; aynı veri yoluna ikinci bir entegre eklendiğinde veya entegre başka bir projeye taşındığında iş baştan yapılır.

== Sorunun kökü

Sorunun kökü, *değişim sıklığı birbirinden çok farklı olan bilgilerin aynı kod bloğunda bulunmasıdır*. Bir arayüz standardının kuralları on yıllarca değişmez; bir entegrenin nasıl sürüleceği o entegre seçildiği sürece değişmez; test senaryosu ise her projede, hatta her test adımında değişir. Bu üç bilgi tek blokta toplandığında en sık değişenin değişim hızı bloğun tamamına yayılır. Sonuçları şunlardır:

- *Tekrarlanan geliştirme ve doğrulama:* Aynı entegre için yazılmış kod her projede yeniden uyarlanır ve her uyarlama yeniden doğrulanır.
- *Test altyapısının hata kaynağı olması:* Doğrulanmamış bir uyarlama, bulunan bir arızanın kartta mı test kodunda mı olduğunu ayrıştırılamaz kılar.
- *Takvim kaybı:* Aynı yük sistem FPGA projelerinde de yaşanır ve projelerin çıkış tarihini öteler.
- *Bilginin kaybolması:* Bir entegreyi sürmenin incelikleri projeye özgü kodun içine dağılır ve sonraki projede yeniden keşfedilir.

== Hedefler

Ekip olarak test ve doğrulama için jenerik bir kütüphaneleşme çalışması hedeflenmiş ve şu ilkeler belirlenmiştir:

+ Entegrelerin arayüzü, senaryodan bağımsız olarak kendi standardına göre *eksiksiz* gerçeklenecek; kod yapılandırma yazmaçları ve hata bayrakları içerecektir.
+ Bu arayüz IP'leri standarda göre doğrulandıktan sonra *dondurulacaktır*.
+ Bu sabit kütüphanenin üzerine *her entegre için sabit bir sürücü IP'si* yazılacaktır.
+ Sürücü IP'leri proje ve test senaryosuna göre değişmeyen jenerik IP'ler olacaktır.
+ Proje ve senaryoya göre değişen *yalnızca*, sürücülerin üst bloğundaki konfigürasyon ve veri toplama blokları olacaktır.

// ==================================================================
= Mimari <sec:mimari>

== Katmanlar

Mimari, FPGA işlevlerini *ne zaman değiştikleri* sorusuna göre katmanlara ayırır (@fig:katman). Her katman alttaki katmanı yalnızca onun yayımladığı yazmaç haritası üzerinden kullanır; hiçbir katman alttakinin iç sinyallerine erişmez. Bloklar arasındaki bağlantı, sektörde yaygın kullanılan standart bir yonga içi veri yolu mimarisiyle kurulur; böylece bloklar arasında özel yapıştırıcı mantık gerekmez, bloklar farklı FPGA üreticilerinin araçlarında ve üçüncü taraf IP'lerle birlikte kullanılabilir.

#figure(
  kind: image,
  block(width: 100%, inset: (x: 4pt, y: 6pt))[
    #set par(justify: false)
    #grid(
      columns: (1fr, 4.3cm),
      column-gutter: 10pt, row-gutter: 3pt,
      bx(fill: c-l3)[*Senaryo katmanı* — komut sıralayıcı \ konfigürasyon · test adımları · veri toplama], side[*proje / senaryo başına değişir* \ program olarak, sentezsiz],
      darr, [],
      bx(fill: c-l2)[*Sürücü IP'leri* — her entegre için bir tane \ entegrenin özelliklerini yazmaç yapısıyla kapsar], side[entegre başına bir kez yazılır, \ dondurulur],
      darr, [],
      bx(fill: c-l1)[*Arayüz IP'leri* — I²C, SPI, UART, ARINC-429, video, ayrık G/Ç … \ standardın tamamı · yapılandırma yazmaçları · hata bayrakları], side[standart başına bir kez yazılır, \ dondurulur],
      darr, [],
      bx(fill: c-l0)[*Karttaki entegreler ve arayüzler*], side[test edilen donanım],
    )
  ],
  caption: [Değişim sıklığına göre katmanlanmış mimari. Yalnızca en üstteki senaryo katmanı projeye göre değişir.],
) <fig:katman>

@tab:katman katmanların taşıdığı bilgiyi özetlemektedir. Aşağıdan yukarı çıkıldıkça değişim sıklığı artar, doğrulama maliyeti azalır: en pahalı doğrulama en az değişen katmanda bir kez yapılır; en sık değişen katman ise doğrulanmış blokların yalnızca komutlanmasından ibaret olduğundan ucuz biçimde doğrulanır.

#figure(
  table(
    columns: (auto, 1.4fr, 1fr),
    align: (left, left, left),
    toprule,
    table.header([*Katman*], [*Taşıdığı bilgi*], [*Örnek (I²C EEPROM)*]),
    midrule,
    [Senaryo], [Hangi entegrenin hangi sırayla, hangi parametreyle, ne kadar test edileceği; geçti/kaldı ölçütleri; sonuçların toplanması], [“64 sayfaya rastgele veri yaz, geri oku, iki hızda tekrarla, hatalı baytları say”],
    [Sürücü IP'si], [Entegrenin yazmaç modeli, açılış sırası, işlem dizileri, bekleme ve yoklama, verinin çözülmesi, entegreye özgü hata denetimi], [“Sayfa sınırını aşma; yazmadan sonra entegre yanıt verene kadar yokla; yazma süresini ölç”],
    [Arayüz IP'si], [Standardın kuralları: dalga biçimi, zamanlama, el sıkışma, standardın tanımladığı hata durumları], [START/STOP, ACK/NACK, saat uzatma, veri yolu kurtarma],
    botrule,
  ),
  caption: [Katmanların taşıdığı bilgi.],
) <tab:katman>

== Hiyerarşik yapı: komut sıralayıcı ve ara bağlantılar <sec:hiyerarsi>

Katmanlar FPGA içinde, komut sıralayıcıların ve ara bağlantıların oluşturduğu hiyerarşik bir ağaç olarak yerleşir (@fig:hiyerarsi). *Ara bağlantı* (interconnect), bir veya birden çok ana birimden gelen istekleri adrese göre bağımlı birimlere yönlendiren standart bir veri yolu bloğudur. Tüm bloklar aynı veri yolu arayüzünü taşıdığından, ağacın istenen noktasına özel bir uyarlama yapılmadan bağlanabilir.

#figure(
  kind: image,
  placement: auto,
  block(width: 100%, inset: (x: 4pt, y: 6pt))[
    #set par(justify: false)
    #grid(
      columns: (1fr, 1fr, 1fr),
      column-gutter: 10pt, row-gutter: 3pt,
      grid.cell(colspan: 3, bx(fill: c-l0)[*Bilgisayar / test istasyonu* — seri köprü üzerinden veri yoluna erişim (isteğe bağlı)]),
      grid.cell(colspan: 3, darr),
      grid.cell(colspan: 3, bx(fill: c-l3)[*Ana komut sıralayıcı* — alt sistemleri başlatır, testi zamanlar, sonuçları toplar]),
      grid.cell(colspan: 3, darr),
      grid.cell(colspan: 3, bar[ÜST ARA BAĞLANTI]),
      darr, darr, darr,
      bx(fill: c-l3)[*Komut sıralayıcı* \ I²C alt sistemi], bx(fill: c-l3)[*Komut sıralayıcı* \ video alt sistemi], bx(fill: c-l3)[*Komut sıralayıcı* \ seri hat alt sistemi],
      darr, darr, darr,
      bar[ALT ARA BAĞLANTI], bar[ALT ARA BAĞLANTI], bar[ALT ARA BAĞLANTI],
      darr, darr, darr,
      bx(fill: c-l2)[Algılayıcı, EEPROM \ sürücü IP'leri], bx(fill: c-l2)[Video kodlayıcı \ sürücü IP'si], bx(fill: c-l2)[RS-485 alıcı-verici \ sürücü IP'si],
      darr, darr, darr,
      bx(fill: c-l1)[I²C arayüz IP'si], bx(fill: c-l1)[Video çıkış ve I²C \ arayüz IP'leri], bx(fill: c-l1)[UART + hat \ arayüz IP'leri],
      darr, darr, darr,
      bx(fill: c-l0)[I²C entegreleri], bx(fill: c-l0)[Video kodlayıcı, \ video çıkışı], bx(fill: c-l0)[RS-485 hattı],
    )
  ],
  caption: [Hiyerarşik yapı. Her alt sistem bir komut sıralayıcı, bir alt ara bağlantı, sürücü IP'leri ve arayüz IP'lerinden oluşur; ana sıralayıcı alt sistemleri yönetir. Renkler @fig:katman'deki katmanlara karşılık gelir.],
) <fig:hiyerarsi>

Komut sıralayıcı bu ağacın düğüm noktasıdır. Bir üst ve bir alt ara bağlantı arasına yerleşir ve üç işi birlikte yapar:

- *Komut yürütme:* Belleğine yüklenen senaryo programını yürütür ve alt ara bağlantıdaki bloklara (sürücü IP'leri, arayüz IP'leri, alt sıralayıcılar) kendi başına okuma ve yazma yapar.
- *Yerel veri belleği:* Senaryo parametreleri, sonuçlar, sayaçlar ve ilk hata kaydı burada tutulur. Üst taraf bu belleği alt veri yolunda trafik oluşturmadan okur ve yazar; tamamlanmış bir sonuç kümesi tek adımda yayımlanır.
- *Geçiş köprüsü:* Kendi adresine ait olmayan istekleri alt ara bağlantıya değiştirmeden iletir. Böylece bilgisayar ağacın her bloğuna aradaki sıralayıcıların içinden doğrudan erişebilir. Program çalışırken bu yoldan yapılan yazmalar, çalışan senaryoyu bozmamak için varsayılan olarak engellenir.

Adresleme hiyerarşiyi izler: adresin üst bölümü alt sistemi, orta bölümü alt sistemdeki bloğu, alt bölümü bloğun yazmacını seçer. Her ara bağlantı yalnızca kendi bölümünü çözer ve adres hiçbir noktada dönüştürülmez; bir yazmacın adresi bilgisayardan, bir sıralayıcı programından veya benzetimden bakıldığında aynıdır. Bu yapının sağladıkları şunlardır:

- *Yalıtım:* Her sıralayıcı yalnızca kendi alt ağacını görür; bir alt sistemin senaryosu diğerinin bloklarına erişemez. Alt sistemler arasındaki eşgüdümü ana sıralayıcı, alt sıralayıcıların veri belleklerini posta kutusu olarak kullanarak ve olay sinyalleriyle kurar.
- *Taşınabilirlik:* Bir alt sistem (sıralayıcı, alt ara bağlantı, sürücüler ve arayüz IP'leri) başka bir projeye bütün olarak taşınır; yalnızca alt sistemin adresi değişir.
- *Paralellik:* Alt sistemler kendi sıralayıcılarıyla eşzamanlı çalışır; bir alt sistemdeki uzun bir işlem diğerlerini bekletmez.
- *Ölçeklenebilirlik:* Yeni bir arayüz grubu ağaca yeni bir dal olarak eklenir; mevcut dallar değişmez. Küçük bir kartta tek bir sıralayıcı yeterlidir; hiyerarşinin derinliği projeye göre seçilir.
- *Otonomi:* Ana sıralayıcı senaryoyu bilgisayar olmadan yürütür; bilgisayar yalnızca yükleme, parametre yazma ve sonuç okuma için bağlanır.

== Çalışma mantığı

Bir test koşusu şu adımlarla yürür:

+ *Sıfırlama:* Arayüz IP'leri güvenli varsayılanlarla açılır, sürücüler “başlatılmadı” durumundadır; hiçbir blok kendiliğinden hattı sürmez.
+ *Senaryo yükleme:* Sıralayıcıya senaryo programı ve parametreleri yüklenir; yüklemenin bütünlüğü ve sürümü bir parmak iziyle denetlenir.
+ *Yapılandırma ve başlatma:* Senaryo, arayüz IP'lerinin hat ayarlarını (hız, zamanlama, çözünürlük) ve sürücülerin bağlantı ayarlarını (entegre adresi, seçme hattı) yazar, sürücüleri başlatır. Her sürücü entegresinin açılış sırasını uygular, kimliğini doğrular ve sağlık durumunu yayımlar.
+ *Yürütme:* Senaryo test adımlarını sürücülere komut olarak yazar. Sürücü komutu arayüz işlemlerine çevirir ve arayüz IP'sine iletir; arayüz IP'si standart dalga biçimini üretir ve sonucu hata bayraklarıyla döndürür.
+ *Toplama:* Sürücü sonucu denetler, çözümler, sayaçlarını günceller. Senaryo sonucu okur, limitlerle değerlendirir, kaydeder ve ilk hatayı yakalar.
+ *Gözlem:* Bilgisayar sonuçları okur, gerekirse test çalışırken parametre değiştirir veya yeni bir senaryo yükler. Hiçbiri sentez gerektirmez; senaryo bilgisayar olmadan da otonom çalışır.

== Çözülen sorunlar

#figure(
  table(
    columns: (1fr, 1.6fr),
    align: (left, left),
    toprule,
    table.header([*Sorun*], [*Mimarideki karşılığı*]),
    midrule,
    [Test kodu her senaryo için yeniden yazılıyor], [Senaryo yalnızca sıralayıcı programındadır; alt katmanlar senaryodan bağımsızdır.],
    [Sistem FPGA kodu teste uymuyor], [Test ve sistem FPGA'sı aynı arayüz ve sürücü IP'lerini kullanır; testte sıralayıcının yaptığını sistemde sistemin kendi kontrolcüsü yapar.],
    [Entegre eklemek bloğu yeniden yazdırıyor], [Yeni entegrenin sürücü IP'si ilgili alt sisteme eklenir; diğer bloklar değişmez.],
    [Her uyarlama yeniden doğrulama istiyor], [Dondurulmuş bloklara dokunulmaz; yalnızca yeni senaryo doğrulanır.],
    [Arıza kartta mı test kodunda mı belli değil], [Alt katmanlar bağımsız doğrulanmıştır; hata test edilen donanıma işaret eder ve işlem düzeyinde kaydedilir.],
    [Entegre bilgisi projelere dağılıyor], [Bir entegrenin tüm inceliği tek bir sürücü IP'sinde toplanır ve dondurulur.],
    botrule,
  ),
  caption: [Mevcut yöntemin sorunları ve mimarideki karşılıkları.],
) <tab:cozum>

// ==================================================================
= Arayüz IP'leri <sec:l1>

Arayüz IP'si, bir kart arayüzünün standardını *senaryodan ve entegreden bağımsız, eksiksiz* gerçekleyen bloktur. “Eksiksiz”, standardın izin verdiği tüm çalışma biçimlerinin IP'de bulunması ve aralarındaki seçimin yazmaçla yapılması demektir; bir senaryo yalnızca bir alt kümeyi kullansa bile IP standardın tamamını taşır. Kütüphanedeki her arayüz IP'si şu kurallara uyar:

- *Yapılandırma yazmaçları:* Standardın tüm seçenekleri yazmaçla seçilir; sıfırlama değerleri güvenlidir ve geri yazılabilir.
- *Hata bayrakları:* Standardın tanımladığı her hata durumu ayrı ve kalıcı bir bayrakla bildirilir; hiçbir hata okuma aralığına düştüğü için kaybolmaz.
- *Gözlenebilirlik:* Hat seviyeleri, iç durum, ölçülen zamanlamalar ve yetenekler okunabilir; arıza “olmadı” olarak değil, “nerede takıldı” olarak teşhis edilir.
- *Entegre bilgisi içermeme:* IP hiçbir entegreyi, adresi veya periyodu bilmez; kendisine verilen işlemi standarda uygun yürütür.

@tab:arayuz farklı arayüz türleri için bu kuralların karşılığını göstermektedir.

#figure(
  table(
    columns: (auto, 1.25fr, 1fr),
    align: (left, left, left),
    toprule,
    table.header([*Arayüz IP'si*], [*Yazmaçla seçilen kapsam*], [*Hata bayrakları (örnek)*]),
    midrule,
    [I²C master], [100 kHz / 400 kHz / 1 MHz ve kullanıcı tanımlı hız; SCL zamanlamaları; 7/10 bit adres; saat uzatma; veri yolu kurtarma], [Adres/veri NACK, tahkim kaybı, SDA/SCL takılı, saat uzatma zaman aşımı],
    [SPI master], [Dört saat kipi, kelime uzunluğu, bit sırası, seçme hatları ve CS zamanlaması, MISO örnekleme gecikmesi], [FIFO taşması/boşalması, yapılandırma hatası],
    [UART + hat sürücüsü], [Baud, veri biçimi, parite; RS-232 / RS-422 / RS-485 2-4 telli; sürücü etkinleştirme zamanlaması, yön], [Parite, çerçeve, taşma, kesme algısı],
    [ARINC-429], [Yüksek/düşük hız, kabul sınırları, çok kanal, verici zamanlaması], [Bit zamanlaması ihlalleri, parite, geri okuma uyuşmazlığı],
    [Video girişi], [Çözünürlük ve zamanlamanın ölçülmesi; senkron polaritesi; piksel biçimi; çerçeve yakalama], [Senkron kaybı, zamanlama toleransı dışı, piksel saati yok, tampon taşması],
    [Video çıkışı], [Programlanabilir zamanlama üreteci; piksel biçimi; test deseni üreteci], [Tampon boşalması, saat kilidi kaybı],
    [Ayrık G/Ç, ADC/DAC arayüzü], [Yön, polarite, filtre, kenar algısı; örnekleme hızı ve veri biçimi], [Beklenmeyen kenar, veri geçersiz, taşma],
    botrule,
  ),
  caption: [Arayüz IP'si örnekleri. Her biri standardın tamamını taşır ve hiçbir entegre bilgisi içermez.],
) <tab:arayuz>

*Doğrulama ve dondurma.* Bir arayüz IP'si, “bir senaryoda çalıştığı” değil *standardın tüm çalışma biçimlerinde* doğru çalıştığı gösterildikten sonra kütüphaneye girer: standarda göre yazılmış bağımsız bir protokol denetleyicisi ve karşı taraf modelleriyle tüm kiplerin taranması, her hata bayrağının yalnızca karşılık geldiği durumda kurulduğunun hata enjeksiyonuyla gösterilmesi ve kart üzerinde referans ölçüm cihazlarıyla doğrulama. Doğrulanan IP sürüm numarasıyla dondurulur ve içine dokunulmaz. Bir projenin ihtiyacı IP'de yoksa bu ya standarttan kaynaklanır (IP eksiktir, yeni sürüm çıkarılır) ya da entegreden veya senaryodan kaynaklanır (yeri üst katmanlardır).

// ==================================================================
= Sürücü IP'leri <sec:l2>

== Sürücü IP'si

Sürücü IP'si, *tek bir entegre türünü* tanıyan ve o entegreyi, bağlı olduğu arayüz IP'si üzerinden sürmenin tüm bilgisini donanımda taşıyan bloktur. Dışarıya bakan yüzü, entegrenin özelliklerini *yüksek düzeyli işlemler* olarak sunan bir yazmaç haritasıdır: senaryo “sıcaklık oku” veya “şu sayfayı yaz” komutunu verir; bunun hangi arayüz işlemlerine, hangi sırayla ve hangi beklemelerle dönüştüğü sürücünün içindedir. İçeriye bakan yüzü ise arayüz IP'sine verdiği işlemlerdir.

Sürücü IP'si proje ve senaryodan bağımsızdır: entegrenin adresi veya seçme hattı ve entegrenin tüm kullanım kipleri yazmaçla verilir. Aynı sürücünün iki örneği, aynı entegrenin bir karttaki iki kopyasını yalnızca farklı yazmaç değerleriyle sürer.

Senaryonun her sürücüyü aynı kalıpla kullanabilmesi için tüm sürücülerin yazmaç haritası ortak bir şablonla başlar: *kimlik* (entegre ailesi, sürüm), *bağlantı* (adres, seçme hattı, kip), *komut* (komut kodu ve argümanlar), *durum* (meşgul, tamamlandı, sağlık durumu ve neden kodu), *hata* (arayüzden gelen bayraklar, kimlik uyuşmazlığı, zaman aşımı, doğrulama hatası), *sayaçlar*, *ilk hata kaydı* (işlem, adres, beklenen ve gelen değer, zaman damgası) ve entegrenin herhangi bir yazmacına *doğrudan erişim*. Entegreye özgü komutlar ve sonuç yazmaçları şablonun ardından gelir. Böylece senaryodaki “komut ver, tamamlanmayı bekle, durum ve hata oku” kalıbı tüm entegreler için aynıdır.

#figure(
  table(
    columns: (auto, auto, 1fr),
    align: (left, left, left),
    toprule,
    table.header([*Sürücü IP'si*], [*Arayüz*], [*Komutlar ve içinde taşıdığı entegre bilgisi*]),
    midrule,
    [Sıcaklık / akım algılayıcı], [I²C], [Tek/periyodik ölçüm; kimlik denetimi, dönüşüm kipi ve süresi, ölçekleme, işaret uzantısı],
    [EEPROM], [I²C], [Oku, sayfa yaz, desenle doldur, doğrula; sayfa sınırı, yazma döngüsünde yoklama, yazma süresi ölçümü],
    [SPI flash], [SPI], [Kimlik, oku, programla, sil, doğrula; yazma etkinleştirme, meşgul yoklaması, silme/programlama süreleri],
    [ADC / DAC], [SPI], [Kanal seç ve dönüştür, gerilim yaz; komut biçimi, boru hattı gecikmesi, kod ↔ gerilim ölçeklemesi],
    [Video kodlayıcı / çözücü entegresi], [I²C (kontrol) + video (veri)], [Çözünürlük ve biçim ayarı, kilit durumu; açılış sırası ve yazmaç tablosu entegreye özgüdür. Kontrol I²C arayüz IP'si üzerinden, görüntü verisi video arayüz IP'sinden akar],
    [RS-485 alıcı-verici], [UART], [Yön değişimi ve sürücü etkinleştirme kuralları, sonlandırma/hat tanılama pinleri],
    botrule,
  ),
  caption: [Sürücü IP'si örnekleri. Her satır bir kez yazılır, entegre modeliyle doğrulanır ve dondurulur.],
) <tab:surucu>

Tablodaki video kodlayıcı örneği, mimarinin yalnızca haberleşme arayüzleriyle sınırlı olmadığını gösterir: bir sürücü IP'si entegrenin kontrol yolunu bir arayüz IP'si (I²C) üzerinden sürerken, entegrenin veri yolu başka bir arayüz IP'sinden (video çıkışı) geçebilir. Senaryo, video çıkış IP'sinin test deseni üreteciyle bilinen bir görüntü gönderir, kodlayıcı sürücüsüyle entegreyi yapılandırır ve görüntünün başka bir karttan veya geri döngüyle video giriş IP'sine aynı ulaşıp ulaşmadığını çerçeve imzasıyla denetler; bu testte de hiçbir blok senaryoya özgü değildir.

== Paylaşılan hatlar

Bazı arayüzlerde, örneğin bir I²C hattında, birden çok entegre aynı arayüz IP'sini paylaşır. Bu durumda her entegrenin sürücüsü arayüz IP'sine küçük bir *hakem* üzerinden bağlanır. Hakem işlemleri bölmeden sıraya koyar: bir sürücünün “yazmaç işaretçisini yaz, ardından oku” işleminin ortasına başka bir sürücünün işlemi giremez. Böylece aynı hatta yeni bir entegre eklendiğinde ne arayüz IP'si ne de diğer sürücüler değişir. Hakem yalnızca paylaşılan hatlarda kullanılır; noktadan noktaya arayüzlerde sürücü doğrudan arayüz IP'sine bağlanır.

// ==================================================================
= Senaryo katmanı: komut sıralayıcı <sec:l3>

== Görevi

Senaryo katmanı bir test projesinde değişen tek katmandır. Görevi; arayüz IP'lerinin hat ayarlarını ve sürücülerin bağlantı ayarlarını yapmak, test adımlarını sürücülere komut olarak göndermek, sonuçları geçti/kaldı ölçütleriyle değerlendirmek, hataları kaybetmeden biriktirmek ve sonucu göstergelere veya bilgisayara aktarmaktır. Bu iş @sec:hiyerarsi'de anlatılan komut sıralayıcılarda, program olarak yürütülür; senaryoyu değiştirmek sentez gerektirmez.

Komut sıralayıcı, yalnızca yazmaç tabanlı blokları komutlamak için gerekenleri içeren küçük, özel amaçlı bir işlemcidir: yazmaç okuma/yazma, karşılaştırma ve aritmetik (limit, fark, değişim hızı), dallanma ve döngü, mutlak zamana göre bekleme ve zaman aşımı. Sürücülerin ortak yazmaç şablonu sayesinde “komut ver, tamamlanmayı bekle, durum ve hata oku” kalıbı tek bir alt programla tüm sürücüler için kullanılır. Sıralayıcı biçimsel olarak doğrulanacak kadar küçüktür ve bu doğrulama yüklenebilecek her program için geçerlidir: senaryo programındaki bir hata yalnızca o programın bir hata koduyla durmasına yol açar; alt blokları veya veri yolunu kilitleyemez.

== Bir işlemin akışı

Senaryonun bir sıcaklık okuması istemesi şöyle ilerler. Sıralayıcı algılayıcı sürücüsünün komut yazmacına “tek ölçüm” yazar ve tamamlanmayı bekler. Sürücü işlemi kurar (adres, yazmaç işaretçisi, iki bayt oku) ve I²C arayüz IP'sine verir; arayüz IP'si standart dalga biçimini üretir ve iki baytı hata bayraklarıyla döndürür. Sürücü bayrakları denetler, baytları birleştirip ölçekler ve sonucu örnek sayacı ve zaman damgasıyla yazmacına yazar. Sıralayıcı sonucu okur, limitlerle ve diğer algılayıcıyla karşılaştırır ve kaydeder. Her blok yalnızca kendi bilgisini kullanır: sıralayıcı sıcaklığın I²C ile okunduğunu, sürücü sonucun hangi limitlerle değerlendirileceğini, arayüz IP'si hangi entegreyle konuştuğunu bilmez.

== Senaryo örnekleri

Aşağıdaki senaryoların hiçbiri yeni bir donanım bloğu gerektirmez; her biri mevcut sürücülerin farklı sırayla ve parametrelerle komutlanmasıdır:

- *Varlık ve montaj testi:* Tüm sürücüler başlatılıp sağlık durumları okunur; I²C hatları taranarak beklenmeyen adresler listelenir.
- *Bellek bütünlük testi:* EEPROM veya flash sürücüsüne “desenle doldur” ve “doğrula” komutları verilir; hatalı bayt sayısı, ilk hatalı adres ve ölçülen en büyük yazma süresi kaydedilir.
- *Tutarlılık testi:* İki algılayıcı periyodik okunur; değerlerin aralıkta olması, aralarındaki farkın ve değişim hızının limit içinde kalması denetlenir.
- *Geri döngü testleri:* DAC'a yazılan gerilim ADC'den, video çıkışından gönderilen desen video girişinden, bir UART'tan gönderilen veri diğerinden okunur ve karşılaştırılır. İki sürücü birbirini bilmez; ilişkiyi senaryo kurar.
- *Arıza yalıtım testi:* Bir entegrenin sürücüsü devre dışı bırakılarak veya entegre sürekli hatalı işleme zorlanarak diğer entegrelerin etkilenmediği doğrulanır.

== Marjin taramaları

Arayüz IP'lerinin standardın tamamını yazmaçla seçilebilir biçimde taşıması, senaryoya sıradan bir test düzeneğinde bulunmayan bir yetenek kazandırır: *arayüzün marjinini ölçmek*. Senaryo aynı testi arayüz ayarlarını adım adım değiştirerek tekrarlar ve başarısızlığın başladığı noktayı kaydeder. I²C'de hız taraması, çekme direnci veya hat kapasitesi sorunu olan bir kartta yüksek hızlarda başarısızlık olarak görünür ve kartın marjinini sayısal olarak verir; SPI'de örnekleme noktası taraması, yalıtıcı veya uzun kablo içeren hatlarda zamanlama penceresini ölçer; video ve seri hatlarda benzer taramalar saat ve zamanlama toleranslarına uygulanır. Taramalar sırasında sürücüler değişmez, yalnızca arayüz ayarı değişir.

== Veri toplama ve hata yeri tespiti

Sonuçlar üç düzeyde sunulur: geçti/kaldı göstergeleri (uzun testlerde tek hata bile tutulur), sıralayıcının veri belleğindeki özet sayaçlar ve sonuç kodları, ve ayrıntı düzeyinde sürücülerin ilk hata kayıtları ve arayüz IP'lerinin hata bayrakları. Bu bilgilerin birleşimi arızanın yerini kart düzeyinde daraltır: yalnızca bir entegrede hata görülmesi arızayı o entegreye, tüm entegrelerde aynı anda hata görülmesi ortak hatta işaret eder; “entegre yanıt vermiyor” ile “hat kısa devre” ayrı bayraklarla ayrışır; düşük hızda geçip yüksek hızda kalan bir test hat kalitesi sorununu gösterir. Senaryo bu ayrımlar için protokol bilgisi taşımaz; bilgi zaten alt katmanlardadır.

// ==================================================================
= Doğrulama yaklaşımı <sec:dogrulama>

Mimarinin vaadi, alt katmanların bir kez doğrulanıp değiştirilmeden kullanılmasıdır; bu yüzden her bloğa olası her kullanımı kapsayan bir doğrulama uygulanır:

- *Arayüz IP'leri:* Bağımsız protokol denetleyicisi ve karşı taraf modelleriyle tüm kiplerin taranması, hata enjeksiyonu, veri yolu arayüzünün biçimsel ispatı ve kart üzerinde ölçüm.
- *Ara bağlantı ve hakem:* Veri yolu kurallarına uyduklarının, her yanıtın isteği yapan birime gittiğinin ve hiçbir isteğin bölünmediğinin biçimsel ispatı.
- *Sürücü IP'leri:* Entegrenin veri sayfasından yazılmış davranışsal modeliyle her komutun ve her hata yolunun benzetimi; gerçek entegreyle kart üzerinde doğrulama. Entegre modelleri de kütüphanede saklanır.
- *Komut sıralayıcı:* Her program için geçerli biçimsel ispat ve komut anlambiliminin bağımsız bir referans modelle rastgele eşbenzetimi.
- *Senaryolar:* Alt bloklar doğrulanmış olduğundan yalnızca senaryonun mantığı, benzetimde ve kartta sınanır.

Proje başına doğrulanan tek şey senaryo programıdır; doğrulama maliyeti katmanlamanın kazancının en açık görüldüğü yerdir.

// ==================================================================
= Avantajlar ve kısıtlar <sec:avantaj>

== Değişikliklerin etkisi

#figure(
  table(
    columns: (1.7fr, auto, auto, auto, auto),
    align: (left, center, center, center, center),
    toprule,
    table.header([*Değişiklik*], [*Arayüz IP*], [*Sürücü IP*], [*Senaryo*], [*Sentez*]),
    midrule,
    [Test parametresi, hız, çözünürlük, limit], [—], [—], [parametre], [—],
    [Yeni test senaryosu, aynı kart], [—], [—], [program], [—],
    [Aynı entegrenin farklı adreste kullanımı], [—], [—], [parametre], [—],
    [Hatta aynı entegreden bir tane daha], [—], [yeni örnek], [program], [evet],
    [Kütüphanede olmayan yeni bir entegre], [—], [yeni sürücü], [program], [evet],
    [Yeni bir arayüz standardı], [yeni IP], [yeni sürücüler], [program], [evet],
    botrule,
  ),
  caption: [Değişiklik türlerinin bloklara etkisi. “Yeni örnek”, dondurulmuş bir IP'nin bir kez daha örneklenmesidir; kaynak koda dokunulmaz.],
) <tab:degisim>

Değişikliklerin çoğunda yalnızca senaryo etkilenir ve sentez gerekmez. Arayüz veya sürücü IP'si gerektiren değişiklikler ise kütüphaneye kalıcı olarak eklenen bilgilerdir ve sonraki projelerde tekrarlanmaz.

== Avantajlar

- *Takvim:* Proje başına iş senaryo programıyla sınırlıdır; alt katmanlar yeniden düzenlenmediği için yeniden doğrulanmaz, çıkış tarihini öteleyen uyarlama döngüsü ortadan kalkar.
- *Test ile sistem arasında ortak kütüphane:* Aynı arayüz ve sürücü IP'leri hem test hem sistem FPGA'sında kullanılır; testte doğrulanan şey sistemde çalışacak bloğun kendisidir.
- *Birikimli bilgi:* Her yeni sürücü kütüphaneye kalıcı olarak eklenir; yazmaç haritası aynı zamanda o entegrenin kullanım belgesidir.
- *Sade senaryolar:* Senaryo protokol ayrıntısı içermez, “sayfa yaz, doğrula, süreyi oku” biçiminde yazılır; yazan kişinin arayüz zamanlamasını bilmesi gerekmez.
- *Hiyerarşik ölçeklenebilirlik:* Yeni bir arayüz grubu ağaca yeni bir alt sistem olarak eklenir; mevcut alt sistemler değişmez ve projeler arasında bütün olarak taşınır.
- *Güvenilir hata ayrıştırması ve ölçüm:* Hata test edilen karta işaret eder ve işlem düzeyinde konumlanır; arayüz ayarlarının senaryodan taranabilmesi marjin ölçümüne olanak verir.
- *Sentezsiz senaryo değişikliği ve izlenebilirlik:* Senaryo dakikalar içinde değiştirilir; her blok ve senaryo sürümünü taşır, bir sonucun hangi sürümlerle alındığı karttan okunur.
- *Paralel geliştirme ve üreticiden bağımsızlık:* Yazmaç sözleşmeleri sayesinde arayüz, sürücü ve senaryo geliştirme eşzamanlı yürür; yaygın bir veri yolu mimarisi kullanıldığından bloklar farklı FPGA ailelerinde ve üçüncü taraf IP'lerle birlikte kullanılabilir.

== Kısıtlar

- *Yeni entegre sentez gerektirir:* Kütüphanede olmayan bir entegre için yeni bir sürücü IP'si tasarlanır, doğrulanır ve sentezlenir. Bu maliyet entegre başına bir kezdir; sürücüsü olmayan bir entegrenin ilk incelemesi, sıralayıcının arayüz IP'sine doğrudan erişimiyle sentezsiz yapılabilir.
- *Kaynak tüketimi:* Her entegre için ayrı sürücü örneklenir; çok sayıda entegre içeren kartlarda toplam kaynak hesaba katılmalıdır.
- *Paylaşılan hatlarda gecikme:* Aynı hattı paylaşan entegrelerde uzun bir işlem diğerlerinin bekleme süresini artırır; gecikmeye duyarlı entegreler için senaryo zamanlaması planlanmalıdır.
- *Yüksek bant genişlikli veri yolları:* Video gibi sürekli veri akışları sıralayıcıdan değil, doğrudan arayüz IP'leri arasından akar; sıralayıcı yalnızca yapılandırma, denetim ve sonuç toplama yapar.
- *İlk maliyet ve disiplin:* Standardın veya entegrenin tamamını kapsayan bir blok, tek senaryoya yeten bir bloktan daha fazla emek ister; bu maliyet ilk birkaç projede geri kazanılır. Mimarinin faydası dondurulmuş bloklara gerçekten dokunulmamasına bağlıdır; değişiklikler yalnızca yeni sürüm olarak yapılmalıdır.

// ==================================================================
= Sonuç <sec:sonuc>

Bu raporda, kart arayüzlerinin ve bunlara bağlı entegrelerin testinde her projede tekrarlanan FPGA kod uyarlamasını ortadan kaldırmak üzere tasarlanan katmanlı ve jenerik bir IP mimarisi ele alınmıştır. Mimarinin temel fikri, değişim sıklığı farklı olan bilgilerin ayrılmasıdır: arayüz standardının kuralları dondurulmuş arayüz IP'lerinde, bir entegrenin nasıl sürüleceği o entegrenin özelliklerini yazmaç yapısıyla kapsayan sürücü IP'lerinde, test senaryosu ise sürücülere komut süren programlanabilir komut sıralayıcıda yaşar. Bloklar yaygın bir standart veri yolu mimarisi üzerinde, komut sıralayıcıların ve ara bağlantıların oluşturduğu hiyerarşik bir yapıda birleşir; her alt sistem yalıtılmış, taşınabilir ve bağımsız çalışabilir bir dal oluşturur.

Bu yapı haberleşme, video ve ayrık/analog arayüzlerin tamamına aynı biçimde uygulanabilir. Yeni bir projede yalnızca senaryo programı yazılır; arayüz IP'leri ve sürücüler değiştirilmeden ve yeniden doğrulanmadan hem test hem sistem FPGA'sında kullanılır. Arızaların test altyapısından değil test edilen karttan kaynaklandığı güvence altına alınır ve her yeni sürücü, sonraki tüm projelerin ortak kazanımı olur.
