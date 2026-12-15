# AMBA AXI Doğrulama Standardı

| | |
|---|---|
| Kapsam | AXI4, AXI4-Lite ve AXI4-Stream arayüzü olan sentezlenebilir RTL: manager, subordinate, interconnect / crossbar, köprü (CDC, genişlik, protokol) ve register (CSR) blokları. Projeden bağımsızdır. |
| Birincil hedef | Altera (Intel) ve Microchip FPGA akışları; Verilog, SystemVerilog ve VHDL. Araç önerileri bu iki üreticinin akışına göre seçilmiştir (Bölüm 5). |
| İkincil hedef | AMD / Xilinx akışları ve ASIC. |
| Okuyucu | Öncelikle AXI RTL'si yazan, değiştiren ya da doğrulayan yapay zeka ajanları; ayrıca tasarım ve doğrulama mühendisleri. |
| Dil | Kurallarda **ZORUNLU**, **YASAK**, **ÖNERİLİR** anlamlarıyla kullanılır. |
| İlgili belge | `RESET_STANDARD.md` (reset yapısı; bu belgedeki reset kuralları onunla uyumludur). |

## Amaç ve temel kararlar

**Neden bu belge var.** AXI hatalarının çoğu yalnızca belirli bir sıra ya da geri basınç altında
ortaya çıkar: `AW` ile `W`'nin farklı clock'larda gelmesi, `READY` uzun süre düşükken payload'un
değişmesi, `VALID`'in `READY`'yi beklemesi (kilitlenme), aynı yazmanın iki kez etki etmesi.
Her şeyin aynı clock'ta geldiği ideal bir testbench bunları göstermez. Bu belge, bir AXI bloğunun
"doğrulandı" sayılması için gereken asgari işi tanımlar.

**Temel kararlar:**

1. **Protokolün tek kaynağı Arm spesifikasyonudur.** Kurallar Arm'ın AXI ve AXI4-Stream
   spesifikasyonlarından ve Arm'ın resmi protokol assertion kütüphanesinden alınır [ARM1][ARM2][ARM3].
   Araçlar (AMD, Altera, açık kaynak) bu kuralların uygulamasıdır, kaynağı değildir.
2. **Spesifikasyon sürümü sabittir.** AXI4 / AXI4-Lite kuralları IHI 0022 **Issue H.c**'den alınır.
   Arm, Issue J'de (2023) AXI3, AXI4 ve AXI4-Lite içeriğini spesifikasyondan çıkarıp yalnızca AXI5'i
   bırakmıştır; bu yüzden AXI4 doğrulamasında Issue J ve sonrası (K, L) kaynak olarak kullanılmaz
   [ARM1][ARM4].
3. **İki yöntem birlikte kullanılır: formal ve simülasyon.** Kontrol yolu (handshake, sayaç, FSM,
   skid buffer) için formal ispat, veri yolu ve uçtan uca veri bütünlüğü için skorbordlu rastgele
   simülasyon. Biri diğerinin yerini tutmaz (Bölüm 4).
4. **Açık kaynak araçlarla tamamlanabilir.** Birincil hedef FPGA akışları olduğu için her zorunlu
   adımın ücretsiz bir aracı vardır (Bölüm 5). Ticari araçlar aynı adımları hızlandırır, zorunlu
   değildir.
5. **Testbench'in kendisi de sınanır.** Bilinen hatalar tasarıma kasıtlı olarak eklenir ve
   doğrulamanın bunları yakaladığı gösterilir (AXV-26). Hiç hata bulmayan bir doğrulama ortamı, hata
   bulamayan bir ortam olabilir.
6. **Kaynaksız kural yok.** Protokol kuralları spesifikasyona, araç bilgileri üretici dokümanlarına
   dayanır. Spesifikasyonun açık bırakıp bu standardın seçtiği davranışlar "standart seçimi" diye
   işaretlenir.

## 0. Ajanlar için uygulama

1. Bir AXI arayüzü yazarken ya da değiştirirken Bölüm 2'deki protokol kurallarını uygula; arayüzün
   türüne (AXI4, AXI4-Lite, AXI4-Stream) ve bileşen rolüne (manager, subordinate, interconnect,
   köprü, CSR) göre Bölüm 3'teki doğrulama gereklerini çıkar.
2. Kural kimliğini (`AXV-xx`) değişiklik açıklamasında, assertion adında ya da test adında an.
3. Doğrulama araçlarını hedef üreticiye göre Bölüm 5'ten seç. Araç kurulu değilse bunu kullanıcıya
   bildir; aracı varmış gibi sonuç yazma.
4. Bir doğrulamayı "geçti" diye bildirmeden önce Bölüm 6'daki kapanış ölçütlerini kontrol et.
   Yalnızca ideal trafikle (`READY` hep 1, `AW` ile `W` aynı clock'ta) geçen bir test, geçti
   sayılmaz.
5. Formal ispat sınırlı derinlikteyse (BMC) bunu "ispat" diye değil, "N adıma kadar hata yok" diye
   bildir. Ne kadar parametre setinin denendiğini yaz.
6. Bir kurala uyulamıyorsa Bölüm 7'ye göre istisna yaz ve kullanıcıya bildir.

## 1. Terimler

- **Manager / Subordinate:** isteği başlatan / yanıtlayan taraf. Arm, IHI 0022 Issue H.b'de (Ocak
  2021) master / slave yerine bu adları kullanmaya başlamıştır [ARM1][ARM5]. AXI4-Stream'de karşılığı
  Transmitter / Receiver'dır [ARM5]. Kod ve sinyal adlarında eski adlar (`S_AXI_*`, `M_AXI_*`)
  kalabilir.
- **Transfer (handshake):** bir kanalda `VALID` ve `READY`'nin aynı yükselen clock kenarında 1
  görülmesi.
- **Payload:** kanalın `VALID` / `READY` dışındaki bütün sinyalleri (adres, veri, strobe, yanıt, ID,
  burst bilgisi, `LAST`, `USER`, stream niteleyicileri).
- **Outstanding:** isteği kabul edilmiş, yanıtı henüz verilmemiş işlem.
- **Geri basınç (backpressure):** alıcının `READY`'yi düşük tutması.
- **BMC / prove / cover:** formal doğrulamanın üç modu (Bölüm 4.1).

## 2. Protokol kuralları

Bu bölümdeki kurallar protokolün kendisidir; her biri bir assertion ya da checker ile denetlenir.
Arm'ın assertion adları (`AXI_ERRM_*`: manager hatası, `AXI_ERRS_*`: subordinate hatası,
`AXI_REC*`: öneri, `AXI_AUX*`: yardımcı) Arm DUI 0534'tedir [ARM3]; AMD'nin protokol checker'ı
aynı assertion'ların sentezlenebilir halidir [AMD1].

### 2.1 Bütün kanallar (AXI4, AXI4-Lite, AXI4-Stream)

**AXV-01 — Transfer yalnızca `VALID && READY` iken olur. ZORUNLU.**
Transfer, `VALID` ve `READY`'nin birlikte 1 olduğu yükselen clock kenarında gerçekleşir [ARM1][ARM2].

**AXV-02 — `VALID`, `READY`'ye bağlı olamaz. ZORUNLU.**
Kaynak, `VALID`'i yükseltmek için `READY`'yi bekleyemez; `VALID`'den `READY`'ye kombinasyonel ya da
sıralı bağımlılık olamaz. Alıcı ise `READY`'yi yükseltmek için `VALID`'i bekleyebilir [ARM1][ARM2].
*Gerekçe:* iki taraf birbirini beklerse kilitlenme olur.

**AXV-03 — `VALID` handshake'e kadar düşmez. ZORUNLU.**
Bir kez yükselen `VALID`, transfer olana kadar 1 kalır [ARM1][ARM2].

**AXV-04 — Payload handshake'e kadar sabittir. ZORUNLU.**
`VALID == 1 && READY == 0` olan her clock'ta kanalın bütün payload sinyalleri değişmez
[ARM1][ARM3].

**AXV-05 — Reset sırasında `VALID`'ler düşüktür. ZORUNLU.**
`ARESETn` düşükken manager `ARVALID`, `AWVALID`, `WVALID`'i; subordinate `RVALID`, `BVALID`'i
düşük sürer (AXI4-Stream'de `TVALID`). `VALID` en erken, `ARESETn`'in 1 görüldüğü yükselen kenardan
sonra 1 olabilir. `ARESETn` asenkron assert edilebilir, kalkışı `ACLK`'ye senkron olmalıdır [ARM1].
Reset sırasında `READY`'nin değeri tanımlı değildir. Bu kural `RESET_STANDARD.md` RST-21 ile aynıdır.

**AXV-06 — Bekleme süresi sınırlıdır. ÖNERİLİR.**
`VALID` yükseldikten sonra `READY` belirli bir üst sınır içinde gelir. Sınır tasarımın belgesinde
yazılır ve assertion'da kullanılır. Arm bunu öneri kuralı olarak verir (`AXI_RECS_*` /
`AXI_RECM_*`) [ARM3]. Formal araçlarda bu sınır, kilitlenmenin ispatlanabilmesi için gereklidir.

### 2.2 Kanallar arası bağımlılık (AXI4, AXI4-Lite)

**AXV-07 — Yazma kanallarının sırası serbesttir. ZORUNLU.**
Manager `AWVALID`'i `WVALID`'den önce, sonra ya da aynı clock'ta yükseltebilir; subordinate üç sırayı
da kabul eder. Subordinate `AWREADY`'yi ya da `WREADY`'yi yükseltmek için `AWVALID`'i, `WVALID`'i ya
da ikisini birden bekleyebilir. Manager ise `AWVALID` ya da `WVALID` için `AWREADY` ya da `WREADY`'yi
bekleyemez [ARM1].

**AXV-08 — Yazma yanıtı iki handshake'ten sonra gelir. ZORUNLU.**
Subordinate `BVALID`'i, hem `AW` handshake'i hem de son `W` handshake'i (AXI4'te `WLAST`'lı beat)
tamamlandıktan sonra yükseltir [ARM1].

**AXV-09 — Okuma yanıtı adres handshake'inden sonra gelir. ZORUNLU.**
Subordinate `RVALID`'i `AR` handshake'i tamamlandıktan sonra yükseltir [ARM1].

**AXV-10 — Okuma ve yazma birbirinden bağımsızdır. ZORUNLU.**
Okuma ve yazma kanalları arasında protokolün tanımladığı bir sıra yoktur. Bir okuma ile bir yazma
arasında sıra gerekiyorsa bunu manager sağlar (önceki işlemin yanıtını bekleyerek) [ARM1].

### 2.3 AXI4-Lite

**AXV-11 — AXI4-Lite kısıtları. ZORUNLU.**
- Veri yolu 32 ya da 64 bittir; her işlem tek beat'tir [ARM1].
- ID yoktur; bu yüzden bir arayüzdeki yazmalar kendi aralarında, okumalar kendi aralarında sırayla
  tamamlanır [ARM1].
- Exclusive erişim yoktur: `BRESP` / `RRESP` hiçbir zaman `EXOKAY` (`2'b01`) olmaz [ARM1].

**AXV-12 — Write strobe her bayt için uygulanır. ZORUNLU (standart seçimi).**
Subordinate `WSTRB`'nin her bitini ilgili bayta uygular. `WSTRB == 0` olan bir yazma normal
tamamlanır (`BVALID` gelir), hiçbir baytı değiştirmez ve yan etki üretmez. Spesifikasyon strobe'ları
yok sayan subordinate'e izin verir; bu standart en uyumlu davranış olarak strobe'un uygulanmasını
seçer, çünkü AXI4'ten AXI4-Lite'a dönüştüren köprüler kısmi ve sıfır strobe'lu yazma üretebilir
[ARM1].

### 2.4 AXI4 (full)

**AXV-13 — Burst kuralları. ZORUNLU.**
- Bir burst 4 KB adres sınırını geçemez.
- `AxBURST = 2'b11` ayrılmıştır, kullanılmaz.
- `INCR` en fazla 256 beat (`AxLEN` 0..255); `FIXED` en fazla 16 beat; `WRAP` yalnızca 2, 4, 8 ya
  da 16 beat ve başlangıç adresi transfer boyutuna hizalı.
- `2^AxSIZE`, veri yolu bayt genişliğinden büyük olamaz; dar ve hizasız transferlerde `WSTRB`
  yalnızca geçerli bayt şeritlerinde 1 olabilir.
- `W` beat sayısı `AWLEN + 1`, `R` beat sayısı `ARLEN + 1`'dir; `WLAST` / `RLAST` tam son beat'te 1
  olur [ARM1].

**AXV-14 — ID ve sıra. ZORUNLU.**
Aynı ID'li işlemlerin yanıtları istek sırasıyla döner; farklı ID'li işlemler sırasız dönebilir.
AXI4'te yazma verisi araya karıştırılamaz (`WID` yoktur; `W` verisi `AW` sırasını izler) [ARM1].

**AXV-15 — Exclusive erişim. ZORUNLU (exclusive destekleyen tasarımlarda).**
Toplam bayt sayısı 2'nin kuvvetidir ve en fazla 128 bayttır; adres toplam boyuta hizalıdır; burst
uzunluğu en fazla 16 beat'tir. `EXOKAY` yalnızca exclusive bir işleme dönülür [ARM1].

### 2.5 AXI4-Stream

**AXV-16 — Stream kuralları. ZORUNLU.**
- `TVALID && !TREADY` iken `TDATA`, `TSTRB`, `TKEEP`, `TLAST`, `TID`, `TDEST`, `TUSER` sabittir
  [ARM2][ARM3].
- `(TKEEP, TSTRB)` çiftleri: `(1,1)` veri baytı, `(1,0)` pozisyon baytı, `(0,0)` boş (null) bayt.
  `(0,1)` ayrılmış kombinasyondur, üretilmez [ARM2][INT3].
- Genişlik dönüştürücü ve anahtar (switch) blokları farklı `TID` ya da `TDEST` taşıyan transferleri
  aynı çıkış transferinde birleştirmez [ARM2].
- Tek beat'lik paket (ilk beat'te `TLAST`), bütün baytları boş transfer ve aralıksız arka arkaya
  paketler doğru işlenir (standart seçimi: doğrulamada bu durumlar ayrıca denenir).

## 3. Doğrulama gerekleri

### 3.1 Bütün bileşenler

**AXV-17 — Protokol checker her testte açıktır. ZORUNLU.**
Bölüm 2'nin kuralları her simülasyonda bağımsız bir protokol checker ya da assertion seti ile, formal
doğrulamada property seti ile denetlenir. Checker tasarımı yazanın elinden çıkmamış olmalıdır
(Bölüm 5'teki kütüphanelerden biri).

**AXV-18 — Her test dört geri basınç profiliyle koşar. ZORUNLU (standart seçimi).**
Alıcı tarafın her kanalında (`AWREADY`, `WREADY`, `BREADY`, `ARREADY`, `RREADY`, `TREADY`):
1. **P0 — geri basınç yok:** `READY` sürekli 1 (arka arkaya transfer, tam bant genişliği).
2. **P1 — `VALID`'den sonra:** `READY` ancak `VALID` görüldükten 0..N clock sonra yükselir. AXV-02
   ihlalini (kaynağın `READY`'yi beklemesini) bu profil yakalar.
3. **P2 — salınım / rastgele:** `READY` belirli ya da rastgele sürelerle 0 ve 1 arasında gidip gelir.
4. **P3 — uzun duraklama:** `READY` onlarca clock düşük kalır (kuyruk dolması, zaman aşımı, adalet).
Kaynak tarafında da `VALID` boşlukları (arka arkaya, rastgele aralıklı) aynı şekilde çeşitlendirilir.
*Gerekçe:* AMD AXI VIP'in `READY` üretim politikaları (`GEN_OSC` / `RAND_OSC`, `GEN_EVENTS` /
`RAND_EVENTS`, `GEN_AFTER_VALID_*`) aynı amaca hizmet eder [AMD2]; bu standart araçtan bağımsız dört
profil tanımlar.

**AXV-19 — Çalışma ortası reset denenir. ZORUNLU.**
Outstanding işlemler, yarım kalmış burst'ler ve geri basınç varken `ARESETn` uygulanır; reset
kalktıktan sonra blok temiz başlar ve ilk işlemler doğru tamamlanır. Reset yapısının kendisi
`RESET_STANDARD.md`'ye göre denetlenir.

### 3.2 Subordinate

**AXV-20 — Subordinate senaryoları. ZORUNLU.**
- `AW` önce (`W` 1..N clock sonra), `W` önce (`AW` 1..N clock sonra), ikisi aynı clock'ta.
- `BREADY = 0` ve `RREADY = 0` uzun süre tutulurken yeni isteklerin bekleyen yanıtı bozmaması.
- `WSTRB` desenleri: hepsi 0, tek bayt, kısmi, hepsi 1 (AXV-12).
- Aynı clock'ta aynı adrese okuma ve yazma.
- Tanımsız ya da hizasız ofsetlere erişim: belgelenmiş yanıt (`OKAY` ya da `SLVERR`), yan etki yok,
  kilitlenme yok.

### 3.3 Manager

**AXV-21 — Manager senaryoları. ZORUNLU.**
- Subordinate `READY = 0` tutarken manager'ın `VALID`'i yükseltmesi (özellikle resetten sonraki ilk
  işlem; P1 profili).
- Bütün kanallarda uzun `READY = 0` sürelerinde payload'un sabit kalması.
- `SLVERR` ve `DECERR` enjekte edilerek manager'ın hata yolunun (durum biti, kesme, yeniden deneme)
  çalışması.
- Azami outstanding sayısında kuyruk taşması ya da ID çakışması olmaması.

### 3.4 Interconnect / crossbar

**AXV-22 — Interconnect senaryoları. ZORUNLU.**
1. Bütün manager'lar aynı anda aynı subordinate'e okur ve yazar; veriler karışmaz.
2. Adalet: sürekli trafik üreten bir manager varken diğerleri sınırlı süre içinde hizmet alır.
3. Eşleşmeyen adres: doğru manager'a `DECERR` (`2'b11`) döner, sonraki işlemler bozulmaz.
4. Sınır adresleri: her pencerenin `base`, son geçerli adresi ve ilk dış adresi.
5. Subordinate'in `SLVERR` (`2'b10`) yanıtı bozulmadan doğru manager'a gider.
6. Geri basınç yalıtımı: manager 0 `BREADY` / `RREADY`'yi düşük tutarken manager 1 → subordinate 1
   trafiği akar.
7. Sıra: aynı manager'dan farklı hızdaki iki subordinate'e giden ardışık istekler AXI4-Lite'ta ya da
   aynı AXI4 ID'sinde istek sırasıyla döner.
8. AXI4'te ID genişletme: manager numarası ID'ye eklenir, yanıt doğru manager'a döner.
9. `AW` / `W` kayması altında hakemlik: manager 0 `AW`'yi verip `W`'yi geciktirirken manager 1'in
   erken `W`'si yanlış hedefe gitmez.
10. Bütün manager'larda eş zamanlı okuma ve yazma.
11. Çalışma ortası reset (AXV-19).
12. `VALID` / `READY` yollarında kombinasyonel döngü yoktur (statik analizle ve skid buffer / register
    slice yapısıyla gösterilir).

### 3.5 Köprüler

**AXV-23 — Köprü senaryoları. ZORUNLU (ilgili köprü türünde).**
- **Clock domain köprüsü:** eşit (faz kaymalı), hızlıdan yavaşa, yavaştan hızlıya ve tam sayı olmayan
  oranlarda (ör. 100 MHz ↔ 133,33 MHz) veri kaybı ya da tekrar yok; iki taraftaki reset
  `RESET_STANDARD.md`'ye göre ayrı senkronlanır.
- **Genişlik dönüştürücü:** daraltma (bir beat'in birden çok beat'e bölünmesi), genişletme (strobe ve
  `TKEEP` paketleme), hizasız başlangıç, 4 KB sınırı.
- **AXI4 → AXI4-Lite:** burst'ün tek beat'lik işlemlere bölünmesi, hata yanıtlarının birleştirilmesi
  (herhangi bir parça `SLVERR` ise sonuç `SLVERR`; standart seçimi), `EXOKAY` dönülmemesi.

### 3.6 Register (CSR) blokları

Register haritasından üretilen AXI4-Lite subordinate'ler iki eksende doğrulanır: protokol (AXV-17) ve
register anlamı. Protokol checker register mantığı hatalarını (yanlış bit dilimi, strobe maskesi,
`W1C` önceliği) yakalamaz.

**AXV-24 — Alan türüne göre davranış doğrulanır. ZORUNLU.**

| Alan türü | Doğrulanacak davranış | Köşe durumları |
|---|---|---|
| `RW` | Reset değeri; yazılan bitler strobe'a göre güncellenir; çıkışta ve geri okumada görünür. | Kısmi strobe, sıfır strobe; komşu ve ayrılmış bitlere taşma yok; aynı clock'ta okuma + yazma. |
| `RO` | Donanım değerini okutur; yazmalar değiştirmez, yan etki üretmez. | Tam strobe ile yazma denemesi; senkronlayıcılı girişlerde gecikme. |
| Sabit / ayrılmış | Sabit değer (ayrılmış bitlerde 0) döner; yazmalardan etkilenmez. | Kullanılmayan ofsetlerde belgelenmiş davranış. |
| Darbe (`WO` / pulse) | 1 yazılınca çıkışta tam bir clock 1; okumada 0. | İlgili bayt strobe ile maskeliyse darbe yok; geri basınç altında aynı yazma iki darbe üretmez. |
| `W1C` / `W1S` | Donanım olayı bayrağı kurar; yazılım 1 yazarak temizler (`W1C`) ya da kurar (`W1S`); 0 yazmak etkisizdir. | Donanım olayı ile yazılım temizliği aynı clock'ta: belgelenmiş öncelik (genellikle donanım kazanır, olay kaybolmaz) ispatlanır; kesme çıkışının maskeyle doğru birleşmesi. |
| Erişim strobe'ları (yazma / okuma darbesi) | Yalnızca hedef register'a geçerli handshake olduğunda tam bir clock. | Geri basınçla uzayan işlemde tek darbe; `AW` ve `W` farklı clock'ta gelince ikisi tamamlanınca tek darbe. |

Alan türü adları Accellera SystemRDL 2.0'ın erişim özelliklerine karşılık gelir [ACC1].

**AXV-25 — Parametre matrisi doğrulanır. ZORUNLU.**
Blok parametreleriyle davranışı değişiyorsa (skid buffer açık / kapalı, düşük güç modu, adres
genişliği, isteğe bağlı kanallar) doğrulama yalnızca varsayılan parametrelerle yapılmaz: her mod
formalde ve simülasyonda ayrı kapatılır. Adres çözümü yalnızca alt bitlere bakıyorsa üst bitlerin
davranışı (yansıma ya da `SLVERR`) belgelenir ve test edilir.

### 3.7 Testbench'in sınanması

**AXV-26 — Mutasyon testi. ZORUNLU.**
Tasarıma geçici olarak en az şu hatalar tek tek eklenir ve doğrulamanın her birini yakaladığı
gösterilir:
1. `READY == 0` iken `VALID`'i bir clock erken düşürmek → AXV-03 assertion'ı yakalar.
2. `BVALID`'i son `W` handshake'inden önce yükseltmek → AXV-08 assertion'ı yakalar.
3. `WSTRB`'nin bir bitinin uygulanmasını bozmak → skorbord yakalar.
4. Reset sırasında bir `VALID`'i 1 bırakmak → AXV-05 assertion'ı yakalar.
Yakalanmayan bir mutasyon, doğrulama ortamında eksik olduğunu gösterir; kapatılmadan iş bitmiş sayılmaz.

## 4. Yöntemler

### 4.1 Katmanlar

| Katman | Ne için | Neyi yakalar |
|---|---|---|
| Formal (BMC, prove, cover) | Kontrol yolu: handshake, sayaç, FSM, skid buffer, hakem, CSR mantığı | Simülasyonun denk gelmediği sıra ve köşe durumları; kilitlenme; outstanding sayacı taşması |
| Skorbordlu rastgele simülasyon | Veri yolu, derin FIFO / RAM, uzun burst, büyük interconnect, uçtan uca veri bütünlüğü | Veri kaybı, yanlış hedef, yanlış veri; formalin ölçeklenmediği yapılar |
| Statik analiz | Lint, kombinasyonel döngü, CDC / RDC, reset yapısı, X yayılımı | `VALID` / `READY` döngüleri, senkronsuz geçişler, sentez / simülasyon farkı |
| Kart üzerinde izleme | Gerçek trafik | Ortam farkı (clock, reset, gerçek gecikmeler); sentezlenebilir checker ile canlı ihlal tespiti |

### 4.2 Formal doğrulama

**Modlar.** BMC, `0..N` adımda ihlal arar; `N`'nin ötesini ispatlamaz. Prove (k-indüksiyon ya da
PDR) bütün zamanlar için ispatlar; k-indüksiyon için tasarımın iç durumunu property sayaçlarına
bağlayan invariant'lar gerekir (ör. FIFO doluluğu = outstanding sayısı). Cover, her temel senaryonun
(yazma, okuma, geri basınç, `DECERR`, eş zamanlı hakemlik) erişilebilir olduğunu gösterir; hatalı bir
`assume` tasarımı kilitleyip ispatı boşuna geçirmesin diye her zaman çalıştırılır.

**Asenkron resetli tasarımlar.** `RESET_STANDARD.md`'ye uyan tasarımlarda (asenkron assert, senkron
deassert, RTL'de ilk değer yok):
- Property setinin asenkron reset modu açılır. ZipCPU `wb2axip` property'lerinde bu
  `F_OPT_ASYNC_RESET` parametresidir: reset assertion'ları aynı clock'ta da uygulanır, kararlılık
  property'leri reset sırasında askıya alınır [ZIP1][ZIP2].
- RTL'de ilk değer olmadığı için property setinin ilk değere dayanan varsayımları kapatılır
  (`wb2axip`'te `F_OPT_INITIAL = 0`) ve başlangıçta reset varsayılır. Böylece reseti unutulmuş bir
  kontrol register'ı çözücü tarafından serbest değerle başlatılır ve property'yi bozuyorsa yakalanır
  [ZIP1].
- Reset köprüsü ayrı doğrulanır (çok clock'lu modelde, resetin clock kenarları arasında düşmesi ve
  senkron kalkması). AXI blokları ise reseti zaten senkron kalkan bir giriş olarak alır; bu bloklarda
  asenkron flip-flop'ları senkron modele indirmek (SymbiYosys `async2sync`) ispatı hızlandırır [YOS1].
- Yalnızca doğrulama yardımcı register'larında (ör. `f_past_valid`) ilk değer bulunabilir; bunlar
  `FORMAL` koruması altındadır.

**VHDL tasarımlar.** Açık kaynak akışta VHDL tasarım GHDL'nin Yosys eklentisiyle okunur; Verilog
property modülleri tasarımı saran bir Verilog modülünde bağlanır [YOS1][GHDL1].

**SVA desteği.** Açık kaynak Yosys / SymbiYosys immediate assertion'ları (`assert`, `assume`,
`cover`, `$past`) destekler; dizi ve zamansal operatörlü concurrent SVA için Verific ön ucu (YosysHQ
Tabby CAD Suite) gerekir [YOS1][YOS2]. `wb2axip` property'leri immediate assertion stilindedir ve açık
kaynak akışta çalışır. Arm'ın concurrent SVA kütüphanesini [ARM3] formal çalıştırmak için ticari bir
formal araç gerekir.

### 4.3 Simülasyon

- Skorbord, her işlemin beklenen sonucunu bağımsız bir referans modelden alır; tasarımın kendi
  çıktısından türetmez.
- Rastgele trafik AXV-18'deki profilleri, AXV-20..25'teki senaryoları ve parametre matrisini kapsar.
- 4-state simülatör (`X` / `U` gösteren) en az bir koşuda kullanılır: 2-state simülatörler eksik
  reseti gizler.
- UVM akışında register katmanının yerleşik dizileri (reset değeri, bit bash, erişim) AXV-24'ün bir
  kısmını otomatikleştirir; `W1C` yarışı, darbe ve strobe tek-darbe kuralları ayrıca test edilir
  [IEEE1].

## 5. Araçlar

### 5.1 Altera (Intel) akışı

| Araç | Ne sağlar | Not | Kaynak |
|---|---|---|---|
| Altera AXI4 Bus Functional Model'leri | AXI4 memory-mapped manager / subordinate ve AXI4-Stream BFM'leri; protokol denetimi için assertion'lar. IP Catalog ya da Platform Designer'dan üretilir. | Quartus Prime Pro dokümanında desteklenen simülatörler listelenir. | [INT1][INT3] |
| Siemens EDA Verification IP (Intel FPGA Edition) | AXI3 / AXI4 BFM'leri | Lisans dosyası gerekir; yeni sürümlerde AXI3 BFM desteği kaldırılmıştır. | [INT2] |
| Questa (Intel FPGA Edition) | Simülatör | Quartus ile dağıtılır. | — |
| Signal Tap | Kart üzerinde sinyal izleme | Sentezlenebilir bir protokol checker ile birlikte kullanılabilir. | — |

### 5.2 Microchip akışı

| Araç | Ne sağlar | Not | Kaynak |
|---|---|---|---|
| Libero BFM'leri | Bazı sert bloklar (ör. FIC, PCIe) için Libero'nun ürettiği BFM komut dosyaları | Genel amaçlı bir AXI protokol checker'ı değildir. | [MCH1][MCH2] |
| CoreAXI4Interconnect | AXI4 interconnect IP'si; Libero lisansıyla ücretsiz | Bu IP'yi kullanan sistemlerde AXV-22 senaryoları yine koşulur. | [MCH3] |
| SmartDebug / Identify | Kart üzerinde izleme | — | — |

Microchip'in genel amaçlı bir AXI protokol checker'ı ya da VIP'i bu belgenin taramasında
bulunamamıştır. Microchip akışında protokol denetimi Bölüm 5.3'teki bağımsız araçlarla yapılır.

### 5.3 Üreticiden bağımsız araçlar (iki akışta da kullanılır)

| Araç | Tür | Lisans | Tasarım dili | AXI kapsamı | Kaynak |
|---|---|---|---|---|---|
| SymbiYosys + ZipCPU `wb2axip` property'leri (`faxil_slave`, `faxil_master`, `faxil_register`, `faxi_slave`, `faxi_master`) | Formal | SymbiYosys ISC; `wb2axip` Apache-2.0 | Verilog; VHDL GHDL-Yosys ile | AXI4, AXI4-Lite, AXI4-Stream | [YOS1][ZIP1][ZIP2] |
| cocotb + `cocotbext-axi` | Python ile simülasyon, BFM, skorbord | cocotb BSD; `cocotbext-axi` MIT | Verilog, SystemVerilog, VHDL (simülatöre göre) | AXI4, AXI4-Lite, AXI4-Stream | [OSS1][OSS2] |
| OSVVM | VHDL doğrulama kütüphanesi ve AXI bileşenleri | Apache-2.0 | VHDL | AXI4, AXI4-Lite, AXI4-Stream | [OSS3] |
| UVVM (Bitvis VIP) | VHDL doğrulama çerçevesi ve AXI VIP | Apache-2.0 | VHDL | AXI4, AXI4-Lite, AXI4-Stream | [OSS4] |
| GHDL, Icarus Verilog, Verilator | Simülatör | GPL / LGPL | VHDL; Verilog; Verilog / SystemVerilog | — | — |

Verilator 2-state'tir; eksik reseti görmek için 4-state bir simülatörle (GHDL, Icarus, Questa)
tamamlanır (Bölüm 4.3).

### 5.4 İkincil hedef ve ticari araçlar

- **AMD / Xilinx:** AXI Protocol Checker (PG101), Arm assertion'larının sentezlenebilir halidir;
  simülasyonda ve kartta çalışır [AMD1]. AXI VIP (PG267) ve AXI4-Stream VIP (PG277) SystemVerilog
  VIP'leridir; `READY` üretim politikaları içerir [AMD2][AMD3]. AMD IP'leri Vivado ile gelir;
  AMD cihazı olmayan hedeflerde kullanım koşulları lisanstan kontrol edilir.
- **Ticari formal ve VIP:** Cadence Jasper (AMBA ABVIP), Synopsys VC Formal ve VC VIP, Siemens Questa
  Formal ve QVIP, YosysHQ Tabby CAD Suite (Verific ile SVA ve VHDL), Aldec Riviera-PRO. Bu araçlar
  Arm'ın concurrent SVA kütüphanesini doğrudan kullanabilir; Bölüm 3'ün gereklerini değiştirmezler.

### 5.5 Proje profiline göre seçim

| Profil | Formal | Simülasyon ve skorbord | Bağımsız protokol denetimi |
|---|---|---|---|
| Altera, açık kaynak ağırlıklı | SymbiYosys + `wb2axip` | cocotb + `cocotbext-axi` ya da Altera AXI4 BFM | Altera BFM assertion'ları ya da `wb2axip` |
| Microchip, VHDL | SymbiYosys + GHDL-Yosys + `wb2axip` | OSVVM ya da UVVM (GHDL / Questa) | OSVVM / UVVM checker'ları |
| Ticari imza (signoff) | Jasper / VC Formal / Questa Formal + AMBA formal VIP | UVM + ticari VIP | kod + fonksiyonel + formal kapsam, mutasyon |

## 6. Kapanış ölçütleri

Bir AXI bloğu ancak şunların hepsi raporlandığında "doğrulandı" sayılır:

- [ ] Protokol checker her testte açık, sıfır ihlal (AXV-17).
- [ ] Her test P0..P3 geri basınç profilleriyle koştu (AXV-18).
- [ ] Bileşen rolünün senaryoları (AXV-20..23), CSR alan türleri (AXV-24) ve parametre matrisi
      (AXV-25) kapsandı.
- [ ] Çalışma ortası reset denendi (AXV-19).
- [ ] Mutasyonların hepsi yakalandı (AXV-26).
- [ ] Formal: sıfır ihlal; bütün cover noktalarına ulaşıldı; prove ile ispat ya da BMC derinliği
      açıkça yazıldı.
- [ ] Fonksiyonel kapsam: kanal sırası (`AW` önce, `W` önce, aynı clock), strobe desenleri, yanıt
      türleri (`OKAY`, `SLVERR`, `DECERR`; AXI4'te `EXOKAY`), AXI4'te burst türleri, uzunluklar,
      boyutlar, hizalı / hizasız ve 4 KB sınırına dayanan burst'ler; interconnect'te
      manager × subordinate × okuma / yazma × geri basınç profili çaprazı.
- [ ] Kod kapsamı (satır, dal, koşul, FSM) raporlandı; erişilemeyen kod için formal kanıt ya da
      gerekçe yazıldı.
- [ ] Hangi parametre setlerinin doğrulandığı ve hangi araç sürümlerinin kullanıldığı yazıldı.

## 7. İstisnalar

Bir kurala uyulamıyorsa istisna doğrulama raporunda ve değişiklik açıklamasında yazılır: kural
kimliği, neden (araç eksikliği, durum uzayı büyüklüğü, üçüncü parti IP), kapsam, riskin nasıl
kapatıldığı. Tipik istisnalar: formalde ölçeklenmeyen büyük interconnect'ler (simülasyonla kapatılır,
kontrol yolu alt blokları formalde kalır); kaynak kodu olmayan üçüncü parti IP (yalnızca arayüzde
checker ile kara kutu doğrulama).

## 8. Kaynaklar

Bağlantılar üreticinin çevrimiçi dokümantasyonuna gider; sürüm numaraları değişebilir, aynı başlık
güncel sürümde aranmalıdır.

**Arm**
- [ARM1] AMBA AXI and ACE Protocol Specification, ARM IHI 0022, Issue H.c (AXI3, AXI4, AXI4-Lite).
  https://developer.arm.com/documentation/ihi0022/hc
  (PDF, Issue H: https://developer.arm.com/-/media/Arm%20Developer%20Community/PDF/IHI0022H_amba_axi_protocol_spec.pdf)
- [ARM2] AMBA 4 AXI4-Stream Protocol Specification, ARM IHI 0051.
  https://developer.arm.com/documentation/ihi0051/latest
- [ARM3] AMBA 4 AXI4, AXI4-Lite, and AXI4-Stream Protocol Assertions User Guide, ARM DUI 0534B.
  https://developer.arm.com/documentation/dui0534/latest
- [ARM4] Arm — *Updates to AMBA AXI and CHI specifications* (Issue J'de AXI3 / AXI4 / AXI4-Lite
  içeriğinin çıkarılması).
  https://developer.arm.com/community/arm-community-blogs/b/architectures-and-processors-blog/posts/updates-to-amba-axi-and-chi-specifications
- [ARM5] Arm — *AMBA Inclusive Terminology* (protokole göre yeni adlar).
  https://documentation-service.arm.com/static/6593f499b52744113be625aa

**Altera (Intel)**
- [INT1] Altera AXI4 Bus Functional Model User Guides (Quartus Prime Pro).
  https://www.intel.com/content/www/us/en/docs/programmable/838773/25-1/axi4-memory-mapped-bfm-overview.html
  https://www.intel.com/content/www/us/en/docs/programmable/838773/25-1/protocol-checking-assertions.html
- [INT2] Mentor VIP Intel FPGA Edition: AMBA AXI3 and AXI4 User Guide; AXI Verification IP Suite lisansı.
  https://www.intel.com/content/www/us/en/content-details/820953/mentor-vip-intel-fpga-edition-amba-axi3-and-axi4-user-guide.html
  https://intel.com/content/www/us/en/docs/programmable/683472/24-2/axi-verification-ip-suite-license-intel.html
- [INT3] Altera AXI4 BFM — AXI4-Stream bayt türleri (`TKEEP` / `TSTRB` kodlaması).
  https://www.intel.com/content/www/us/en/docs/programmable/838773/25-1/data-members-in-axi4streambytesdataerror.html

**Microchip**
- [MCH1] SmartFusion2 / IGLOO2 — *FIC Interface* (Libero'nun ürettiği BFM dosyaları).
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-ED03BEDA-8293-49B8-8436-8C836C5AD7DD.html
- [MCH2] Microchip — *Bus Functional Model*.
  https://onlinedocs.microchip.com/oxy/GUID-E54C85EF-C33B-4E1E-A006-276B04B0FF9B-en-US-12/GUID-7F41677A-DD44-46BB-85D8-5993C399A22F.html
- [MCH3] CoreAXI4Interconnect.
  https://microchip.com/en-us/products/fpgas-and-plds/ip-core-tools/coreaxi4interconnect

**AMD / Xilinx**
- [AMD1] AXI Protocol Checker LogiCORE IP Product Guide (PG101).
  https://docs.amd.com/r/en-US/pg101-axi-protocol-checker/Product-Specification
- [AMD2] AXI Verification IP Product Guide (PG267) — *READY Generation*.
  https://docs.amd.com/r/en-US/pg267-axi-vip/READY-Generation
- [AMD3] AXI4-Stream Verification IP Product Guide (PG277).
  https://docs.amd.com/r/en-US/pg277-axi4stream-vip

**Açık kaynak**
- [YOS1] YosysHQ SymbiYosys dokümantasyonu — *Formal extensions to Verilog*.
  https://yosyshq.readthedocs.io/projects/sby/en/latest/verilog.html
- [YOS2] YosysHQ SymbiYosys — *SystemVerilog, VHDL, SVA* (Verific ön ucu).
  https://yosyshq.readthedocs.io/projects/sby/en/latest/verific.html
- [GHDL1] GHDL Yosys eklentisi. https://github.com/ghdl/ghdl-yosys-plugin
- [ZIP1] ZipCPU `wb2axip` — formal property'ler (`bench/formal/faxil_slave.v` ve diğerleri).
  https://github.com/ZipCPU/wb2axip
- [ZIP2] ZipCPU — *Formally verifying an AXI-lite interconnect* (`F_OPT_ASYNC_RESET` kullanımı) ve
  *Building a custom yet functional AXI-lite slave*.
  https://zipcpu.com/formal/2020/10/17/friday.html
  https://zipcpu.com/blog/2019/01/12/demoaxilite.html
- [OSS1] cocotb. https://www.cocotb.org
- [OSS2] `cocotbext-axi`. https://github.com/alexforencich/cocotbext-axi
- [OSS3] OSVVM AXI4 doğrulama bileşenleri. https://github.com/OSVVM/AXI4
- [OSS4] UVVM. https://github.com/UVVM/UVVM

**Diğer**
- [ACC1] Accellera — SystemRDL 2.0 Register Description Language.
  https://www.accellera.org/downloads/standards/systemrdl
- [IEEE1] IEEE Std 1800.2-2020 — Universal Verification Methodology (UVM) Language Reference Manual
  (register katmanı ve yerleşik register test dizileri).
  https://standards.ieee.org/standard/1800_2-2020.html
