# AXIL Studio

AXI4-Lite slave IP'leri için register haritası tasarımı, HDL üretimi, adres haritası, interconnect ve
donanım üzerinde test araçlarını tek çatı altında toplayan hub (PySide6/Qt, Windows ve macOS'ta aynı
görünüm, açık/koyu tema):

| Araç | Ne yapar |
|---|---|
| **Register Map Editor** | AXI4-Lite IP'ler için register haritası tasarımı: registerlar, bit alanları, erişim türleri, reset değerleri ve değer kodlamaları; Verilog / VHDL'den port aktarma ve Excel'e aktarma |
| **System Builder** | Tüm sistem tek araçta: IP örnekleri, harici slave'ler ve bridge'ler (adres haritasında alt sistem); otomatik / sabit taban adres, pencere, hizalama ve çakışma denetimi; master'lardan slave'lere her bağlantı (Auto / Interconnect / Direct link), sistem ve pin blok diyagramları, Excel / C header / assembler include |
| **HDL Generator** | Projenin tüm HDL'i tek export klasöründe: IP'lerin kendi kaynakları, register haritalarından AXI4-Lite slave'ler, üreticiyle ayarlanan parametresiz HDL Designer blokları, axilxbar crossbar'ları ve komut sıralayıcı blokları; her dosyadan tek kopya, `files.f` derleme listesi |
| **UART-to-AXI Debug Bridge** | UART hexbus köprüsü üzerinden donanımda register erişimi: çözümlenmiş register görünümleri, periyodik okuma, yerleşik simülatör; kendi arayüzü olan IP'ler için **IP arayüzü** (ör. axiluart_phy'nin UART arayüzü) |
| **IP Library** | Proje ve paylaşılan IP kütüphaneleri için IP yönetimi: sürümlü IP'ler, adres haritasındaki örnekleri, projeler ile kütüphaneler arasında aktarım |

Ana pencere bir başlatıcıdır; her araç kendi penceresinde açılır (Ctrl+1 … Ctrl+5; araç pencerelerinde de **Araçlar** menüsüyle bir araçtan ötekine geçilir, **Yardım** menüsü her pencerede vardır). Başlatıcının en üstündeki **proje kartı** neyin
açık olduğunu söyler: proje yokken *Açık proje yok* yazar, Yeni / Aç düğmeleri kartın üzerindedir; araçlar ve
**IP'leri yönet** proje açmadan da kullanılır. Proje açıkken kartın üst kenarı mavidir; *AÇIK PROJE*
etiketi, büyük harfle adı (kalem düğmesi ya da çift tıkla **yeniden adlandırılır**, geri alınabilir), kayıt yolu,
kaydedilmemiş değişiklik rozeti ve **Kaydet** / **Projeyi kapat** düğmeleri vardır. Proje açıkken araç listesinin
başlığı *Araçlar · bu projede* olur ve her aracın altında projedeki durumu yazar: IP ve register sayısı, blok ve
bağlantı sayısı, export edilecek dosya sayısı (sorun varsa turuncu), Debug Bridge'in bağlı olup olmadığı. Açık proje
Son kullanılanlar listesinde tekrar görünmez; pencere başlığı *proje — AXIL Studio* olur. Araç pencerelerinin üstünde tek
bir bar vardır: solda ikon ve ad (pencere başlığı *proje — araç — AXIL Studio*; sürüm başlatıcıda ve Hakkında'da),
hemen yanında aracın komutları (sığmayanlar » menüsüne geçer), sağda durum
ve ana düğme (**Kaydet** mavi kalır). Uzun açıklamalar panellerde paragraf olarak değil, başlıkların yanındaki **?**
düğmesinde durur (üzerine gelince ya da tıklayınca görünür). İkincil düğmelerin ince bir çerçevesi vardır, devre dışı
olanlar kesikli çerçeveyle soluk görünür. Sekme köşesindeki **Ayrı pencere** düğmesi çerçevesizdir. Kartlar ve sekme sayfaları beyazdır; tüm listelerde satırlar aynı iki renkle
dönüşümlü boyanır, listenin zemini satırların açık tonudur. Listedeki her satırın sonunda silik bir kalem (düzenle) ve çöp
kutusu (sil) ikonu vardır; üzerine gelince belirginleşir. IP Library, Proje kartındaki
**IP'leri yönet** düğmesiyle açılır. Doğrulama sonuçları her aracın penceresinin alt çubuğunda gösterilir (yeşil: hata
yok; kırmızı: hata sayısı ve ilki — üzerine gelince hepsi, tıklayınca liste). Araçlar aynı projeyi
(`.axproj.json`) paylaşır ve birbirini açar:

- Register haritası nerede düzenlenirse düzenlensin (System Builder, HDL Generator, IP Library, Debug Bridge)
  **Register Map Editor** açılır.
- Adres nerede düzenlenirse düzenlensin (HDL Generator, IP Library, Debug Bridge) **System Builder** açılır.
- IP seçilen / eklenen her yerde (System Builder *IP ekle*, Register Map Editor *IP aç*)
  **IP Library** seçici olarak açılır; kütüphanedeki bir IP seçilirse önce projeye alınır.

Arayüz varsayılan olarak **İngilizce**dir; **View → Language** menüsünden **Türkçe** seçilebilir (bkz.
[Arayüz dili ve çeviriler](#arayüz-dili-ve-çeviriler)). Bu belgede düğme ve menü adları Türkçe arayüzdeki
karşılıklarıyla yazılmıştır.

```
pip install -r requirements.txt
python studio.py                                   # hub
python studio.py --tool system                     # tek araç: regmap | system | hdlgen | debug | library
python studio.py examples/gpio_demo.axproj.json    # projeyle aç
```

## Proje modeli

Proje dosyası (`.axproj.json`, biçim sürümü 2) iki ayrı şey tutar:

- **IP'ler** (`ips`): register haritaları (IP tanımları). Adres yoktur. Register Map Editor'da kaydedilen
  IP tam register spesifikasyonunu da (`regspec`) saklar, böylece HDL Generator HDL'i yeniden üretebilir.
- **Adres haritası** (`instances`): IP örnekleri — ad, hangi IP, base adres, pencere boyutu, sabit/otomatik.
  Aynı IP birden çok kez yerleştirilebilir (ör. `UART_0`, `UART_1` ikisi de `UART` IP'si). Harici
  slave'ler (bellek, hazır IP) register haritası olmadan adres ve boyutla girilir. Liste sırası slave port
  numarasıdır. **Alt sistem** (Subsystem) kaydı (`"kind": "bridge"`, dosya biçimi değişmedi) kendi penceresini
  (`self_window`), crossbar ayarlarını (`xbar`) ve içindeki slave'leri (`children`, aynı biçimde, iç içe) tutar.

Bir IP'nin register haritası değişince tüm örnekleri onu kullanır; IP büyürse pencereleri ve otomatik
adresler kendiliğinden güncellenir. IP yeniden adlandırılırsa örnekleri onu izler. Eski (sürüm 1) proje
dosyaları açılırken IP'ler ve interconnect slave listesi otomatik olarak IP + adres haritasına çevrilir.

## Register Map Editor

- Solda **IP** paneli (ad, sürüm, açıklama — açıklama *Düzenle…* ile ayrı pencerede yazılır; **IP arayüzü**: IP'nin
  Debug Bridge'den açılan kendi Python arayüzü, ör. *UART arayüzü*) ve **Registerlar**
  paneli (arama kutusu: register ya da bit alanı adı / açıklaması; bit alanında bulunanlar register satırında
  gösterilir ve alan listesinde vurgulanır, Ctrl+K). Listelerin sonunda bırakma için boş alan vardır.
- Sağda 32 bitlik alan haritası (boş bite çift tık yeni alan
  açar), bit alanları ve değer açıklamaları (yalnızca *Değer açıklamaları* sütununa tıklayınca alt tablo olarak açılır).
- Her alanın bir **veri tipi** vardır (`axil_studio/core/numfmt.py`): hex, unsigned, signed (2's complement), binary, octal,
  bool, ASCII, unsigned/signed fixed point (Q, kesir biti seçilir) ya da enum (değer anlamı). Reset ve değerler
  bu tipte gösterilir/girilir; Debug Bridge alanı varsayılan olarak bu tipte gösterir.
- **Kaydet** (Ctrl+Shift+S) register haritasını son kaydedildiği yere yazar: projeye, bir IP kütüphanesine ya da bir
  `.regspec.json` dosyasına (üst bardaki etiket yeri gösterir, ● kaydedilmemiş değişiklik). İlk kayıtta ya da
  **Farklı kaydet…** ile yer seçilir: *Proje* sekmesi projedeki tüm IP'leri, *Kütüphane* sekmesi kütüphaneleri, içlerindeki
  IP'leri ve sürümleri, *Dosya* sekmesi dosya yolunu gösterir; ne olacağı (yeni / güncelleme / üzerine yazma) yazılır ve
  seçilen yer sonraki Kaydet'lerde kullanılır. Kütüphaneden açılan IP'de Kaydet o kütüphaneye yazar. **İçe aktar…** bir
  `.regspec.json` açar. (Eski *Projeye kaydet* / *Kütüphaneye kaydet* / *Dosyaya kaydet* düğmeleri bunlarla değişti.)
- **IP aç** IP Library'den bir IP açar.
- HDL'i hazır olan IP'de (generator'ı ya da kendi kaynak dosyaları var: UART, GPIO, ARINC 429 …) register
  yapısı kilitlidir: register / bit alanı eklenmez, silinmez, taşınmaz; ad, ofset, genişlik, tip değişmez.
  Açıklamalar, veri tipleri ve değer anlamları düzenlenir (belgeye, C header'a ve arayüzlere gider).
- **HDL'i göster**: IP'nin slave'ini HDL Generator'da açar (önizleme, testbench, export). HDL Generator adres
  haritasına yerleşmiş IP'leri üretir; IP adres haritasına System Builder'da (ya da IP Library'de) yerleştirilir.
- **Excel'e aktar…** register haritasını `.xlsx` olarak yazar (IP projede yerleşmişse ilk adresi, değilse 0 base
  olarak; Özet sayfasındaki sarı hücreden değiştirilebilir).
- Sağda üstte seçili registerın kartı (bit haritası ve bit alanları), altında ayrı **Yerleştirilmemiş bit alanları**
  kartı ve **Port içe aktar…** düğmesi (Ctrl+I). Sol panelde yalnızca registerlar listelenir. Registerlar, bit alanları,
  değer açıklamaları ve yerleştirilmemiş alanlar satırdaki kalem / çöp ikonlarıyla düzenlenir ve silinir.
- **Port içe aktar…**: register haritasının arkasındaki IP çekirdeğinin portları Verilog / SystemVerilog
  ya da VHDL olarak yapıştırılır (modülün / entity'nin tamamı, yalnızca port listesi ya da port satırları; dil
  kendiliğinden anlaşılır; modülün içindeki `function` / `task` bildirimleri port sayılmaz). Parametre / generic ifadeleri (`W-1`, `$clog2(N)`, `2**5`), `[15:8]` gibi aralıklar,
  çok boyutlu diziler, `integer range` çözülür; çözülemeyen genişlik tabloda elle yazılır. Çekirdeğin girişleri
  RW (registerdan sürülür), çıkışları RO (registerdan okunur) olarak gelir; tip satır başına değiştirilebilir. Saat
  ve reset portları baştan seçili gelmez. 32 bitten geniş sinyaller 32 bitlik parçalara bölünür
  (`TIMESTAMP_0` [31:0], `TIMESTAMP_1` [63:32]). İsteğe bağlı alan adı öneki ve `i_` / `o_` öneklerini atma vardır;
  her alanın açıklamasına kaynak yazılır (`my_core.o_timestamp[63:32]`).
- Seçilen portlar **yerleştirilmemiş bit alanları** listesine eklenir; içe aktarma istenildiği kadar, blok blok
  tekrarlanabilir. Alanlar bit haritasına sürüklenir (yeşil önizleme: yer uygun, kırmızı: dolu; birden çok alan yan
  yana yerleşir), bir registerın üstüne bırakılınca ilk boş bitlere, register listesinin boş alanına bırakılınca
  yeni registerlara girer; bit alanı listesine de bırakılabilir. Düğmeler ne yapacaklarını yazar (ör. *5 bit alanını CTRL
  registerındaki boş bitlere yerleştir*, *5 bit alanını yeni registera yerleştir*). Yeni registera yerleştirmede bir
  registera sığmayanlar için sırayla yenileri açılır; tek alanlı register alanın adını alır (32 bitlik bir alan kendi
  adlı registerına), diğerleri `REG<n>` olur. Satırdaki çöp ikonu ya da Delete istenmeyenleri siler.
- Yerleşmiş bir alan bit haritasından ya da bit alanı listesinden **sürüklenir**: bit haritasında başka bitlere
  (önizleme yeşilse yer boştur, kırmızıysa bırakılmaz), register listesinde başka bir registera (yer yoksa yerinde
  kalır) ya da listenin boş alanına (yeni register), yerleştirilmemiş kartına (registerdan çıkar). Sağ tık →
  *Yerleştirilmemişlere geri al* da aynısını yapar.
  Yerleştirilmemiş alanlar IP ile birlikte saklanır (proje, `.regspec.json`, kütüphane) ama HDL'e girmez.
- Kısayollar: Ctrl+R yeni register, Ctrl+F yeni alan, Ctrl+I port içe aktar, Enter düzenle, Delete sil.

## Register haritasından AXI4-Lite slave

HDL Generator, adres haritasına yerleşmiş ve register haritası AXIL Studio'da tasarlanmış her IP için AXI4-Lite
slave'i üretir (kendi HDL'ini getiren, yani yalnızca kaynak dosyası ya da üreticisi olan IP'ler için üretmez). Üretilen `<ip>.v`, ZipCPU wb2axip `hdl/easyaxil.v` dosyasının
kendisidir; yalnızca easyaxil'in kullanıcıya bıraktığı yerler değişir:

- modül adı, `C_AXI_ADDR_WIDTH` varsayılanı ve IP tarafı portları,
- *AXI-lite register logic* bölümü: r0..r3 yerine IP'nin registerları, easyaxil üslubuyla (register başına
  32 bitlik kelime, `apply_wstrb`, yazma ve okuma `case`'i; okuma `case`'ine tanımsız offset için `default` eklenir),
- parametre listesindeki `localparam C_AXI_DATA_WIDTH` Verilog-2005 için `parameter` yazılır (değiştirilmez),
- formal bölümünde yalnızca easyaxil'in r0..r3'e özel register kontrolleri çıkar (`faxil_slave` kontrolleri kalır).

AXI el sıkışması (skidbuffer'lı ve skidbuffer'sız iki dal, `OPT_SKIDBUFFER`, `OPT_LOWPOWER`) olduğu gibi kalır;
`OPT_SKIDBUFFER=1` için `hdl/v2005/common/skidbuffer.v` gerekir. Üretilen dosyayı `hdl/easyaxil.v` ile karşılaştırarak farklar
görülebilir. `FORMAL` bölümü yalnızca formal doğrulama araçlarında (SymbiYosys) derlenir; sentez ve simülasyon
onu görmez. Proje dışındaki bir `.regspec.json` önce Register Map Editor'da açılıp projeye IP olarak kaydedilir ve
adres haritasına yerleştirilir. HDL Generator'da dosya seçilince önizlenir; **Testbench çalıştır** seçili slave'in
kendini denetleyen testbench'ini iverilog ile geçici bir klasörde çalıştırır (C header adres haritasından üretilir:
System Builder → *C header…*).

```
python -m axil_studio.core.axilgen my_ip.regspec.json -o out --project bench.axproj.json   # komut satırı
python -m axil_studio.core.axilgen my_ip.regspec.json -o out --base 0x40002000            # adresi vererek
python -m axil_studio.core.axilgen --dump-spec my_ip.regspec.json --base 0x40002000      # girdiyi göster, yazma
```

VHDL dosyası üretilmez (ZipCPU kaynaklarının da VHDL karşılığı yok). Komut satırı `axilgen` örnekleme şablonlarını,
testbench'i ve dokümanı da yazar; export'a yalnızca tasarımın HDL'i girer.

**Alan tipleri**

| Tip | Port | Davranış |
|---|---|---|
| RW | `o_<reg>_<alan>` | Yazılır/okunur kontrol, reset değeri ayarlanır, WSTRB byte bazında |
| RO | `i_<reg>_<alan>` | Durum girişi, isteğe bağlı 2-FF senkronizör |
| PULSE | `o_<reg>_<alan>` | 1 yazınca 1 clock darbe, 0 okunur |
| W1C | `i_<reg>_<alan>` | Girişte 1 görünce set olur, 1 yazınca silinir (set öncelikli); isteğe bağlı `o_irq` |
| CONST | — | Sabit değer (ID/versiyon) |

Register seçenekleri: `o_<reg>_wr` / `o_<reg>_rd` strobe'ları (FIFO push/pop için).

**HDL Designer için paketli AXI wrapper'ı** (register spec'inde açıksa; HDL Generator'da IP seçiliyken sağ üstteki kutu ya da sağ tık menüsü): IP her zaman normal `S_AXI_*` portlu `<ip>.v` olarak üretilir; üstüne `<ip>_pk.v` HDL Designer bloğu (`SLAVE_AXI_REQ/RSP`, içinde normal IP) eklenir. Hazır modüller için aynı blok HDL Generator'da **Hazır modülü sar…** ile üretilir.

**Export'a girenler:** `ip/<IP>/<ip>.v` (normal S_AXI_* portlu IP) ve `ip/<IP>/<ip>_pk.v` (HDL Designer wrapper'ı).
Komut satırı `axilgen` ayrıca `<ip>_tb.v`, `<ip>_inst.v`, `<ip>_pk_inst.v`, `<ip>_regs.md`, `<ip>.hdlspec.json`
(Verilog dosyalarının tek girdisi) ve `<ip>.regspec.json` (register haritasının tamamı) yazar. Excel register haritası Register Map Editor'dan
(ya da tüm harita için System Builder'dan) aktarılır; komut satırı `axilgen` ayrıca `<ip>_regmap.xlsx` yazar.

**Spec** (Register Map Editor, salt okunur): IP'nin **HDL spec**'ini gösterir, yani Verilog'u üreten koda giden verinin tamamını
ve yalnızca onu: modül adı, HDL Designer wrapper'ı, registerlar (ad, offset, strobe'lar) ve bit alanları (ad, konum,
genişlik, tür, reset, irq, sync). Açıklamalar, değer anlamları, gösterim biçimleri, sürüm ve adres koda etki etmediği
için içinde yoktur (bunlar doküman, Excel ve adres haritasının C header'ına gider). **Kopyala** ve **Kaydet (.hdlspec.json)** vardır.
Register Map Editor'da üst bardaki **Spec** bu görünümü ayrı bir pencerede açar, düzenledikçe güncellenir.
Bkz. [İki parçalı yapı ve testler](#iki-parçalı-yapı-ve-testler).

**Açıklamalar ve değer anlamları:** IP, register ve alan açıklamaları çok satırlı yazılabilir.
Her alana bir değer tablosu eklenebilir: her satırda değer, *okunursa anlamı* ve *yazılırsa etkisi* var.
Hangi sütunların kullanılacağı alan tipine bağlıdır: RO/CONST için sadece okuma, PULSE için sadece yazma,
RW/W1C için ikisi de. HDL ve C yorumlarına açıklamanın yalnızca ilk satırı yazılır.

**Excel kütük haritası** (Register Map Editor'da tek IP, System Builder'da tüm adres haritası için `Excel'e aktar…`):
- *Özet*: IP açıklaması ve register listesi (haritaya bağlantılı)
- *Kütük Haritası*: register ve alan satırları, ayrılmış bitler, reset değerleri, davranış, okuma/yazma anlamları
- *Bit Görünümü*: 32 bitlik yerleşim, tipe göre renkli

**Notlar**
- Adres çözümü yalnızca alt bitlerle yapılır; interconnect'in tam adresi bağlanabilir. Register haritasında base adres yoktur; adresler yalnızca System Builder'da verilir (Excel IP'nin adres haritasındaki ilk adresini kullanır, yerleşmemişse 0; komut satırında `--base` ile verilir, varsayılan 0). Eski `.regspec.json` dosyalarındaki `base` okunurken yok sayılır. Excel'de Özet sayfasındaki sarı hücre değişince tüm adresler formülle güncellenir.
- `i_reset` ve `o_irq` port adları ayrılmıştır (easyaxil'in iç reset sinyali ve kesme çıkışı); bunları üretecek register / alan adları doğrulamada reddedilir (ör. `RESET` registerında `RESET` RO alanı).
- Libero: `C_AXI_ADDR_WIDTH` parametresini interconnect slave adres genişliğine eşitle; BIF tipi AXI4, slave slotu AXI4-Lite.
- Tüm registerlar `S_AXI_ARESETN` ile resetlenir (PolarFire `initial` bloğunu yok sayar).
- Testbench: `iverilog -g2012 -o sim <ip>_tb.v <ip>.v && vvp sim` → `... 0 errors: PASSED`.
- *Alan tipleri* register logic bölümünde easyaxil üslubuyla yazılır: RW register kelimesinde, PULSE bir clock'luk darbe kelimesinde, W1C bayrak kelimesinde (girişten set, 1 yazınca silinir, set öncelikli), `o_irq` irq işaretli W1C bayraklarının VEYA'sı.



## System Builder

Eski **Address Map Editor** ile **Interconnect Configurator** tek araçta birleşti (eski bağlantılar da bunu açar).

- **Düzen**: solda **Sistem** ağacı. En üstte **proje**, altında en üst seviye **master'lar** (örn. hexbus) durur; master sürdüğü ağacı açar;
  her blok onu süren bloğun altında durur (ana bus'ın slave'leri master'ın, bir bridge'in slave'leri bridge'in
  altında). Master ve bridge satırlarının solundaki **ok** satırı açar / kapatır. Bloklar üst bloktan
  çıkıp alt blokta biten **dirsek çizgilerle** bağlıdır; bağlantının kendisi süren bloğun altında, kendi satırındaki
  **düğümdür**. Çapraz çizgili interconnect işareti ve adıyla (`axil_xbar_SEQ_MAIN · 1×2`, turuncu çizgi) bir
  **interconnect**, `→ direct link` (yeşil çizgi) bir **doğrudan bağlantı**. Düğüme tıklayınca bağlantı seçilir ve türü
  (Auto / Interconnect / Direct link) bir menüden değiştirilir.
- **Yön**: bağlantının çizgisi master'ların **sağından** çıkar, düğümün ortasından geçer ve slave'lere **soldan**
  girer; çizgiler ikonların içinden geçmez.
- **Birden fazla master**: bağlantıyı ilk master (ana bus'ta örn. hexbus, alt sistemde bridge) sürer; diğer
  master'lar (örn. bir DMA) onunla aynı hizada, düğümden önce durur ve aynı çizgiye sağdan bağlanır
  (`axil_xbar · 2×1`); içi boş işaretle, italik `UART_DMA ↗` ve sağda *also drives this* olarak anılır. M0 / M1 gibi
  port adları ağaçta yoktur.
- **Her alt sistemde bir komut sıralayıcı**: alt sistem = köprü (cmd_seq ya da düz bridge) + arkasındaki ağaç.
  Sıralayıcının register'ları alt sistem penceresinin başındadır, gerisini alt bus'a geçirir; bir alt sisteme
  ikinci bir sıralayıcı bağlanmaz. Aynı birimleri başka bir sıralayıcıyla sürmek için bir alt seviyede yeni bir alt
  sistem kurulur (iki 1×2 crossbar bir 2×4 crossbar'dan daha az mantık harcar).
- **Diyagramda** da her bağlantının bir rozeti vardır: doğrudan bağlantıda kablonun üstünde `→ direct`,
  interconnect'te bloğun üst kenarında interconnect işareti ve `1×2`. Rozete tıklamak aynı menüyü açar; bloğa tıklamak yalnızca bloğu
  seçer. Bir bağlantıda birden fazla slave ya da master varsa *Direct link* soluk durur ve nedeni yazar.
- Üstünde arama (ad ya da adres) ve **Ekle** menüsü, altında renk açıklaması. Ortada aynı sistemin üç görünümü:
  **Adres haritası** (şerit ve düzenlenebilir adres ağacı), **Diyagram** (tüm sistem), **Pinler** (seçili
  interconnect'in üretilen HDL pinleri).
- **Sağ panel seçime göre değişir**; ayarlar doğrudan panelde düzenlenir (ayrı bir düzenleme penceresi yoktur):
  **proje** → özet, otomatik adreslerin başlangıcı ve varsayılan pencere, bağlantı listesi; **bağlantı** → türü
  (Auto / Interconnect / Direct link), interconnect ise modül adı, master'lar ve slave'ler (↑ ↓ ile port sırası
  değişir; bir alt sistemin M0'ı sabittir); **alt sistem** → ad, tip (slave grubu / cmd_seq), taban (kilitli),
  boyut, kendi penceresi, cmd_seq parametreleri, iletilen aralık ve iki portu; **slave** → ad, taban (kilitli),
  boyut (harici slave'de kullanılan bayt), aralık ve portu. Yazmaç haritası, HDL Generator, bağlantıya git ve
  sil başlığın sağındaki simgelerdir.
- **Adlar**: adres haritasında içinde slave'ler olan pencereye **alt sistem** denir; aynı giriş diyagramda bir
  **BRIDGE** bloğudur (bir bağlantının slave'i, sonrakinin master'ı), komut sıralayıcıysa *Command Sequencer*
  yazar. Bus'lara ayrıca ad verilmez; bağlantılar ya interconnect'in modül adıyla ya da `master → slave` diye anılır.
- Seçim her yerde aynıdır: ağaç, adres haritası ve diyagram birbirini izler.
- **Bağlantı türü** (her bağlantı için ayrı): **Auto** (varsayılan) bağlantıda birden fazla master ya da slave varsa crossbar
  üretir, bir master ve bir slave varsa master'ı doğrudan slave'e bağlar (crossbar yok). **En üst seviyede** (hexbus'ın
  sürdüğü bağlantı) Auto bunu yalnızca tek slave adresin tamamını kendisi çözüyorsa yapar: komut sıralayıcı alt
  sistem (cmd_seq) böyledir, düz bir IP değildir (onun önüne `axil_xbar` konur). Böylece yanlış bir adres her
  zaman decode hatası alır, başka bir register'a düşmez. **Interconnect** her zaman interconnect (axilxbar) üretir (sonradan port
  eklemeye yer). **Direct** yalnızca bir master ve bir slave ile seçilebilir. Ayar en üst seviye için projenin
  `interconnect.connect`, alt sistem için `xbar.connect` alanında saklanır.
- **cmd_seq adresin tamamını çözer** (`ADDR_CHECK = 1`, üretilen `_pk` ve şablonlarda): kendi penceresi
  `[31:16] = {SELF_HI, SELF_ID}`; yalnızca alt sistemin penceresi (arkasında crossbar varsa) ya da tek slave'inin
  penceresi (crossbar yoksa) iletilir, geri kalan her erişime cmd_seq kendisi DECERR döner.
- **Üst çubuk** yalnızca tüm sistemi ilgilendirenleri taşır: *İçe aktar…*, **Dışa aktar** menüsü (Excel, C header,
  assembler include, .xbar.json, diyagram PDF / draw.io) ve **HDL'i göster**.
- **Ekleme ve düzenleme** ilgili yerdedir: Sistem panelindeki **Ekle** menüsü seçili bus'a slave (IP Kütüphanesinden
  ya da harici), alt sistem veya master ekler; sağ panelde *Master ekle* ve *Slave ekle*; ağaçta sağ tık o girişin
  komutlarını (düzenle, register haritası, HDL bloğu, kilit, taşı, kaldır) açar; çift tık düzenler. Hepsi
  **System** menüsünde de var.

### Adres haritası

- Adres haritası bir **ağaçtır**: üst seviyedeki her satır üst interconnect'in bir slave portudur, sıra port
  numarasıdır (SLAVE0, SLAVE1 …). Bir **alt sistemin** (Subsystem) altındaki satırlar onun slave'leridir (her bus
  kendi SLAVE0'ından başlar). Derinlik sınırsızdır.
- Tablonun altında **+ IP Kütüphanesinden slave ekle…**, **+ Harici slave ekle…**, **+ Alt sistem ekle…** ve
  sıralama düğmeleri bulunur. Ekleme seçili alt sistemin içine (seçili satır bir alt sistemin içindeyse aynı bus'a),
  seçim yoksa üst bus'a yapılır. Her satırın sonundaki kalem ad / adres / boyutu düzenler, çöp kutusu satırı çıkarır
  (alt sistem içindekilerle birlikte; IP tanımları projede kalır). Aynı IP istenildiği kadar eklenebilir; örnekler IP adı
  ve 0'dan başlayan numarayla adlandırılır (`GPIO_0`, `GPIO_1` …; IP yeniden adlandırılırsa örnekler de izler),
  harici slave'ler `EXT_0` …, alt sistemler `SUB_0` … adını alır. Ad hücresine çift tıklayarak yeniden adlandırılır.
- **Taşıma**: satırlar sürükle-bırak ile bus içinde sıralanır ya da başka bir bus'a taşınır (bir alt sistem
  satırının üstüne bırakılan satır onun içine girer); sağ tık → **Taşı** da aynı işi yapar, ↑/↓ bus içinde kaydırır.
  Başka bir bus'a taşınan satırın sabit adresi otomatiğe döner; taşınan bir alt sistem içindekilerle gider, içindeki
  sabit adresler alt sisteme göre yerlerini korur. Bir alt sistem kendi içine taşınamaz.
- **Adresler globaldir**: her interconnect adresin tamamını çözer, alt sistem adresi değiştirmeden iletir; bir
  IP'nin adresi her yerde (C header, Debug Bridge, dokümanlar) aynıdır. Her satır ya *otomatik* ya *sabit*tir.
  Otomatikler, üst bus'ta başlangıç adresinden, bir alt sistemin içinde onun kendi penceresinden sonra liste
  sırasıyla ardışık ve boyutlarına hizalı adres alır; sabitlerin aralığını atlar. Adres hücresine yazılan değer
  kilitlenir; adresin yanındaki **kilit düğmesi** adresi kilitler (sabit) ya da otomatiğe döndürür. Bir alt sistemin
  içindekiler her zaman onun penceresinin iletilen kısmında olmalıdır (değilse hata).
- **Alt sistem**: slave'leri bus'ındaki tek bir pencerede toplar; penceresinin başı isteğe bağlı olarak alt sistemin
  kendisine ayrılır (**kendi penceresi**: yok, 256 B … 256 MB; register haritası bağlanmaz), geri kalanı içindekilere
  iletilir. **Birden fazla slave'i (ya da ek master'ı) varsa kendi crossbar'ı üretilir**: üst bus'taki SLAVE portu
  bu crossbar'ın MASTER0'ına bağlanır. **Tek slave'i varsa crossbar üretilmez**: üst bus'taki SLAVE portu doğrudan o
  slave'e bağlanır (Type / IP sütununda *Alt sistem · doğrudan* yazar). İkinci bir slave ya da ek master eklenince
  crossbar kendiliğinden oluşur. **Pencere** *otomatik* ise kendi penceresini ve içindekileri kapsayan en küçük 2'nin
  kuvvetidir; içerik büyüdükçe büyür ve ondan sonraki otomatik adresler yeniden dizilir. Elle seçilen (kilitli) pencere
  sabit kalır; sığmayan bir ekleme, taşıma ya da boyut değişikliği yapılmaz ve hata gösterilir. Tek slave'li alt
  sistemde adres çözülmediği için penceresinin slave'in penceresinden büyük olan kısmı da o slave'e gider.
- **Alt sistem türü**: *Slave grubu* (yukarıdaki gibi) ya da **Komut sıralayıcı (cmd_seq)**. Her alt sistem komut
  sıralayıcı değildir; tür alt sistem eklenirken ya da düzenlenirken seçilir. Komut sıralayıcı alt sistemde
  üst bus'taki SLAVE portu ile alt sistemin MASTER0'ı (ya da tek slave'i) arasında `hdl/cmd_seq` bloğu durur:
  pencerenin ilk **64 KB**'ı (kilitli kendi penceresi) cmd_seq'in registerlarıdır (CTRL, STATUS, R0–R15, D-mem),
  geri kalanı değişmeden içindekilere iletilir. Ayarları: I-mem / D-mem adres bitleri, pass-through ve sıralayıcı
  zaman aşımları. `SELF_ID` tabanın [23:16] bitlerinden gelir; kurallar: taban 64 KB'ye hizalı, pencere en fazla
  16 MB, `DMEM_AW` ≤ 13. cmd_seq'in registerları alt sistemin adıyla Debug Bridge'de, C header'da ve Excel'de görünür;
  Debug Bridge'den **Komut sıralayıcı** arayüzü açılır. cmd_seq IP kütüphanesine slave olarak eklenmez (hata verir).
  Örnek proje: `examples/cmd_seq/cmd_seq_demo.axproj.json`.
- Üstteki şerit haritayı adres sırasıyla çizer; alt sistemler çerçeveli blok olarak, kendi penceresi taralı, içindekiler
  içinde gösterilir. Renkler blok diyagramıyla aynıdır: IP mavi, harici slave gri, alt sistem teal.
- **Varsayılan pencere** (başlangıç adresinin altında): boyutu elle seçilmemiş her slave'in adres aralığı, 4 KB ile
  başlar. **Boyut** hücresinden seçilen boyut ya da boyutun yanındaki **kilit düğmesi** o slave'in
  boyutunu kilitler, varsayılan değişse de değişmez; kilit açılınca (ya da *varsayılan* seçilince) yeniden bu ayarı
  izler. Tablo başlığında *Adres* ve *Boyut* yazılarının önündeki kilit ikonları tüm adres / tüm boyut
  kilitlerini birden kapatır ya da açar (üzerine gelince açıklar). Satırlardaki kilitler kendi sütunlarında sağa,
  değerin hemen yanına yaslıdır; başlıktaki ikon onlarla aynı hizadadır. IP pencereden büyükse pencere kendiliğinden büyür.
- **Harici slave**: projede register haritası olmayan slave'ler (bellek, hazır IP) ad, adres ve kullanılan alanla girilir.
- **Excel'e aktar…** tüm adres haritasını register ayrıntılarıyla `.xlsx` olarak yazar (alt sistem içindeki IP'lerin
  bus'ı Özet sayfasında yazar).

- **C header…** adres haritasının C header'ını yazar (`<proje>_map.h`): her IP tanımı için bir kez register
  offset'leri, bit alanlarının shift / mask tanımları ve IP sürümü; her örnek için `<ÖRNEK>_BASE`, `<ÖRNEK>_SIZE` ve
  register adresleri (`UART0_PHY_CTRL = UART0_BASE + UART_PHY_CTRL_OFFSET`); harici slave'ler ve alt sistemler
  için taban ve pencere. Register haritasının kendi adresi olmadığı için (bir IP birden çok yerde olabilir) header
  HDL Generator'da değil burada üretilir. Komut satırı: `python -m axil_studio.core.cheader proje.axproj.json -o map.h`.
- **Assembler include…** aynı adları cmd_seq assembler'ı için `.equ` satırları olarak yazar (`<proje>_map.inc`;
  register adresleri mutlak, bit alanları `_SHIFT` / `_MASK`). Programda `.include "<proje>_map.inc"`. Komut
  sıralayıcı arayüzü bu adları dosyaya gerek kalmadan doğrudan projeden alır.

### Bus bağlantıları ve diyagram

- Crossbar gereken her bus bir interconnect'tir: birden fazla master'ı ya da slave'i olan üst bus ve alt sistemler
  (ya da bağlantısı *Interconnect* seçilenler). System Builder'da bir bağlantı seçilince sağ panelde doğrudan
  bağlantı mı interconnect mi olduğu yazar (doğrudan bağlantıda crossbar üretilmez, modül adı gizlidir).
  Seçilen interconnect'in **modül adı** (alt sistemlerde varsayılan
  `axil_xbar_<alt sistem>`) ve **master'ları** ayarlanır. Bir alt sistemin crossbar'ında MASTER0 her zaman üst bus'tan
  gelen isteklerdir; ek master'lar (ör. yerel DMA) eklenebilir ve yalnızca o crossbar'ın slave'lerine erişir (tek
  slave'li alt sisteme master eklemek ona crossbar kazandırır). **Wrapper** stili tüm interconnect'ler için ortaktır
  ve HDL Generator'da bir interconnect bloğu seçiliyken *Packed AXI wrapper for HDL Designer* kutusuyla seçilir.
- **Komut sıralayıcı alt sistemlerde** MASTER0'ı cmd_seq bloğu sürer (üst bus'tan gelen istekler cmd_seq'ten
  geçer). HDL Generator her biri için ayarları gömülü `<alt sistem>_cmd_seq_pk.v` bloğunu ve cmd_seq RTL'ini
  (`hdl/cmd_seq/rtl`) `ip/cmd_seq/` altına export eder (S_AXI üst bus'taki SLAVE portuna, M_AXI alt sistemin
  MASTER0'ına ya da tek slave'ine bağlanır).
- Slave portları adres haritasından gelir (salt okunur liste; satıra çift tık System Builder'ı açar, alt sistem
  satırına çift tık o alt sistemi seçer). Master'larda satırdaki kalem adı değiştirir, çöp kutusu siler;
  ada çift tık da olur.
- **Blok diyagramı**: *Tüm sistem* görünümü bütün hiyerarşiyi soldan sağa çizer: master'lar → interconnect →
  slave'ler; alt sistem ayrı bir bloktur (üst bus'ın slave'i; kendi crossbar'ının MASTER0'ı ya da tek slave'ine
  doğrudan bağlı), ek master'lar onun altında durur. Bir interconnect'e ya da master'a tıklamak onu seçer, alt
  sisteme çift tık onu seçer. *Seçili interconnect (pinlerle)* görünümü tek crossbar'ı üretilen HDL'deki pin adları,
  genişlikleri ve yönleriyle çizer. Bloklar rolüne göre ayrı renklidir (master mor, crossbar kehribar, IP mavi,
  harici slave gri, alt sistem teal), zemin beyazdır. Her bağlantının master ucunda dolu **M**, slave ucunda boş **S**
  rozeti vardır; direkt bağlantılar yeşil *direkt* etiketiyle gösterilir. **Gösterim** seçimi bağlantıların ayrıntısını belirler: *Master / slave*
  (bağlantı başına tek ok, varsayılan), *AXI Lite (Basitleştirilmiş Görünüm)* (tüm sistemde AW / W / B / AR / R
  kanalları, tek crossbar'da yöne göre gruplu sinyaller), *AXI Lite (Detaylı Görünüm)* (tüm pinler) ve *HDL
  Designer (REQ / RSP)*; üretilen dosyaları değiştirmez. **PDF…** ve **draw.io…** gösterilen diyagramı o anki görünüm
  ve gösterimle, açık renklerde ve beyaz zeminde kaydeder; draw.io dosyasında her blok, yazı ve bağlantı ayrı,
  düzenlenebilir bir şekildir. Fare tekerleği imleç etrafında yakınlaştırır, boş alanı sürüklemek kaydırır,
  trackpad'de iki parmakla sıkıştırma da çalışır.
- **HDL'i göster** crossbar wrapper'larını HDL Generator'da açar: her crossbar için `<ad>.v` ve (*Ayrık portlar +
  HDL Designer* stilinde) onu saran `<ad>_pk.v`, ZipCPU `axilxbar.v` / `addrdecode.v` ile birlikte
  `ip/interconnect/` altına export edilir. Tek slave'li alt sistemler için dosya üretilmez. HDL spec'i komut satırında:
  `python -m axil_studio.core.axilgen --dump-spec <proje>`.
- Üst interconnect'in ayarları proje dosyasında (`.axproj.json` içindeki `interconnect`), bir alt sistemin crossbar
  ayarları alt sistemin kaydında (`xbar`) saklanır. **İçe aktar** `.xbar.json` dosyasından seçili interconnect'in modül
  adını, stilini ve master'larını alır (slave'ler ve adresler adres haritasından gelir); **Dışa aktar** seçili
  interconnect'in tam ayarını yazar (komut satırı için).

## axilxbar wrapper

ZipCPU `axilxbar.v` (`hdl/v2005/interconnect/axilxbar.v`) yapısına dokunulmadan kullanılır; yalnızca parametreleriyle
yapılandırılır: `NM`, `NS`, `SLAVE_ADDR`, `SLAVE_MASK`, `OPT_LOWPOWER`, `OPT_LINGER`, `LGMAXBURST`,
`C_AXI_DATA_WIDTH`, `C_AXI_ADDR_WIDTH`. wb2axip dosyalarında yalnızca uyumluluk değişiklikleri vardır; mantık
değişmez (Yosys eşdeğerlik kontrolüyle ispatlı, bkz. `hdl/v2005/README.md`):

- `axilxbar.v`, `addrdecode.v`: tüm `localparam`'lar `parameter` yazılmıştır (değerler aynı), HDL Designer gibi
  Verilog-2005 araçları kabul eder; bunlar dışarıdan verilmez.
- `addrdecode.v` (165. satır): `|prerequest[NS-1:1]` yerine eşdeğeri `|(prerequest >> 1)`. Tek slave'de (`NS=1`)
  çalışmayan bir dalda bile ters sıralı `[0:1]` dilimi oluşuyor ve iverilog elaborasyonda hata veriyordu.

axilxbar'ın portları düz vektörlerdir; üstüne iki wrapper üretilir, ikisi de mantık eklemez, yalnızca
sinyalleri adlandırır ve dilimler:

| Dosya | Portlar | Ne zaman |
|---|---|---|
| `<ad>.v` | Her port ayrı AXI4-Lite sinyalleri: `MASTER<i>_AXI_*` (master'ın `M_AXI_*`'ına), `SLAVE<j>_AXI_*` (slave'in `S_AXI_*`'ına) | Her zaman |
| `<ad>_pk.v` | HDL Designer için paketli: `MASTER<i>_AXI_REQ/RSP`, `SLAVE<j>_AXI_REQ/RSP`; içinde `<ad>.v` | *Ayrık portlar + HDL Designer* seçiliyse |

İki wrapper'da da slave başına `SLAVE<j>_ADDR` / `SLAVE<j>_MASK` generic'leri vardır ve axilxbar'ın
`SLAVE_ADDR` / `SLAVE_MASK` parametresine olduğu gibi geçer: `(adres & MASK) == ADDR` ise slave j seçilir.
Haritada olmayan adrese axilxbar kendisi DECERR döner. Port sayısı adres haritasından gelir; slave eklemek ya
da çıkarmak için System Builder'da değiştirip yeniden üret. Generic'i HDL tarafında değiştirirsen projedeki
adres haritasını da güncelle.

Komut satırı arayüzün **Üret…** düğmesiyle aynı dosyaları üretir (arayüz olmadan doğrulamak için): projedeki
her crossbar (üst bus ve birden fazla slave'i ya da ek master'ı olan her alt sistem), projedeki modül adları, master'lar ve port stiliyle;
önce adres haritası ve interconnect'ler denetlenir, hata varsa hiçbir dosya yazılmaz. `--xbar-name`, `--nm` ve
`--xbar-style` yalnızca verildiklerinde projedeki ayarın yerine geçer (`--xbar-name`, `--nm`: üst interconnect).

```
python -m axil_studio.core.axilgen --xbar bench.axproj.json -o out             # tüm interconnect'ler, proje ayarlarıyla
python -m axil_studio.core.axilgen --xbar bench.axproj.json --nm 2 -o out      # üst interconnect'te 2 master
python -m axil_studio.core.axilgen --xbar out/axil_xbar.xbar.json -o out        # tek interconnect, kayıtlı ayarlarla
python -m axil_studio.core.axilgen --xbar bench.axproj.json --xbar-style signals -o out   # _pk.v olmadan
```

Modül adları tüm tasarımda tek olmalı: interconnect'ler, IP'ler ve `_pk` wrapper'ları aynı adı alamaz, ZipCPU
modüllerinin adları (`axilxbar`, `addrdecode`, `skidbuffer`, `easyaxil`) kullanılamaz.

HDL projesine `<ad>.v` (ve kullanılıyorsa `<ad>_pk.v`) ile `hdl/v2005/interconnect/axilxbar.v`,
`hdl/v2005/interconnect/addrdecode.v`, `hdl/v2005/common/skidbuffer.v` eklenir (wb2axip, Apache 2.0). Üretilen
sarmalayıcılarda `localparam` yoktur (`AW`, `DW`, `SW` gövde parametresi); hepsi Verilog-2005.


## Paketli AXI portu (REQ/RSP)

Blok diyagramda bir AXI4-Lite arayüzü 19 tel yerine 2 telle bağlanır:

| Vektör | Yön | İçerik |
|---|---|---|
| `*_AXI_REQ [110:0]` | master → slave | AWADDR, AWPROT, AWVALID, WDATA, WSTRB, WVALID, BREADY, ARADDR, ARPROT, ARVALID, RREADY |
| `*_AXI_RSP [40:0]` | slave → master | AWREADY, WREADY, BRESP, BVALID, ARREADY, RDATA, RRESP, RVALID |

Paketli bus her zaman 32 bit adres ve veri taşır; daha dar adresli çekirdekler wrapper içinde kesilir.

- Xbar'ın `_pk` wrapper'ında portlar `MASTER<i>_AXI_REQ/RSP` ve `SLAVE<j>_AXI_REQ/RSP` olur; parametresi yoktur.
- Paketli IP'lerin üst modülü `SLAVE_AXI_REQ/RSP` portludur.
- Hazır modüller için: HDL Generator'da **Hazır modülü sar…** ya da `python -m axil_studio.core.axilgen --pack axilgpio.v -o out`.
  ANSI başlıklı her modülde çalışır; `S_AXI_*` grubu `SLAVE_AXI_REQ/RSP`, `M_AXI_*` grubu `MASTER_AXI_REQ/RSP` olur, diğer portlar aynen geçer.
- **`_pk` bloklarında parametre (generic) yoktur.** VHDL üst blok Verilog parametrelerini `integer` generic'e çevirir;
  32 bitlik adres ve maskeler (ör. `32'hFFFF_F000`) taşar. Bu yüzden değerler bloğun içine sayı olarak yazılır: port
  genişliklerinde (`[NOUT-1:0]` → `[29:0]`) ve içerideki modülün örneklenmesinde. Hazır IP için varsayılanlar kullanılır;
  başka değer için pencere üretmeden önce parametreleri sorar, komut satırında `--set AD=DEĞER` (tekrarlanabilir):
  `python -m axil_studio.core.axilgen --pack axilgpio.v --set NOUT=8 --set NIN=2 -o out`. Interconnect `_pk`'sinde adres
  haritası Studio'daki haritadan sabit yazılır; adres değişince yeniden üret. Dosya ve modül adları değişmedi.
- Hazır paketli sarmalayıcılar (varsayılan değerlerle, parametresiz) IP paketlerinde ve `hdl/v2005/` içinde: `ips/axilgpio/hdl/axilgpio_pk.v`, `ips/uart/hdl/axiluart_phy_pk.v`, `hdl/v2005/hexbus/hexbus_axil_top_pk.v` (`CLK_FREQ_HZ` = 50 MHz, `BAUD_RATE` = 115200; farklı saat için `--set` ile yeniden üret), ayrıca `hdl/cmd_seq_pk.v` (`SELF_ID` = 0); `ips/axilgpio/hdl/axilgpio.v` çekirdeğin kendisi (ZipCPU, Apache-2.0), `axilgpio_a32.v` onun 32 bit adresli sarmalayıcısı (Libero bus interface gibi port genişliklerinin eşit olmasını isteyen araçlar için).
- `hdl/v2005/`: hexbus (UART'lı) + interconnect + UART (axiluart_phy) + axilgpio için `localparam`'sız Verilog-2005 dosya seti (HDL Designer, Libero Verilog modu); orijinallerle eşdeğerliği Yosys ile ispatlı, örnek sistem ve `no_localparam.py` çeviricisi içinde.
- `examples/cmd_seq_rs485/`: üç komut sıralayıcı (ana + GPIO + UART), RS-485 terminalinden gelen bayta cevap ve LED blink; alıcı / verici UART çalışırken PC'den seçilir; HDL Designer blokları ve sistem simülasyonu içinde.
- `examples/cmd_seq_led_fade/`: komut sıralayıcının axilgpio'daki iki LED'i PWM ile yumuşak geçişle sürdüğü örnek (program, axilgpio kütüphanesi, proje, RTL simülasyonu).

HDL Designer'da: hexbus `MASTER_AXI_REQ/RSP` ↔ xbar `_pk` `MASTER0_AXI_REQ/RSP`; xbar `SLAVE0_AXI_REQ/RSP` ↔ IP `SLAVE_AXI_REQ/RSP`.


## UART-to-AXI Debug Bridge

- Adres haritası System Builder'dan gelir: aynı IP birden çok kez yerleştirildiyse her örnek kendi adı ve adresiyle ayrı listelenir. Projede olmayan IP'ler yalnızca hata ayıklama için **Ek IP** ile bir `.regspec.json`, başka bir `.axproj.json` ya da IP kütüphanesinden eklenir (projede `debug` altında saklanır, adres haritasını ve interconnect'i etkilemez). **Ham adres erişimi** ile haritası olmayan herhangi bir adres okunup yazılır.
- Her bit alanının "Yazılacak" girişi tipine göre seçilir: tanımlı yazma değerleri varsa liste, bool / 1 bit için anahtar, diğerleri için alanın veri tipinde (uint, int, hex, binary, fixed point, ASCII …) sayı kutusu. **PULSE** alanları için *Darbe gönder*, **W1C** bayrakları için *Temizle* düğmesi anında yazar; RO / CONST salt okunurdur.
- Yazma read-modify-write'tır: okunan değer temel alınır, PULSE ve W1C bitleri 0 yazılır; salt yazılır registerlarda son yazılan değer temel alınır.
- Her bit alanının **⋯** menüsü (ya da sağ tık): **Özel değer yaz…** istenen veri tipinde değeri yazılacağa ekler ya da hemen yazar, **Register Map Editor'da düzenle…** IP'nin register haritasını o bit alanı seçili olarak açar. Ağaçta sağ tık: *Register haritasını düzenle* (Register Map Editor), *Adresini düzenle* (System Builder). Register haritası ve proje adresleri Debug Bridge'de değiştirilmez.
- Sağ tarafta üstte sekmeler: **Register**, **Canlı izleme**, **Config**; **Trafik** altta, yüksekliği ayarlanabilir. Hangi ekrandan okunursa okunsun (register paneli, canlı izleme, config) son okunan değer ve saati her ekranda gösterilir.
- **Canlı izleme**: İzle düğmesi ya da ağaçta sağ tık ile eklenen registerlar seçilen periyotta (ms) okunur; değişen değerler vurgulanır. Register satırına tıklayınca bit alanları alt satırlarda değer ve anlamlarıyla açılır. Seçili registerın **geçmişi** (milisaniye zaman damgalı her okuma ya da yalnızca değişimler, değişen bit alanlarıyla) altta listelenir; tüm kayıt **CSV'ye aktar** ile dışa alınır.
- **Config**: Config'e ekle ile register panelindeki yazılacak değer listeye eklenir; satıra çift tıklayınca bit alanlarıyla düzenlenip güncellenir. Satıra tıklayınca bit alanları açılır; *Cihazda* sütunu son okunan değeri gösterir, config'ten farklı alanlar kırmızıdır. Sıralama, Cihazdan oku, Karşılaştır, Cihaza gönder (sırayla yazar ve geri okur), `.axcfg.json` aç / kaydet.
- **IP arayüzü:** register haritası bir arayüz kimliği taşıyan IP'ler (Register Map Editor → *IP arayüzü*; projede
  ve kütüphanede IP ile birlikte saklanır) ağaçta simgeyle görünür. IP seçilince register panelinin üstünde arayüzün
  düğmesi çıkar; IP'ye çift tık ya da sağ tık da açar. Arayüz **ayrı bir uygulamadır**: Debug Bridge onu başlatır,
  arayüz de Debug Bridge'e yerel bir servisle bağlanır ve **aynı bağlantıyı ve istek kuyruğunu** kullanır (port
  ikinci kez açılmaz). Okuduğu değerler Debug Bridge'in ekranlarına ve trafik günlüğüne düşer, *Debug Bridge'de
  göster* ile aynı IP'nin register görünümüne dönülür. Arayüzler AXIL Studio'nun dışında da durabilir:
  *Debug* menüsü → *IP arayüzü klasörleri…* ile eklenen klasörlerde, açık IP kütüphanelerinin yanında ve
  `interfaces/` altında aranır. Tanıtım dosyası, protokol ve Python istemcisi: [`interfaces/README.md`](interfaces/README.md).

### UART arayüzü (uart)

uart IP paketinin (`ips/uart`; HDL modülü `axiluart_phy`) arayüzü (`interface/`, AXIL Studio ile gelen ayrı
uygulama); IP paketin `uart.axlib.json` kütüphanesinde, örnek proje
`ips/uart/examples/uart_demo.axproj.json`. Üstte ACLK frekansı (baud bölücüleri ve DE zamanlaması buna göre
hesaplanır; projede saklanır). Pencere AXIL Studio'nun temasını ve dilini kullanır.

- **Çalışma modu:** *Tek IP (2 telli)* ya da *4 telli çift*. Çift, aynı projede bu arayüzü kullanan iki uart
  örneğinden oluşur: biri gönderir (TX: DE sürekli açık ya da gönderirken açık, alıcı kapalı), diğeri alır (RX: DE
  kapalı, alıcı açık). Eş IP, bu IP'nin rolü ve TX'teki DE seçilip **Eşleştir** ile çift iki IP'nin ayarlarına birden
  kaydedilir (projede; iki IP'nin arayüzü de aynı çifti gösterir, Debug Bridge ağacının ipucu da belirtir).
  **Yönleri değiştir** rolleri güvenli sırayla takas eder (önce yeni alıcı ayarlanır, iki sürücü aynı anda açık
  kalmaz) ve iki FIFO'yu sıfırlar. Karakter formatı ve zamanlama iki IP'ye birlikte yazılır; durum kartı iki IP'nin
  DE, /RE ve FIFO değerlerini gösterir; terminal TX IP'sinden gönderir, RX IP'sinden alır. Eş IP adres haritasından
  çıkarılırsa arayüz tek IP moduna döner.

- **Hat ayarları:** baud, veri biti, parity, stop biti ve RTS/CTS → SETUP (bölücü ve gerçek baud hatası gösterilir);
  hat tipi (TTL / RS-232, RS-422, RS-485 4 telli, 2 telli, echo'lu), DE modu, half duplex, echo, polarite, TX/RX açık,
  DE lead / tail (µs; tail istenirse 1 bit süresi) → PHY_CTRL / PHY_TIMING. Durum: PHY_STATUS pinleri ve hat durumu,
  CFG_ERR, RX/TX FIFO doluluğu; CFG_ERR temizle, RX / TX reset. Ön ayarlar Debug Bridge config dosyalarıdır
  (`.axcfg.json`): forma yüklenir, formdan kaydedilir ya da Debug Bridge config listesine eklenir.
- **Terminal:** ASCII / HEX gönderme (sonuna CR, LF ya da CR+LF; `\r \n \t \xNN` kaçışları; ↑ ↓ geçmiş; dosya gönderme),
  RXREG'in periyodik okunmasıyla alım; ASCII, HEX ya da ASCII+HEX gösterim, RX satır sonu seçimi, zaman damgası.
  Parity / frame hatasıyla gelen byte'lar kırmızı zeminle işaretlenir; break ve overflow ayrıca bildirilir.
- **Doğrulama:** aşağıdaki donanım testlerinin arayüzü. Çift modunda PC bağlantısı seçilir: *iki yön için tek COM*
  (4 telli adaptör), *her bus'ta bir COM* (iki 2 telli adaptör) ya da *PC yok* (iki bus dışarıda birbirine bağlı).
  Önce iki IP'nin register testleri çalışır, sonra hat testleri; istenirse yönler değiştirilip tekrarlanır (tek 4
  telli adaptörle ters yön atlanır: adaptörün çiftleri sabittir). Hat adaptörü portu (ya da loopback), test edilen hat, test
  matrisi ya da DE lead / tail taraması seçilir; **Başlat** ile testler arka planda çalışır, sonuçlar canlı tabloya ve
  günlüğe düşer, **Durdur** testi keser. Çalışırken Debug Bridge'in canlı izlemesi durur ve bağlantısı kilitlenir; test
  bitince (durdurulsa da) kartın register'ları eski değerlerine döner. Ayarlar ve rapor JSON olarak kaydedilir.


### Komut sıralayıcı arayüzü (cmd_seq)

Komut sıralayıcı alt sistemlerin arayüzü (`interfaces/cmd_seq/`). Başlıkta kartın I-mem / D-mem boyutu (CAPS),
çalışma durumu ve I-mem'deki programın editördeki programla aynı olup olmadığı (IMEM_CNT / IMEM_SUM) görünür.

- **Bloklar:** Scratch tarzı görsel programlama. Soldaki paletten bloklar tuvale sürüklenir; bir bloğun altına ya
  da bir C bloğunun (tekrarla, eğer …) içine yaklaşınca oturur. Bir blok sürüklenince altındakiler de gelir; palete
  bırakılan blok silinir. Beyaz girişlere yazılır (register, sayı, `.equ` sabiti ya da adres adı; yazarken tamamlanır),
  renkli girişler menüden seçilir. Sağ tık: çoğalt, sil, döngü sayacı registerı, yakınlaştırma; boş alanda
  *Blokları düzenle*. Ctrl+tekerlek yakınlaştırır, boş alan sürüklenince kayar; Ctrl+Z / Ctrl+Shift+Z geri al / yinele.
  - Kategoriler: **Olaylar** (*program başladığında*, sabit), **Kontrol** (n kez tekrarla, sürekli, eğer / değilse,
    olduğu sürece, olana kadar, bus hatası olduysa, etiket / git, programı bitir, hata koduyla dur), **Proje**,
    **Bus** (adrese ya da register + ofsete yaz / oku), **Registerlar** (atama, `+= −= &= |= ^= <<= >>=`, D-mem),
    **Zamanlama** (bekle, *her n çevrimde* — TMR + WAITT ile kaymayan periyot, zamanlayıcı), **Sıralayıcı**
    (SNAP, SEV, WFE, IRQ, FENCE, NOP), **Alt programlar** (alt program / çağır / geri dön), **Gelişmiş**
    (tek assembler satırı, not, karşılaştır, *bayrak ise git*, LOOP). Karşılaştırmalar işaretli ve işaretsiz:
    `= ≠ < ≥ > ≤`.
  - **Proje** blokları adres haritasından gelir. Soldaki listede *Proje*'nin altında sıralayıcının altındaki register'lı
    IP'ler sıralanır; birine tıklanınca palet o IP'nin bloklarını gösterir: her register için başlık (ofset, erişim)
    ve yaz / oku / D-mem'e oku blokları, her bit alanı için alan ayarla (oku-değiştir-yaz, diğer bitler korunur),
    alan oku, *alan = değer olana kadar bekle* ve *eğer alan = değer ise*. Değerler register map'teki reset
    değeriyle ve veri tipiyle gelir. Bloktaki register / alan menüsü düz bir listedir: bloğun IP'sinin
    registerları (alanlar register başlıkları altında, bit aralığı ve tipiyle), başka IP'ler *Diğer IP* altında.
    Salt okunur registerlar yazma bloklarında çıkmaz. Adres haritası değişince palet ve menüler güncellenir.
  - **Veri tipleri:** sayı girişlerinin yanındaki küçük etiket (`hex ▾`, `bin ▾`, `uint ▾` …) tipi gösterir;
    tıklanınca hex, işaretsiz / işaretli ondalık, binary, octal, boolean, ASCII, Q sabit nokta ve (değer
    açıklaması varsa) enum seçilir. Varsayılan tip register map'teki alanın tipidir (yoksa 1 bit boolean,
    diğerleri hex); register olmayan girişler her yazımı kabul eder (`10`, `0x0A`, `0b1010`). Tip değişince sayı
    yeni tipte yeniden yazılır; alana sığmayan değer hata olarak işaretlenir. Alan değeri menüsü enum
    değerlerini o anki tipte gösterir.
  - **Programı bloklara çevirme:** *Program → bloklar* Program sekmesindeki programı, *Aç…* ise bir `.s` / `.asm`
    dosyasını bloklara çevirir. Döngüler (LDI + LOOP → *n kez tekrarla*, TMR / WAITT → *her n çevrimde*,
    JMP → *sürekli*), eğer / değilse, olduğu sürece, alan ayarla / oku / bekle / eğer kalıpları, CALL hedefleri
    (alt programlar) ve `.equ` sabitleri tanınır; tanınmayan satırlar *asm* bloğu olarak kalır. Sonuç yeniden
    üretilip karşılaştırılır; alttaki mesaj komutların aynı olup olmadığını söyler.
  - Sağda **üretilen program** (her bloğun metni yorum olarak) anında derlenir; hatalı blok kırmızı çerçeveyle
    işaretlenir, listedeki hataya tıklanınca bloğa gidilir. *Program başladığında* bloğuna bağlı olmayan bloklar
    soluk görünür ve programa girmez. R14 / R15 blokların geçici registerlarıdır; döngü sayaçları *otomatik* iken
    hiçbir bloğun kullanmadığı en yüksek registerlar (iç içe her seviye ve her alt program için ayrı) seçilir.
  - **Program editörüne aktar** programı Program sekmesine koyar ve derler; **Yükle ve çalıştır** ayrıca I-mem'e
    yükleyip başlatır. Çalışırken ya da adım adım ilerlerken PC'deki komutun bloğu sarı çerçeveyle gösterilir.
    Blok programı `.seqblocks.json` olarak kaydedilir; üretilen program yanına aynı adla `.s` yazılır. Dosya yolu
    projede sıralayıcı başına saklanır ve arayüz açılınca yüklenir.
- **Program:** editör (yeni, aç, kaydet), **Derle** (F5): hatalı satır işaretlenir, sağda listing (PC, 64 bit kelime,
  disassembly, kaynak). Programda projenin adresleri adıyla kullanılır (`UART0_PHY_CTRL`, `ADC_BASE+4`, alan
  `_SHIFT` / `_MASK`), `.include` da çalışır. **I-mem'e yükle**: bağlantı kilitlenir, sıralayıcı durdurulup
  resetlenir, program yazılır ve IMEM_CNT / IMEM_SUM / IMEM_PHASE ile doğrulanır; **Yükle ve çalıştır** ardından
  başlatır. Program dosyasının yolu ve son yüklenen programın toplamı projede saklanır.
- **Çalıştır:** Çalıştır, Durdur, Adım, Reset, **Satıra kadar çalıştır** (editördeki imleç satırına kadar adım adım;
  donanımda breakpoint yok), ENTRY; CTRL ayarları (ERR_HALT, SNAP_EN, PT_WR_RUN, IRQ_EN). Durum: PC ve kaynak satırı
  (editörde ve listing'de vurgulanır), bayraklar, hata kodu açıklamasıyla, ERR_PC / ERR_ADDR, IRQ_STAT (temizle),
  SNAP_CNT, TIMER, terk edilmiş transfer; R0–R15. **İzle** seçiliyken 250 ms'de bir okunur (Debug Bridge
  günlüğüne yazılmaz).
- **D-mem:** tüm D-mem penceresi (SNAP_EN açıksa yayınlanan bank); değere çift tıklayıp yazılır.

## HDL Generator

Projede kullanılan tüm HDL tek **export klasöründe** toplanır; her dosya bir kez yazılır:

```
<export>/
  ip/
    common/          birden çok grubun kullandığı dosyalar (skidbuffer.v …), tek kopya
    <IP>/            IP'nin kendi kaynakları, register haritasından üretilen slave (<ip>.v, <ip>_pk.v) ve
                     örneklerinin üretici blokları (<örnek>_pk.v)
    <blok>/          elle eklenen blok (ör. hexbus Debug Bridge) ve kaynakları
    interconnect/    axilxbar.v, addrdecode.v ve crossbar wrapper'ları
    cmd_seq/         cmd_seq RTL ve her sıralayıcı alt sistemin bloğu
  files.f            tüm dosyalar, derleme sırasıyla
  export.json        yazılanların kaydı (yol, tür, grup, SHA-256)
```

- **Tek kopya:** bir IP'nin kaynakları örnek sayısından bağımsız bir kez kopyalanır; iki grubun kullandığı dosya
  `ip/common/` altına gider. Aynı adlı iki farklı dosya export'u durdurur (modüller çakışırdı).
- **Güvenli yazma:** içeriği değişmeyen dosya yeniden yazılmaz (HDL Designer / Vivado gereksiz yeniden derlemez).
  Artık üretilmeyen dosya yalnızca önceki `export.json`'da kayıtlıysa ve o zamandan beri elle değiştirilmediyse
  silinir; klasöre elle konan dosyalara dokunulmaz. Doküman, testbench ve örnekleme şablonları export'a girmez.
- **IP kaynakları:** her IP kendi HDL dosyalarını derleme sırasıyla `sources` alanında listeler (IP Library →
  *Kaynak dosyalar…*). Yol, listeyi tutan dosyaya (kütüphane ya da proje) göredir; AXIL Studio ile gelen dosyalar
  `@studio/...` yazılır. IP kütüphaneden projeye alınınca ya da proje başka yere kaydedilince yollar taşınır.
  Yerleşik IP'ler (GPIO, UART, cmd_seq) ve üreticiler (`axil-generator.json` → `sources`) listelerini getirir.
- **Bloklar:** sol tarafta projenin blokları bölümler hâlinde: *Masters* (Interconnect'teki hexbus ve sıralayıcı
  köprüleri; ayarlanmamışsa işaretli), *Slaves* (register haritalı IP'ler ve üretici örnekleri), *Interconnect*
  (her crossbar), *Sequencers* ve *Elle eklenen*. Her blok satırı işaretlenebilir; altında export edeceği dosyalar.
  Sağda seçili bloğun kartı (ayar, register haritası, export durumu) ve dosya önizlemesi / Spec sekmesi.
- **Seçilenleri export et / Tümünü export et:** üreticiler penceresiz, projede saklanan ayarlarla çalışır.
  Kısmi export diğer dosyalara ve `export.json` kayıtlarına dokunmaz; `files.f` sırası korunur.
- **Editörde aç:** `.v` / `.vhd` dosyası Notepad++ ile (kuruluysa), yoksa yerleşik editörde (kaydet, geri al,
  bul, satıra git) açılır. Üretilen dosya için önce export önerilir; elle değişiklik bir sonraki export'ta ezilir.
- **Blok ekle…:** kütüphaneden IP, üreticili blok ya da hazır AXI4-Lite modülünü sarma tek pencerede.
- **Bloğu kaldır:** yalnızca elle eklenen bloklar; diğerlerinde menü nedenini gösterir (adres haritasından,
  Interconnect'ten ya da sıralayıcıdan gelir).
- **`<örnek>_axi.v`:** hazır HDL'li IP'ler için `_pk.v`'nin yanına düz AXI portlu sarmalayıcı da yazılır; Libero /
  Vivado'da isteyen onu kullanır. Üst blok dışındaki tüm bloklar export klasöründen doğrudan eklenebilir.
- **Register kilidi:** üreticisi ya da hazır HDL'i olan IP'lerin register yapısı kilitlidir; açıklamalar ve değer
  anlamları düzenlenebilir.
- **Testbench çalıştır:** seçili slave'in testbench'i (iverilog).

### Üreticiler

Bazı IP'lerin kendi **üretici uygulaması** var: anlamlı değerleri sorar (saat, baud, hat tipi, pin
sayısı …), IP'nin parametre değerlerini hesaplar. Studio da **`<örnek>_pk.v`** yazar: paketli AXI
portları, **parametre yok**, değerler port genişliklerinde ve IP'nin örneklenmesinde gömülü, örnek
başına ayrı modül (UART1 → `uart1_pk`, UART2 → `uart2_pk`; ikisi farklı baud'da olabilir). VHDL üst
blok generic görmez, 32 bitlik değerler taşmaz.

- **Yapılandır…:** IP'nin üretici penceresini açar (bloğun satırı, IP'nin başlık satırı ya da dosyalarından biri
  seçiliyken; birden çok örnek varsa hangisi olduğu sorulur; çift tık ve sağ tık menüsü de açar). Hesaplanan değerler yazarken güncellenir (baud
  böleni, gerçek baud ve hata %, DE çevrimleri …); hata varsa Tamam kapalıdır.
- System Builder'da örneğe sağ tık → *HDL bloğunu yapılandır*.

| Üretici | Ayarlar | Parametreler |
|---|---|---|
| `uart` | saat, baud, veri / parite / stop, hat (TTL/RS-232, RS-422, RS-485 4 / 2 telli, yankılı), DE lead / tail µs, FIFO, pinler, RTS/CTS | `INITIAL_SETUP`, `DEF_CTRL`, `DEF_TIMING`, `LGFLEN`, `HAS_*` |
| `hexbus_axil_top` | saat, baud, adres genişliği | `CLK_FREQ_HZ`, `BAUD_RATE`, `C_AXI_ADDR_WIDTH` |
| `axilgpio` | çıkış / giriş sayısı, reset sonrası çıkışlar | `NOUT`, `NIN`, `DEFAULT_OUTPUT` |
| `arinc429` (a429 deposu, `generator/`) | saat, RX kanal sayısı, TX / TX BIT, Word / Error RAM derinliği, Bit Diagnostic, RAM stili, top portları | parametre yok: örneğin register haritası ve `<örnek>_ip.vhd` |

**HDL'i kendisi yazan üreticiler** (`"wrap": false`): ayarları register haritasını da değiştiren IP'ler (ARINC 429)
için. Her örnek kendi ayarına sahiptir; aynı projede farklı RX sayılı ARINC 429'lar olabilir. Örneğin register
haritası, slave'i (`<örnek>_axil.v`) ve üreticinin yazdığı top'u (`<örnek>_ip.vhd`) bu ayarlardan üretilir; IP'nin
kendi haritası değişmez. Ayarlar System Builder'da örneğin *IP AYARLARI* kartından ya da HDL Generator'dan yapılır.

IP, üreticisini kütüphane kaydında belirtir (`"hdl_gen": "uart"`). Yeni üretici yazmak
(manifest, `generators/sdk/axil_gen.py`, protokol): `generators/README.md`.

## IP Library

- **Bu projedeki IP'ler**: projedeki tüm IP tanımları; altlarında adres haritasındaki örnekleri ve adresleri.
  Projedeki IP için: *Adres haritasına ekle*, *Register Map Editor'da aç*, *HDL'i göster*, *Kaynak dosyalar…*
  (IP'nin kendi HDL dosyaları, derleme sırasıyla; HDL Generator export'a kopyalar), *Kütüphaneye kaydet…*,
  *Projeden kaldır* (örnekleri de çıkar). Bir örneğe çift tık System Builder'ı açar.
- **Kütüphaneler**: IP kütüphaneleri `.axlib.json` dosyalarıdır; aynı anda birden fazla kütüphane açılabilir,
  açık kütüphaneler projeler arasında açık kalır. Her değişiklik dosyaya hemen yazılır. Kütüphanedeki IP
  *Projeye al* ile adres verilmeden projenin IP'lerine kopyalanır, *Adres haritasına ekle* ile ayrıca
  yerleştirilir. Projede aynı adlı IP varsa: projedekini kullan, kütüphanedekiyle değiştir ya da yeni adla al.
  Proje kullandığı kütüphaneleri `libraries` altında hatırlar ve açılınca onları da açar.
- Her IP'nin bir **sürümü** vardır (ör. `1.0.0`, `2.1.0-beta`); Verilog başlığına, C header'a (`<IP>_IP_VERSION`)
  ve dokümana yazılır. Kütüphane aynı IP'nin birden fazla sürümünü tutar; en yenisi üstte, önceki sürümler
  altında listelenir. Projeden kaydederken sürüm sorulur (öneri: en yeni sürümün bir sonrası).
- İçe aktarma: `.regspec.json` ya da başka bir `.axproj.json`.
- **IP paketi aç…**: AXIL Studio için yapılmış bir IP'nin klasörü (`axil-ip.json`; UART, GPIO, ARINC 429 …)
  tek seferde açılır: kütüphanesi listeye gelir, `generator/` ve `interface/` klasörleri HDL Generator ile
  Debug Bridge tarafından bulunur. Paketin kütüphanesi seçilince klasörleri görünür, **Belgeler** paketin
  `docs/` belgelerini açar. Klasör düzeni `ips/README.md`'de; AXIL Studio ile gelen paketler `ips/` altında.

## Ayrı pencereler

Ana pencere bir başlatıcıdır, her araç kendi penceresinde açılır. Araçların içindeki sekmeler de sekmeye çift
tıklayarak, sağ tık menüsünden ya da sağ üstteki **Ayrı pencere** düğmesiyle ayrı pencereye alınabilir; çoklu
monitörde yan yana kullanılabilir. Pencere kapatılınca (ya da **Pencereye geri al**) sekme yerine döner.

## Sürümler

Geliştirme aşaması: **early-alpha** (sonra alpha → beta → release). Uygulamanın **tek bir sürümü** vardır
(`axil_studio/__init__.py` → `APP_VERSION`); hub'da, pencere başlıklarında ve **Yardım → Hakkında**'da gösterilir.
Araçların ayrı sürümü yoktur. Kaydedilen proje dosyasına `generator` olarak yazan programın adı ve sürümü eklenir.

**Yalnızca uygulamayı değiştiren commit'ler sürümü 0.0.1 artırır**. `.githooks/pre-commit` bunu kendiliğinden yapar;
depoyu klonladıktan sonra bir kez etkinleştir:

```
git config core.hooksPath .githooks
```

Uygulama yolları (`axil_studio/`, `studio.py`, `ips/`, `hdl/`, `generators/`, `interfaces/`, `requirements.txt`)
değişirse sürüm artar; `docs/`, `tests/`, `.github/`, `.githooks/`, `scripts/`, `examples/` ve konumu ne olursa olsun
`*.md` dosyaları (ör. `ips/uart/docs/README.md`) sürümü artırmaz. Sürüm elle değiştirilmiş bir commit'te (ör. yeni
özellik için 0.2.0) hook dokunmaz. Elle artırmak için (her zaman artırır): `python scripts/bump_version.py`.

## Arayüz dili ve çeviriler

Kaynak dil İngilizcedir: koddaki her kullanıcı metni İngilizce yazılır ve `tr()` ile çevrilir
(`axil_studio/i18n/`). Her dil, İngilizce metinden çeviriye bir JSON kataloğudur (`tr.json`); katalogda olmayan
metin İngilizce kalır. Değer içeren metinler numaralı yer tutucu kullanır: `tr("{0} registers").format(n)`.

- **View → Language** dili seçer; seçim bir sonraki açılışta geçerli olur (uygulama yeniden başlatmayı önerir).
  Qt'nin kendi pencereleri (dosya seçici, Evet/Hayır) de seçilen dile geçer.
- Komut satırı ve testler için `AXIL_STUDIO_LANG=tr` ortam değişkeni seçimi geçersiz kılar.
- Ayar dosyası: Windows `%APPDATA%\AXIL Studio\settings.json`, macOS `~/Library/Application Support/AXIL Studio/`,
  Linux `~/.config/AXIL Studio/`.
- **Yeni dil eklemek:** `tr.json`'u `<kod>.json` olarak kopyala, değerleri çevir, kodu `i18n.LANGUAGES`'a ekle.
- `python scripts/i18n_check.py` koddaki her `tr()` metnini kataloglarla karşılaştırır: eksik çeviriler, kullanılmayan
  girdiler (`--prune` siler) ve yer tutucu uyuşmazlıkları. Testler de bunu çalıştırır.

## Geri al / yinele ve hata kaydı

- **Düzen → Geri al** (Ctrl+Z) / **Yinele** (Ctrl+Y, Ctrl+Shift+Z) projedeki her değişikliği geri alır: IP ekleme,
  adres, boyut, kilit, taşıma, interconnect ayarları… Register Map Editor'da ise henüz kaydedilmemiş register
  haritasındaki değişiklikleri (register, bit alanı, değer açıklaması…) geri alır; proje bundan etkilenmez.
  Kaydedilen noktaya geri dönülünce "kaydedilmemiş" işareti kalkar. Metin kutularında Ctrl+Z kutunun kendi geri
  almasıdır.
- **Beklenmeyen hatalar** bir pencerede gösterilir (kısa mesaj, ayrıntılar, **Ayrıntıları kopyala**) ve log dosyasına
  yazılır: ayar klasöründe `logs/axil_studio.log` (1 MB × 3). **Yardım → Log klasörünü aç** klasörü açar. Arka plan
  işlerindeki (seri port, testbench) hatalar da yakalanır; Qt uyarıları da log'a gider.

## İki parçalı yapı ve testler

Verilog üretimi iki ayrı parçadır ve ikisi ayrı doğrulanır. Aralarındaki tek veri **HDL spec** dosyasıdır
(`<modül>.hdlspec.json`, `axil_studio/core/hdlspec.py`): Verilog'u üreten koda giden verinin tamamı ve yalnızca koda
etki eden kısmı.

| Parça | Ne yapar | Nerede |
|---|---|---|
| **1. Girdi → HDL spec** | Araçlarda ya da komut satırında tasarlanan IP'den / adres haritasından HDL spec'ler çıkar: IP başına bir, interconnect başına bir | araçlar, `model.py`, `addrmap.py`, `hdlspec.py` (`ip_hdlspec`, `xbar_hdlspec`) |
| **2. HDL spec → Verilog** | Yalnızca HDL spec okunur; proje, adres haritası, isimler, açıklamalar görülmez | `hdlspec.py` (`verilog`, `generate`), `axilgen.py`, `xbargen.py`, `axilpack.py` |

| HDL spec | İçinde olanlar | Olmayanlar (koda etki etmez) |
|---|---|---|
| IP (`axil-ip-hdlspec`) | `module`, `hdl_designer_wrapper`, `registers[]`: `name`, `offset`, `wr_strobe`, `rd_strobe`, `fields[]`: `name`, `lsb`, `width`, `kind`, `reset`, `irq`, `sync` | açıklamalar, değer anlamları, gösterim biçimi, IP sürümü, yerleştirilmemiş alanlar, adres |
| Interconnect (`axil-xbar-hdlspec`) | `module`, `hdl_designer_wrapper`, `masters` (sayı), `slaves[]`: `addr`, `mask`, `parameters`: `OPT_LOWPOWER`, `OPT_LINGER`, `LGMAXBURST` | master / slave adları, IP'lerin kullandığı alan, kilitler |

Register ve alan adları IP spec'inde vardır, çünkü port ve sinyal adları onlardan oluşur. Üretilen Verilog'un yorum
satırlarında da yalnızca HDL spec'teki bilgiler bulunur; testbench IP'nin adresine bağlı değildir (üst adres
bitlerinin yok sayıldığını sabit bir adresle dener).

HDL spec'i görmek: HDL Generator önizlemesinin **Spec** sekmesi (seçili slave ya da crossbar; *.hdlspec.json* olarak
kaydedilebilir), Register Map Editor'daki **Spec** penceresi (hepsi salt okunur). Komut satırı:

```
python -m axil_studio.core.axilgen --dump-spec proje.axproj.json   # projedeki tüm IP ve interconnect HDL spec'leri
python -m axil_studio.core.axilgen --dump-spec ip.regspec.json
python -m axil_studio.core.hdlspec my_ip.hdlspec.json -o out        # Parça 2 tek başına: HDL spec'ten Verilog
python -m axil_studio.core.hdlspec my_ip.hdlspec.json --check       # yalnızca doğrula
```

Bir hata çıkınca yeri böylece ayrılır: HDL spec yanlışsa Parça 1, HDL spec doğru ama Verilog yanlışsa Parça 2.

**Testler** (`tests/`, pytest):

- `tests/part1/` (girdi → HDL spec): `tests/data/ip` (register haritaları) ve `tests/data/xbar` (crossbar ayarları)
  ile örnek bir hiyerarşik projeden çıkan HDL spec'lerin `tests/data/hdl` altındaki beklenen dosyalarla aynı olması;
  açıklama, isim gibi verilerin HDL spec'i değiştirmemesi; adres haritası kuralları (kilitler, alt sistemler, crossbar gerekip gerekmediği, taşıma,
  çakışmalar, rastgele haritalar); araçlarda yapılan işlemlerin (register ekleme, adres yazma, taşıma…) beklenen HDL
  spec'i vermesi; araçlardaki Spec görünümleri, `--dump-spec` ve üretilen dosyaların birebir aynı olması.
- `tests/part2/` (HDL spec → Verilog): yalnızca `tests/data/hdl` altındaki HDL spec dosyalarından başlar: üretilen
  Verilog'un `tests/golden` altındaki kayıtlı dosyalarla aynı olması; `hdlspec` komutunun aynı dosyaları yazması;
  hatalı HDL spec'lerin reddedilmesi; IP testbench'lerinin iverilog'da geçmesi; her dosyanın derlenmesi; üç seviyeli
  bir alt sistem zincirinde (biri crossbar'sız, tek slave'li) yazma/okumaların doğru IP'ye ulaşması ve haritada
  olmayan adreslerin DECERR alması.

```
pip install pytest
python -m pytest                    # hepsi (iverilog yoksa simülasyon testleri atlanır)
python -m pytest tests/part2        # yalnızca spec → HDL
python -m pytest --update-golden    # üreticideki bilinçli bir değişiklikten sonra altın dosyaları yenile
```

`--update-golden` sonrası farkı git'te incele: üretilen HDL'deki her değişiklik orada görünür. GitHub'da her push
ve pull request'te aynı testler çalışır (`.github/workflows/tests.yml`: Ubuntu, Python 3.12, iverilog); sonuç
commit'in yanında görünür.

## Dosya düzeni

| Yer | İçerik |
|---|---|
| `studio.py` | Başlatıcı (`python studio.py`) |
| `axil_studio/` | Hub ve ortak arayüz parçaları (PySide6): `hub.py`, `ui.py`, `dialogs.py`, `theme.py`, `icons.py`, `project.py`; `history.py` (geri al / yinele), `errors.py` (hata yakalayıcı ve log) |
| `axil_studio/tools/` | Araçlar: `regmap.py`, `system_builder.py` (adres haritası `address_map.py` ve bağlantılar `interconnect.py` + `xbar_diagram.py` üzerine), `hdl_generator.py` (+ `hdl_editor.py`), `debug_bridge.py` (+ `debug_bridge_views.py`), `ip_library.py` |
| `axil_studio/interfaces/` | IP arayüzleri için Studio tarafı: arama (`__init__.py`), yerel servis, başlatıcı ve klasör ayarları (`host.py`) |
| `interfaces/` | IP arayüzü uygulamaları (Studio'nun dışında çalışır): Python istemcisi `sdk/axil_client.py`, komut sıralayıcı arayüzü `cmd_seq/` (UART arayüzü `ips/uart/interface`); protokol `interfaces/README.md` |
| `axil_studio/core/` | Arayüzden bağımsız çekirdek (Qt yok), aşağıda |
| `scripts/` | Komut satırı araçları: `i18n_check.py` (çeviri denetimi), `bump_version.py` |
| `hdl/` | `v2005/`: sentez için tüm RTL, `localparam`'sız Verilog-2005 (hexbus, wbuart32, axilxbar, skidbuffer, örnek sistem; bkz. `hdl/v2005/README.md`); slave şablonu `easyaxil.v`; `cmd_seq/`: programlanabilir komut sıralayıcı, assembler'ı ve doğrulama ortamı (formal, referans model, rastgele ve yönlendirilmiş testler; bkz. `hdl/cmd_seq/README.md`) |
| `ips/` | AXIL Studio ile gelen IP paketleri (`uart`, `axilgpio`): her biri `axil-ip.json`, kütüphane, `hdl/`, `generator/`, `interface/`, `docs/`, `examples/`, `tests/`; bkz. `ips/README.md` |
| `generators/` | Uygulamanın kendi HDL üreticisi (`hexbus_axil_top`) ve SDK'sı (`sdk/axil_gen.py`); bkz. `generators/README.md` |
| `examples/` | Örnek GPIO projesi ve config dosyaları; `cmd_seq/`: cmd_seq register haritası kütüphanesi ve komut sıralayıcılı örnek proje |
| `.githooks/` | Uygulama değişikliklerinde sürümü 0.0.1 artıran git hook'u (bkz. Sürümler) |
| `axil_studio/i18n/` | Çeviri altyapısı ve dil katalogları (`tr.json`) |
| `axil_studio/assets/` | Uygulama simgesi (`axil_studio.svg`; kurulum paketleri için `.png` ve `.ico`) |
| `tests/` | pytest testleri: `part1` (girdi → HDL spec), `part2` (HDL spec → Verilog), `data` (örnek girdiler ve beklenen HDL spec'ler), `golden` (beklenen Verilog) |
| `.github/workflows/` | GitHub Actions: her push'ta testler |

`axil_studio/core/`:

| Modül | İçerik |
|---|---|
| `model.py` | Proje / IP / register / bit alanı modeli, adres haritası örnekleri, JSON kaydetme |
| `addrmap.py` | Adres haritası: otomatik adresleme, pencereler, doğrulama, interconnect slave'leri |
| `library.py` | IP kütüphanesi dosyaları (`.axlib.json`) |
| `hexbus.py` | Hexbus protokol sürücüsü + `SIMULATOR` portu (GPIO0 @0x60000000, loopback UART0 @0x60001000) |
| `hdlspec.py` | HDL spec: Verilog'un tek girdisi; projeden / register haritasından çıkarma, doğrulama, Verilog üretimi (komut satırı: `python -m axil_studio.core.hdlspec`) |
| `axilgen.py` | AXI4-Lite wrapper üretici (komut satırı: `python -m axil_studio.core.axilgen`) |
| `axilpack.py` | Paketli AXI portu wrapper'ı (`_pk`, REQ/RSP) |
| `xbargen.py` | axilxbar wrapper üretici (isimli portlar) |
| `regmap_xlsx.py` | Kütük haritası Excel çıktısı |
| `numfmt.py` | Bit alanı veri tipleri ve gösterimleri |
| `portparse.py` | Verilog / SystemVerilog / VHDL port listesi çözümleyici (Port içe aktar) |
| `cmdseq.py` | Komut sıralayıcı alt sistem türü: cmd_seq register haritası, ayarlar, kurallar, instance şablonu |
| `cheader.py` | Adres haritasının C header'ı ve assembler include dosyası |

Hexbus notları: her işlem `A<adres|1>W<veri>\n` veya `A<adres|1>R\n` olarak gönderilir (adres artırma kapalı);
yanıtlar `A` adres, `K` yazma onayı, `R` okuma verisi, `E` AXI bus hatası, `Z` idle. Hexbus'ta FIFO yoktur;
her isteğin yanıtı beklenerek sıralı çalışılır.

## Donanım doğrulama (uart)

UART arayüzünün **Doğrulama** sekmesi (`ips/uart/interface/uart_validate.py`). Ayarlar sekmedeki alanlardır;
JSON olarak kaydedilip açılabilir (ör. `ips/uart/examples/bench_rs485_4w.json`). Hat ayarları (PHY_CTRL /
PHY_TIMING) testten önce yazılır, kartta o an yazılı olan değerler kullanılmaz; test bitince (durdurulsa da) kartın
register'ları eski hâline döner.

| Ayar | Anlamı |
|---|---|
| Hat adaptörü / loopback | UART hattındaki PC adaptörü (PC hattın karşı ucu olur) ya da adaptörsüz TX→RX bağlantısı |
| Hat tipi | `ttl`, `rs232` (DE 0), `rs422` (DE 1), `rs485-4w` (DE gönderirken), `rs485-2w` (DE gönderirken + half duplex, echo testleri), `rs485-2w-echo` |
| DE modu | Hat tipinin DE modunu ezer: düşük, yüksek, gönderirken |
| DE lead / tail | DE açılması → start biti; stop biti → DE kapanması (µs; tail istenirse 1 bit süresi) |
| Baud hızları, formatlar | Test matrisi; 5–6 bit için ör. `5N1, 5E1, 6O1, 6N2` |
| Test başına byte, enjeksiyonu atla, burst her formatta | Veri miktarı ve kapsam |
| DE lead / tail taraması | Normal testler yerine: son baud hızında, DE gönderirken açılırken hatasız çalışan en küçük lead/tail değerini bulur ve önerilen değeri (2× pay) DEF_TIMING olarak yazar. *Akıllı*: 8 uç byte ile değeri ikiye katlayarak aralığı bulur, ikiye bölerek daraltır, sonucu tam veriyle doğrular; *Doğrusal*: sabit listeyi her adımda tam veriyle dener |

Testler: register erişimi (WSTRB dahil), PHY_CTRL/TIMING, geçersiz ayar reddi, FIFO derinliği;
her baud × format için TX ve RX veri bütünlüğü; FIFO kapasitesinde kesintisiz burst alımı;
TX parity bitinin doğruluğu (5–7 bit formatlarda PC bir fazla data biti okur); parity hatası
(karşı parity), frame hatası (PC'de fazladan parity), break, overflow, TX_EN/RX_EN, DE zamanlaması
ve DE modları; `rs485-2w` ile echo bastırma.
