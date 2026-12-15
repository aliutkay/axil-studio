# AMBA AXI Arayüzleri İçin Endüstri Standardı Doğrulama Rehberi

> **Kapsam:** AMBA **AXI4 (Full)**, **AXI4-Lite** ve **AXI4-Stream** arayüzlerine sahip tüm FPGA ve ASIC tasarımları (**Manager/Master**, **Subordinate/Slave**, **Interconnect/Crossbar** ve **Köprüler**).  
> **Hedef Kitle:** RTL tasarım mühendisleri, doğrulama (DV) mühendisleri ve otomatik doğrulama altyapısı kuran ekipler / yapay zeka ajanları.  
> **Proje Bağımsızlık:** Bu belge tek bir depoya bağlı olmayan genel amaçlı bir mühendislik standardı olarak hazırlanmıştır; Verilog, SystemVerilog ve VHDL tabanlı her akışta doğrudan uygulanabilir.

---

## 1. Standartlar ve Güncel Terminoloji

AXI ailesi doğrulamasında referans alınan birincil uluslararası spesifikasyonlar şunlardır:

| Standart / Doküman | Kapsam | Kritik Not |
| :--- | :--- | :--- |
| **ARM IHI 0022** (*AMBA AXI and ACE Protocol Specification*) | AXI3, AXI4, AXI4-Lite, AXI5 | *Issue H* ve sonrası `Master → Manager`, `Slave → Subordinate` terminolojisini benimser. *Issue L* itibarıyla eski AXI3/AXI4/AXI4-Lite bölümleri ayrıştırıldığından AXI4/AXI4-Lite doğrulamasında **IHI 0022E / H** (veya ilgili AXI4 bölümü) esas alınmalıdır. |
| **ARM IHI 0051** (*AMBA 4 AXI4-Stream Protocol Specification*) | AXI4-Stream (`TVALID`/`TREADY`) | Paketli/akış veri yolları, `TKEEP`/`TSTRB` bayt niteleyicileri, `TLAST`, `TID`, `TDEST`. |
| **ARM DUI 0534** (*AMBA 4 AXI4, AXI4-Lite, and AXI4-Stream Protocol Assertions User Guide*) | Resmi SVA protokol kontrolleri | Tüm endüstriyel Protocol Checker'ların (`ERRM_*`, `ERRS_*`, `RECM_*`, `RECS_*`, `AUX_*`) temelini oluşturur. |
| **IEEE 1800.2-2020** (*Universal Verification Methodology — UVM*) | SystemVerilog tabanlı simülasyon doğrulaması | Active/Passive Agent, Sequencer, Driver, Monitor, Scoreboard ve Coverage-Driven Verification (CDV). |
| **IEEE 1076 / OSVVM & UVVM** | VHDL tabanlı doğrulama standartları | Özellikle FPGA, savunma ve uzay (ESA / DO-254) projelerinde saf VHDL VIP, Scoreboard ve Coverage. |

---

## 2. Sektör Standardı 4 Katmanlı Doğrulama Mimarisi

Tek başına elle yazılmış yönlendirilmiş (directed) testbench'ler AXI arayüzlerindeki en tehlikeli hataları (deadlock, `AW`/`W` faz kayması, geri basınç altında veri kaybı, kombinasyonel döngü, nadir arbitraj çakışmaları) yakalayamaz. Endüstride kabul gören doğrulama piramidi **4 tamamlayıcı katmandan** oluşur:

```
                      ┌───────────────────────────────────────┐
                      │  Katman 4: Donanım / HIL Doğrulaması  │  On-chip Protocol Checker, ILA /
                      │  (On-Chip Monitor + Fault Injection)  │  SignalTap / SmartDebug, Mutasyon
                      ├───────────────────────────────────────┤
                      │  Katman 3: Statik & Yapısal Analiz    │  Lint, Combinational Loop, CDC/RDC,
                      │  (Lint, CDC, X-Prop, Reset Analizi)   │  4-State X/U Sızıntı Kontrolü
                      ├───────────────────────────────────────┤
                      │  Katman 2: Kısıtlı Rastgele (CDV)     │  Constrained-Random + Pasif Protocol
                      │  Simülasyon + Scoreboard + Coverage   │  Checker + Altın Referans Modeli
                      ├───────────────────────────────────────┤
                      │  Katman 1: Biçimsel Doğrulama         │  BMC + k-Induction/PDR + Cover
                      │  (Formal Verification — Protokol &    │  (Tüm durum uzayında matematiksel
                      │   Deadlock / Outstanding İspatı)      │   protokol ve kilitlenmeme ispatı)
                      └───────────────────────────────────────┘
```

### Katmanların Rol Dağılımı
1. **Formal Verification (Katman 1):** Durum uzayı küçük/orta olan **kontrol yolları, handshake FSM'leri, skid buffer'lar, arbitraj ve protokol uyumluluğu** için benzersizdir. Simülasyonun milyarlarca cycle'da bile ulaşamayabileceği köşe durumlarını saniyeler içinde matematiksel olarak bulur veya yokluğunu ispatlar.
2. **Constrained-Random Simülasyon + Scoreboard (Katman 2):** Geniş `N×M` interconnect matrisleri, derin FIFO/RAM veri yolları, uzun burst trafiği ve **uçtan uca veri bütünlüğü (end-to-end data integrity)** için zorunludur (formal bu ölçekte durum patlamasına uğrar).
3. **Statik Analiz (Katman 3):** `VALID`/`READY` yollarındaki kombinasyonel döngüleri, clock/reset domain geçiş hatalarını (CDC/RDC) ve sentez/simülasyon uyumsuzluklarını (2-state vs 4-state `X` maskeleme) erken safhada yakalar.
4. **Donanım & Mutasyon Doğrulaması (Katman 4):** Sentezlenebilir AXI Protocol Checker ile gerçek kart üzerinde canlı izleme sağlar; **mutasyon testi (kasıtlı hata enjeksiyonu)** ile testbench'in gerçekten hata yakalayabildiğini kanıtlar.

---

## 3. AMBA Protokol Kuralları ve Zorunlu Assertion Matrisi

Aşağıdaki kurallar **ARM IHI 0022**, **ARM IHI 0051**, **ARM DUI 0534** ve bunların sentezlenebilir uygulaması olan **AMD PG101 / PG267** protokol kontrol setinden derlenmiştir.

> **Assertion İsimlendirme Kuralı (ARM DUI 0534 / PG101 / PG267):**
> * `ERRM_*`: **Manager (Master)** tarafının ihlal ettiği zorunlu kural (Hata).
> * `ERRS_*`: **Subordinate (Slave)** tarafının ihlal ettiği zorunlu kural (Hata).
> * `RECM_*` / `RECS_*`: Tavsiye edilen sınır (ör. `MAXWAITS` zaman aşımı — liveness/deadlock uyarısı).
> * `AUX_*`: Doğrulama monitörünün iç takip (CAM/FIFO derinliği, genişlik) kontrolleri.

### 3.1. Evrensel Handshake ve Reset Kuralları (AXI4, AXI4-Lite ve AXI4-Stream)

| Kural Sınıfı | Resmi Kontrol Adı (Örnek) | Normatif Kural |
| :--- | :--- | :--- |
| **Transfer Koşulu** | Tüm kanallar (`AW`,`W`,`B`,`AR`,`R`,`T`) | Transfer yalnızca saat yükselen kenarında **`VALID == 1 && READY == 1`** olduğunda gerçekleşir. |
| **Deadlock Yasağı (Asimetri)** | ARM IHI 0022 §A3.3.1 / IHI 0051 | Kaynak **`VALID` sinyalini asla alıcının `READY` sinyaline bağlayamaz.** Alıcı `READY`'yi `VALID`'e bağlayabilir; tersi yasaktır. |
| **VALID Kararlılığı** | `AXI_ERRM_AWVALID_STABLE`, `AXI_ERRS_BVALID_STABLE` vb. | Bir kez yükseltilen `VALID`, karşı taraf `READY == 1` verip handshake tamamlanana kadar **düşürülemez**. |
| **Payload Kararlılığı** | `AXI_ERRM_AWADDR_STABLE`, `AXI_ERRM_WDATA_STABLE`, `AXI_ERRS_RDATA_STABLE` vb. | `VALID == 1 && READY == 0` olduğu tüm cycle'larda kanalın tüm bilgi sinyalleri (`ADDR`, `PROT`, `DATA`, `STRB`, `RESP`, `ID`, `LEN`, `SIZE`, `BURST`, `LAST`, `KEEP`, `USER`) **değişmeden sabit** tutulmalıdır. |
| **Reset Sözleşmesi** | `AXI_ERRM_*VALID_RESET`, `AXI_ERRS_*VALID_RESET` | `ARESETn` düşükken ve `ARESETn` yükseldikten sonraki ilk saat kenarında tüm `*VALID` çıkışları **`0`** olmalıdır. *(Not: AMBA `ARESETn`'in asenkron assert, senkron deassert edilmesine izin verir; `*READY` sinyalleri reset sırasında herhangi bir değerde olabilir.)* |
| **Bekleme Sınırı (Liveness)** | `AXI_RECS_AWREADY_MAX_WAIT`, `AXI_RECM_BREADY_MAX_WAIT` vb. | `VALID == 1` olduktan sonra makul bir `MAXWAITS` üst sınırı içinde `READY == 1` gelmelidir (kilitlenme tespiti). |

### 3.2. Kanallar Arası Bağımlılık Kuralları (ARM IHI 0022 §A3.3.1)

* **Yazma Kanalları (`AW`, `W`, `B`):**
  * Manager `AWVALID`'i `WVALID`'den önce, sonra veya aynı cycle'da yükseltebilir — Subordinate **her üç sırayı da** kabul etmek zorundadır.
  * Subordinate `BVALID`'i **hem `AW` handshake'i hem de son `W` (`WLAST`, AXI4-Lite'ta tek `W`) handshake'i tamamlanmadan** yükseltemez (`AXI_ERRS_BRESP_AW`, `AXI_ERRS_BRESP_WLAST`).
  * Subordinate `AWREADY`'yi `WVALID`'e veya `WREADY`'yi `AWVALID`'e bağlayabilir; ancak Manager `AWVALID`'i `WREADY`'ye, `WVALID`'i `AWREADY`'ye **bağlayamaz** (çapraz deadlock riski).
* **Okuma Kanalları (`AR`, `R`):**
  * Subordinate `RVALID`'i ilgili **`AR` handshake'i tamamlanmadan** yükseltemez (`AXI_ERRS_RID`).
  * Okuma (`AR`/`R`) ve yazma (`AW`/`W`/`B`) kanalları tamamen bağımsızdır; bus düzeyinde okuma-yazma arasında otomatik sıralama garantisi yoktur.

### 3.3. Protokol Varyantına Özel Kritik Kontroller

#### A. AXI4-Lite Özel Kuralları
| Kontrol | Açıklama |
| :--- | :--- |
| `AXI4LITE_AUXM_DATA_WIDTH` | Veri yolu genişliği standart gereği yalnızca **32 veya 64 bit** olabilir. |
| `AXI4LITE_ERRS_BRESP_EXOKAY` / `RRESP_EXOKAY` | AXI4-Lite exclusive erişim desteklemez; `BRESP` ve `RRESP` **asla `EXOKAY` (`2'b01`)** dönemez. |
| `AXI_ERRM_WSTRB` | Her yazmada 1 beat (burst yok); `WSTRB = 0` (hiçbir bayta yazmayan geçerli işlem) dahil tüm maskeler desteklenmeli ve kilitlenmemelidir. |
| Sıralama (Ordering) | AXI4-Lite'ta ID sinyali yoktur; bu nedenle bir manager'ın tüm outstanding yazmaları kendi içinde **in-order**, tüm okumaları kendi içinde **in-order** tamamlanmalıdır. |

#### B. AXI4 (Full) Özel Kuralları
| Kontrol | Açıklama |
| :--- | :--- |
| **4 KB Sınırı** (`AXI_ERRM_*ADDR_BOUNDARY`) | Hiçbir burst transferi **4 KB (0x1000) adres sınırını** aşamaz. |
| **Burst Tipleri & Uzunluk** (`*BURST`, `*LEN_FIXED`, `*LEN_WRAP`, `*ADDR_WRAP_ALIGN`) | `AxBURST = 2'b11` yasaktır. `FIXED` ≤ 16 beat; `WRAP` yalnızca **2, 4, 8, 16 beat** ve transfer boyutuna hizalı adres; `INCR` ≤ 256 beat (`AxLEN = 0..255`). |
| **Transfer Boyutu & Narrow/Unaligned** (`*SIZE`, `WSTRB`) | $2^{\text{AxSIZE}} \le \text{DATA\_WIDTH}/8$. Hizasız başlangıç adresi ve dar (narrow) transferlerde `WSTRB` yalnızca geçerli bayt şeritlerinde `1` olabilir. |
| **Beat Sayımı & `LAST`** (`WDATA_NUM`, `RDATA_NUM`) | `W` beat sayısı `AWLEN + 1` ile, `R` beat sayısı `ARLEN + 1` ile birebir eşleşmeli; `WLAST`/`RLAST` tam son beat'te `1` olmalıdır. |
| **ID & Sıralama (ARM IHI 0022 §A5)** | Aynı `AxID`'li işlemler **in-order**, farklı `AxID`'li işlemler **out-of-order** dönebilir. AXI4'te write data interleaving kaldırılmıştır (`W` verisi `AW` sırasını takip eder; `WID` yoktur). |
| **Exclusive Erişim** (`EXCL_ALIGN`, `EXCL_LEN`, `EXCL_MAX`) | Toplam bayt sayısı 2'nin kuvveti (1..128 bayt), adres toplam boyuta hizalı, uzunluk ≤ 16 beat; `EXOKAY` yalnızca exclusive işleme dönülebilir. |

#### C. AXI4-Stream (ARM IHI 0051) Özel Kuralları
| Kontrol | Açıklama |
| :--- | :--- |
| **`TKEEP` / `TSTRB` Kuralı** | **`TKEEP[i] == 0` iken `TSTRB[i] == 1` KESİNLİKLE YASAKTIR.** `(TKEEP, TSTRB)` = `(1,1)` veri baytı, `(1,0)` pozisyon baytı, `(0,0)` null bayttır. |
| **Paket Bütünlüğü (`TLAST`)** | `TLAST` paket sonunu işaretler; `TVALID && !TREADY` iken `TLAST`, `TDATA`, `TKEEP`, `TSTRB`, `TID`, `TDEST`, `TUSER` sabit kalmalıdır. |
| **Akış İzolasyonu (`TID`/`TDEST`)** | Genişlik dönüştürücü (width converter) veya switch blokları **farklı `TID` veya `TDEST`** taşıyan beat'leri aynı çıkış kelimesinde birleştiremez. |
| **Sıfır-Veri / Kısa Paketler** | Tek beat'lik paket (`TLAST=1` ilk beat'te), tüm `TKEEP=0` (null beat) ve arka arkaya boşluksuz paketler doğru işlenmelidir. |

---

## 4. Bileşen Tipine Göre Doğrulama Planı ve Köşe Durumu Kontrol Listesi

### 4.1. Manager (Master) Doğrulaması
* Subordinate **`READY=0` tutarken** (özellikle reset sonrası ilk işlemde) Manager'ın `VALID` yükseltebildiği doğrulanır (`AFTER_VALID` testi).
* Tüm 5 kanalda uzun `READY=0` kesintilerinde payload kararlılığı kontrol edilir.
* `SLVERR` ve `DECERR` yanıtları enjekte edilerek Manager'ın hata kurtarma / kesme / durum bayrağı mekanizması test edilir.
* Maksimum outstanding işlem sayısında kuyruk taşması veya ID çakışması olmadığı doğrulanır.

### 4.2. Subordinate (Slave) Doğrulaması
* `AW` erken (`W` 1..10 cycle sonra), `W` erken (`AW` 1..10 cycle sonra) ve `AW`+`W` aynı cycle senaryolarının tamamı koşulur.
* `BREADY=0` ve `RREADY=0` ile çok-cycle geri basınç altında yeni gelen isteklerin veriyi ezmediği doğrulanır.
* `WSTRB`'nin tüm desenleri (`0000`, tek bayt, yarım kelime, tüm baytlar) ve okuma/yazma çakışması (aynı adrese aynı cycle'da read+write) test edilir.
* Hizasız / tanımsız register ofsetlerine erişimde beklenen `OKAY`/`SLVERR` davranışı ve yan etki olmaması kontrol edilir.

### 4.3. Interconnect / Crossbar Doğrulaması (12 Kritik Senaryo)
Interconnect, AXI doğrulamasının en hata-eğilimli bileşenidir. Aşağıdaki 12 senaryo **eksiksiz** kapatılmalıdır:

1. **Çoklu Manager Çakışması (Contention):** Tüm manager'lar aynı anda aynı subordinate'e yazma ve okuma yaparken veri karışmaması.
2. **Arbitraj Adaleti (No Starvation):** Yüksek öncelikli veya sürekli trafik basan bir manager varken diğer manager'ların sonsuza kadar beklemediğinin (bounded wait) doğrulanması.
3. **Adres Dekod Hatası (`DECERR = 2'b11`):** Haritada eşleşmeyen adrese erişildiğinde crossbar'ın kilitlenmeden doğru manager'a `DECERR` dönmesi ve sonraki geçerli işlemleri bozmaması.
4. **Sınır Adresleri (Boundary Decoding):** Her subordinate penceresinin `base`, `base + size - 4` ve `base + size` (ilk dış adres) sınırlarının testi.
5. **`SLVERR` Propagasyonu:** Subordinate'in döndüğü `SLVERR` (`2'b10`) yanıtının bozulmadan doğru manager'a iletilmesi.
6. **Head-of-Line Blocking / Geri Basınç İzolasyonu:** `Manager-0` `BREADY=0`/`RREADY=0` tutarken `Manager-1 → Subordinate-1` trafiğinin akmaya devam etmesi.
7. **Çoklu *Outstanding* ve Sıralama:** Aynı manager'dan ardışık çoklu isteklerin (farklı slave'lere gitseler bile) AXI4-Lite'ta veya aynı AXI4 `ID`'sinde **in-order** dönmesi (interconnect'in farklı hızlardaki iki slave'den dönen yanıtları sırasını bozmaması!).
8. **ID Genişletme / Remapping (AXI4 Full):** Crossbar'ın subordinate tarafında manager numarasını `ID` üst bitlerine ekleyip dönüşte doğru manager'a yönlendirmesi.
9. **`AW` / `W` Faz Kayması Altında Arbitraj:** `Manager-0` önce `AW` verip `W`'yi bekletirken `Manager-1`'in `W`'yi erken vermesi durumunda write-data kanalının yanlış adrese gitmemesi!
10. **Eşzamanlı Tam Çift Yön (Full-Duplex):** Tüm manager'larda aynı anda okuma + yazma trafiği.
11. **Çalışma Ortası Reset (Mid-Flight Reset):** Aktif outstanding işlemler, yarıda kalmış burst'ler veya `DECERR` beklenirken `ARESETn=0` uygulanması; reset kalktıktan sonra sistemin temiz başlaması.
12. **Kombinasyonel Döngü Yasağı:** `S_AXI_*READY` ↔ `M_AXI_*READY` ve `S_AXI_*VALID` ↔ `M_AXI_*VALID` yollarında skid buffer / register slice davranışı ve 0 kombinasyonel döngü.

### 4.4. Köprüler (CDC, Width Converter, Protocol Bridge)
* **Clock Domain Crossing (CDC):** 1:1 (faz kaymalı), hızlı→yavaş (10:1), yavaş→hızlı (1:10) ve irrasyonel oranlarda (ör. 100 MHz ↔ 133.33 MHz) gray-code FIFO / pointer bütünlüğü ve asenkron reset senkronizasyonu.
* **Data Width Converter:** Daraltma (downsizing — 1 AXI4 beat'inin birden fazla beat'e veya 4 KB sınır kontrolüne bölünmesi), genişletme (upsizing — `WSTRB`/`TKEEP` paketleme), unaligned başlangıçlar.
* **AXI4 ↔ AXI4-Lite Bridge:** Çok beat'li burst'lerin tekil AXI4-Lite işlemlerine bölünmesi, hata yanıtlarının birleştirilmesi (`OKAY` + `SLVERR` → `SLVERR`), `EXOKAY` dönüşünün engellenmesi.

### 4.5. Register-Map (CSR) Tabanlı AXI4-Lite Subordinate Doğrulaması

FPGA ve SoC tasarımlarının büyük çoğunluğunda AXI4-Lite slave blokları, bir register haritasından (SystemRDL, IP-XACT, JSON/YAML veya şablon üreticiler — ör. ZipCPU `easyaxil` tabanlı register file yapıları) otomatik üretilen **Kontrol ve Durum Register'ları (CSR — Control & Status Registers)** olarak kullanılır. Bu blokların doğrulaması **iki ayrı eksende** yapılmalıdır: **(1) AXI4-Lite protokol uyumu** ve **(2) Register/Alan semantiği**. Yalnızca `faxil_slave` veya protokol checker çalıştırmak bus handshake'ini ispatlar, ancak yanlış bit dilimi, hatalı `WSTRB` maskelemesi veya bozuk `W1C` önceliği gibi register mantığı hatalarını **yakalamaz**.

#### A. Alan Tipine Göre Zorunlu Doğrulama Kuralları (Accellera SystemRDL 2.0 / CSR Semantiği)

| Alan Tipi | Doğrulanması Gereken Normatif Davranış | Kritik Köşe Durumları |
| :--- | :--- | :--- |
| **`RW` (Read/Write)** | Reset sonrası tanımlı reset değerini alır; yazılan bitler ilgili `WSTRB` bayt maskesine göre güncellenir ve hem IP çıkışında hem geri okumada birebir görünür. | Kısmi bayt yazma (`WSTRB = 4'b0001`, `4'b1010`, `4'b0000`); rezerve/komşu bitlere taşma (crosstalk) olmaması; aynı cycle'da okuma+yazma çakışması. |
| **`RO` (Read-Only)** | IP girişindeki canlı değeri bus'a okutur; bus'tan yapılan yazmalar bu alanı **değiştiremez** ve yan etki oluşturmaz. | `WSTRB = 4'hF` ile yazma girişimi sonrası değerin/komşu alanların etkilenmemesi; 2-FF senkronizörlü (`sync`) girişlerde 2-clock gecikme ve reset davranışı. |
| **`CONST` / Reserved** | Sabit kimlik/sürüm değerini (veya rezerve bitlerde `0`) döner; yazmalara tamamen bağışıktır. | Kullanılmayan ofsetlere okuma/yazma yapıldığında spesifikasyona göre `0` okunması (veya `SLVERR`) ve sistemin kilitlenmemesi. |
| **`PULSE` / `WO` (Tek-Clock Darbe)** | Bus'tan `1` yazıldığında ilgili IP çıkışında **tam 1 saat periyodu** `1` üretir, sonraki cycle otomatik `0` olur; okumalarda daima `0` döner. | `WSTRB` ilgili baytı maskeliyorsa (`0`) darbe **üretilmemeli**; geri basınç (`BREADY=0`) altında aynı yazmanın iki kez darbe üretmemesi (double-fire yasağı). |
| **`W1C` / `W1S` (Sticky Flag & IRQ)** | Donanım (IP) olayı bayrağı set eder; yazılım `1` yazarak temizler (`W1C`) veya set eder (`W1S`), `0` yazmak bayrağı değiştirmez. | **Eşzamanlı Set/Clear Yarışı (Race Condition):** IP set darbesi ile bus write-1-clear **aynı saat kenarında** gelirse spesifikasyonun öncelik kuralı (*genellikle hardware set wins — olay kaybı olmamalı*) ispatlanmalıdır. Maskelenmiş/etkinleştirilmiş IRQ bayraklarının `o_irq` çıkışına doğru OR'landığı doğrulanır. |
| **Erişim Strobe'ları (`wr_strobe`, `rd_strobe`)** | Yalnızca hedef register'a geçerli yazma/okuma handshake'i gerçekleştiğinde tam **1 saat periyodu** tetiklenir (FIFO push/pop vb.). | `RREADY=0` veya `BREADY=0` ile uzayan transferlerde strobe'un birden fazla kez tetiklenmemesi; `AW` ve `W` farklı cycle'larda geldiğinde strobe'un yalnızca her ikisi tamamlandığında 1 kez ateşlenmesi. |

#### B. Parametrik Mimari Matrisi Doğrulaması
`easyaxil` benzeri şablonlardan üretilen CSR blokları farklı sentez seçenekleriyle (ör. `OPT_SKIDBUFFER = 0/1`, `OPT_LOWPOWER = 0/1`, farklı `C_AXI_ADDR_WIDTH`) derlenebildiğinden doğrulama **yalnızca varsayılan parametrelerle bırakılmamalıdır**:
* **`OPT_SKIDBUFFER = 0` vs `1`:** Skid buffer kapalıyken `AWREADY`/`WREADY` genellikle birlikte kalkar; skid buffer açıkken `AW` ve `W` kanalları bağımsız olarak kabul edilir (`AW` önce / `W` önce) ve 1-cycle geri basınçsız tam bant genişliği (back-to-back) sağlar. Her iki mod da hem formal hem simülasyonda ayrı ayrı kapatılmalıdır.
* **`OPT_LOWPOWER = 1`:** `S_AXI_RVALID == 0` iken `S_AXI_RDATA == 0` (ve iç skid buffer boşken veri çıkışlarının `0`) olduğu doğrulanır.
* **Adres Dekod / Aliasing:** Word adresi yalnızca `REG_AW` bit üzerinden çözülüyorsa üst adres bitlerinin davranışı (maskeleme/tekrarlama veya `SLVERR` kontrolü) belgelenip test edilmelidir.

#### C. CSR Doğrulaması İçin Sektör Standardı Yöntemler
1. **Biçimsel Doğrulama (Formal — Protokol + Register İspatı):**
   * **Açık Kaynak (ZipCPU / SymbiYosys):** `faxil_slave.v` (bus protokolü + outstanding sayaçları) ile birlikte her register için **`faxil_register.v`** (veya üretici tarafından otomatik oluşturulan alan-bazlı formal assertion'lar: `RW` yaz-oku tutarlılığı, `W1C` set-wins, `PULSE` tek-cycle, strobe tek-tetikleme) koşturulur. Bu yaklaşım, bir register haritasından üretilen RTL'de **tüm `WSTRB`, `AW`/`W` fazı ve geri basınç kombinasyonlarında** matematiksel ispat sağlar.
   * **Ticari Formal CSR Uygulamaları:** Cadence **JasperGold CSR App**, Synopsys **VC Formal (FSV-CSR)** ve Siemens **Questa Register Check** doğrudan **IP-XACT / SystemRDL / CSV** register haritasını okuyarak tüm reset değerlerini, erişim politikalarını (`RW`/`RO`/`W1C`/`WO`/`RC`/`RS`), aliasing'i ve yazılım-donanım çakışmalarını otomatik formal olarak ispatlar.
2. **Simülasyon (Otomatik Register Test Paketleri):**
   * **IEEE 1800.2 UVM Register Layer (RAL):** Standart yerleşik sekanslar (`uvm_reg_hw_reset_seq`, `uvm_reg_bit_bash_seq`, `uvm_reg_access_seq`, `uvm_reg_shared_access_seq`) tüm register ve alanlarda reset, yürüyen `1`/`0`, frontdoor/backdoor tutarlılığı ve erişim kurallarını otomatik test eder.
   * **VHDL & Hafif Akışlar (OSVVM / UVVM / `cocotb` / Otomatik TB):** Otomatik üretilen self-checking testbench'ler yalnızca ideal (`AW`+`W` eşzamanlı, `BREADY=RREADY=1`) transferlerle sınırlı kalmamalı; `AW`-erken / `W`-erken faz kayması, `BREADY=0`/`RREADY=0` geri basıncı, eşzamanlı okuma+yazma, çalışma ortası reset ve tüm `WSTRB` desenlerini kapsamalıdır.

---

## 5. Biçimsel Doğrulama (Formal Verification) Uygulama Rehberi

### 5.1. Üç Temel Formal Modu
1. **BMC (Bounded Model Checking):** `t = 0..N` adımları arasında kural ihlali arar. Hızlı hata yakalama (bug hunting) için idealdir; ancak `N` adımın ötesini ispatlamaz.
2. **Prove (`k-induction` veya `PDR/IC3`):** Kuralın **tüm zamanlar için ($t \to \infty$)** geçerli olduğunu matematiksel olarak ispatlar. `k-induction`'da çözücünün erişilemez bir ara durumdan başlamasını engellemek için iç durum invariant'ları (ör. *design FIFO doluluğu == formal outstanding sayacı*) yazılır.
3. **Cover (Vacuity / Erişilebilirlik Kontrolü):** Hatalı bir `assume` nedeniyle tasarımın kilitlenip "boşuna (vacuous)" geçmesini önlemek için her temel senaryo (yazma, okuma, geri basınç, `DECERR`, eşzamanlı arbitraj) `cover(...)` ile mutlaka ulaşılabilir kılınır.

### 5.2. Asenkron Resetli Tasarımlarda Formal Doğrulama (SymbiYosys & Ticari Araçlar)

Modern FPGA/ASIC tasarımlarında yaygın olan **Asenkron Assertion, Senkron Deassertion (`active-low ARESETn`)** mimarisi formal araçlarda şu kurallarla doğrulanır:

1. **Formal Property Setinde Asenkron Reset Modunu Açın:**
   * Açık kaynak **ZipCPU `wb2axip`** (`faxil_slave.v`, `faxil_master.v`, `faxi_slave.v`, `faxi_master.v`) kullanıyorsanız **`.F_OPT_ASYNC_RESET(1'b1)`** parametresi etkinleştirilir; böylece `*VALID == 0` kontrolü `ARESETn == 0` olduğu **anda** yapılır.
   * Ticari ABVIP / QVIP / VC Formal kullanıyorsanız VIP yapılandırmasında asenkron reset seçeneği (`ASYNC_RESET = 1`) aktif edilir.
2. **İki Katmanlı Formal Modelleme (SymbiYosys):**
   * **Reset Bridge (`reset_bridge`) modülü:** Tek başına **`multiclock on`** ile doğrulanır (resetin clock kenarları arasında rastgele düşüşü ve senkron bırakılışı ispatlanır).
   * **AXI IP ve Interconnect blokları:** Girişine gelen `ARESETn` zaten senkron deassert edildiği için `.sby` script'inde **`async2sync`** kullanılır; böylece `$adff` hücreleri tek-clock'lu modele indirgenir ve `k-induction` ispatı yüksek hızda tamamlanır.
3. **`initial` Olmadan Formal Çalıştırma (Flash FPGA / ASIC Gerçekliği):**
   * Sentezlenebilir RTL'de `initial` bloğu olmaması formal doğrulamada büyük avantajdır: `t = 0` anında `assume(!ARESETn)` verildiğinde asenkron resetli tüm FF'ler anında deterministik değere çekilir; **reseti unutulmuş herhangi bir kontrol FF'i** çözücü tarafından serbest (`0/1`) başlatılarak anında yakalanır.
   * Yalnızca `` `ifdef FORMAL `` içindeki doğrulama yardımcı register'larında (`f_past_valid`, `cvr_*`) `initial` korunur.

#### Örnek SymbiYosys (`.sby`) Yapılandırma Şablonu (Asenkron Resetli AXI4-Lite Interconnect)
```ini
[tasks]
bmc
prove
cover

[options]
bmc:   mode bmc
bmc:   depth 30
prove: mode prove
prove: depth 12
cover: mode cover
cover: depth 40

[engines]
smtbmc bitwuzla   # veya yices / z3

[script]
read -formal my_axil_xbar.v skidbuffer.v addrdecode.v faxil_slave.v faxil_master.v
prep -top my_axil_xbar
async2sync

[files]
rtl/my_axil_xbar.v
rtl/skidbuffer.v
rtl/addrdecode.v
formal/faxil_slave.v
formal/faxil_master.v
```

### 5.3. Açık Kaynak vs. Ticari SVA Desteği Notu
* Açık kaynak **Yosys / SymbiYosys** (Verific olmadan) yalnızca **immediate assertions** (`assert`, `assume`, `cover`, `$past`, yardımcı sayaçlar) destekler; concurrent SVA operatörlerini (`|->`, `|=>`, `##[1:N]`) doğrudan derlemez. ZipCPU `wb2axip` property seti bu yüzden tamamen immediate assertion stiliyle yazılmıştır ve ücretsiz OSS CAD Suite'te doğrudan çalışır.
* ARM'ın resmi concurrent SVA kütüphanesini (**DUI 0534**) doğrudan formal çalıştırmak için **YosysHQ Tabby CAD Suite (Verific)**, **Cadence JasperGold**, **Synopsys VC Formal** veya **Siemens Questa Formal** gerekir (kısmi açık kaynak alternatif olarak **EBMC** kısıtlı SVA alt kümesini destekler).

---

## 6. Sektör Araç Ekosistemi (Ücretsiz / Açık Kaynak vs. Ücretli / Ticari)

### 6.1. Ücretsiz ve Açık Kaynak Araçlar

| Araç / Kütüphane | Kategori | Lisans | Dil (DUT / TB) | AXI Kapsamı | Güçlü Yönleri |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **SymbiYosys (`OSS CAD Suite`) + ZipCPU `wb2axip`** | Formal | ISC / Apache-2.0 | Verilog / SV *(VHDL: GHDL-Yosys)* | AXI4, AXI4-Lite, AXI4-Stream | Sıfır maliyetle eksiksiz protokol, deadlock ve outstanding ispatı; `.vcd` karşı-örnek üretimi. |
| **AMD/Xilinx `AXI Protocol Checker` (PG101)** | Protokol Checker (Sim + HW) | Vivado ile ücretsiz | Verilog / VHDL | AXI3, AXI4, AXI4-Lite | **ARM DUI 0534'ün sentezlenebilir hâli.** Hem simülasyonda hem FPGA üzerinde ILA ile canlı çalışır. |
| **AMD/Xilinx `AXI VIP` (PG267) & `AXI4-Stream VIP` (PG277)** | Simülasyon VIP + Checker | Vivado ile ücretsiz | DUT: V/VHDL, TB: SV | AXI3, AXI4, AXI4-Lite, Stream | Master, Slave, **Pass-Through** modları; yerleşik protokol checker ve zengin `READY` gecikme profilleri. |
| **cocotb + `cocotbext-axi`** | Co-Sim BFM + Scoreboard | BSD / MIT | DUT: V/SV/VHDL, TB: Python | AXI4, AXI4-Lite, AXI4-Stream, APB | Verilator, Icarus, GHDL ve ticari simülatörlerle çalışır; `pytest` CI entegrasyonu ve esnek rastgele stres testi. |
| **OSVVM (`OSVVM/AXI4`)** | VHDL Doğrulama Framework'ü | Apache-2.0 *(IEEE Open Source)* | Saf VHDL | AXI4, AXI4-Lite, AXI4-Stream | Intelligent Coverage Randomization, Functional Coverage, Scoreboard, Memory/Manager/Subordinate VC'ler. |
| **UVVM (`Bitvis VIP`)** | VHDL VIP / VVC Framework'ü | MIT *(ESA destekli)* | Saf VHDL | AXI4, AXI4-Lite, AXI4-Stream | VVC mimarisiyle çoklu arayüz eşzamanlı kontrolü, Scoreboard, Requirement/Spec Coverage; uzay/havacılıkta yaygın. |
| **Intel/Altera `AXI BFM`** | Simülasyon BFM | Quartus ile ücretsiz | Verilog / VHDL | AXI3, AXI4, AXI4-Lite | Quartus Platform Designer içi temel manager/subordinate sürüş modelleri. |
| **PULP Platform `axi`** | SV Test Altyapısı | Solderpad (Apache-2.0) | SystemVerilog | AXI4, AXI4-Lite | Rastgele trafik üreteçleri (`axi_rand_master`/`slave`) ve referans interconnect/checker örnekleri. |
| **Verilator / GHDL / Icarus Verilog** | Açık Kaynak Simülatörler | LGPL / GPL | V / SV / VHDL | — | Verilator çok hızlı (2-state); 4-state `X`/`U` yakalamak için Icarus veya GHDL ile tamamlanmalıdır. |

### 6.2. Ücretli / Ticari Endüstri Standardı Araçlar

| Araç Paketi | Üretici | Kategori | Öne Çıkan Özellikler |
| :--- | :--- | :--- | :--- |
| **JasperGold + AMBA AXI ABVIP** | Cadence | Formal Signoff + Formal VIP | Hazır ARM AXI Assertion-Based VIP, Deadlock/Livelock uygulaması, UNR (Unreachability) ile simülasyon kapsam kapatma, CSR uygulaması. |
| **Xcelium + Cadence VIP (AMBA AXI)** | Cadence | Simülasyon + UVM VIP | Tam IEEE 1800.2 UVM aktif/pasif agent, hata enjeksiyonu, yerleşik coverage ve scoreboard. |
| **VC Formal + VC VIP (AMBA AXI) + VCS + Verdi** | Synopsys | Formal + UVM Signoff | ASIC/SoC endüstrisinde en yaygın signoff ekosistemi; protokol-farkında Verdi debug, XML doğrulama planı ve otomatik coverage. |
| **Questa Formal (PropCheck + Formal VIP AMBA) + QuestaSim + QVIP** | Siemens EDA | Formal + UVM VIP | Güçlü mixed-language (VHDL+SV) ve Intel/Microchip FPGA ekosistemi uyumu; hazır AMBA formal SVA paketleri ve UVM QVIP. |
| **Tabby CAD Suite** | YosysHQ | Ticari Formal (Verific) | SymbiYosys'in tam **SVA + VHDL + SystemVerilog** destekli sürümü; ARM DUI 0534 SVA'larını formal koşturur, büyük EDA'lara göre daha erişilebilir maliyetlidir. |
| **Riviera-PRO** | Aldec | Mixed Simülasyon + Coverage | VHDL + SystemVerilog + SVA + OSVVM/UVVM + DO-254 akışlarında yaygın; code/functional coverage ve assertion debug. |
| **Avery AMBA AXI VIP** | Avery Design Systems | Bağımsız Ticari VIP | Tüm büyük simülatörlerde çalışan bağımsız AXI3/4/5/Lite/Stream UVM VIP ve kapsamlı uyumluluk (compliance) test paketi. |

### 6.3. Proje Profiline Göre Önerilen Kombinasyonlar

| Proje Profili | Katman 1 (Formal) | Katman 2 (Simülasyon & Scoreboard) | Katman 3/4 (Bağımsız Protokol Denetimi) |
| :--- | :--- | :--- | :--- |
| **Açık Kaynak / 0 Bütçe (Verilog / SV)** | SymbiYosys (`OSS CAD Suite`) + ZipCPU `wb2axip` | `cocotb` + `cocotbext-axi` (Verilator + Icarus) | Vivado (ücretsiz) `AXI Protocol Checker` (PG101) ile çapraz kontrol |
| **FPGA / Savunma / Uzay (Saf VHDL — Microchip / Intel)** | SymbiYosys + GHDL-Yosys *(veya Tabby CAD / Questa Formal)* | **OSVVM** veya **UVVM** (GHDL / Questa / Riviera-PRO) | ARM DUI 0534 SVA veya PG101 ile bağımsız simülasyon + On-chip debug |
| **Kurumsal SoC / ASIC / DO-254 Signoff** | JasperGold + ABVIP / VC Formal / Questa Formal | IEEE 1800.2 UVM + VC VIP / QVIP / Cadence VIP | Code + Functional + Formal Coverage Closure + Mutasyon Testi |

---

## 7. Doğrulama Kapanış Kriterleri (Verification Sign-Off)

Bir AXI arayüzünün veya interconnect'inin "doğrulandı (signed-off)" sayılabilmesi için yalnızca testlerin yeşil çıkması yetmez; aşağıdaki ölçütler raporlanmalıdır:

### 7.1. Zorunlu `READY` Gecikme Profilleri (AMD PG267 Metodolojisi)
Her test koşusu yalnızca ideal (`READY` hep `1`) ortamda değil, en az şu 4 geri basınç profilinde çalıştırılmalıdır:
1. **`NO_BACKPRESSURE`:** `READY` sürekli `1` (maksimum throughput / back-to-back pipeline testi).
2. **`AFTER_VALID`:** `READY` yalnızca `VALID == 1` görüldükten `0..N` cycle sonra yükselir (`VALID`'in `READY`'ye bağımlılığını — deadlock'u — kesin olarak yakalar!).
3. **`OSC / RAND_OSC`:** `READY` belirli veya rastgele sürelerle `0` ve `1` arasında salınır (stabilite ve skid buffer dolum/boşalım testi).
4. **`EXTREME_STALL`:** Uzun (ör. 20–50 cycle) kesintilerle kuyruk dolması, arbitraj adaleti ve timeout sınırları testi.

### 7.2. Kapsam (Coverage) Hedefleri
* **Fonksiyonel Kapsam (Functional Coverage — %100 hedef):**
  * Kanal faz kombinasyonları: `AW önce`, `W önce`, `AW+W aynı cycle`.
  * Transfer türleri: `WSTRB` desenleri (tümü 0, tek bayt, kısmi, tümü 1); AXI4 Full'da `INCR`/`WRAP`/`FIXED`, `LEN=0/1/mid/max`, `SIZE`, aligned/unaligned, 4 KB sınırına tam dayanan burst'ler.
  * Yanıtlar: `OKAY`, `SLVERR`, `DECERR` (ve AXI4 Full'da exclusive `EXOKAY`).
  * Çakışma çaprazı (*Cross-Coverage*): `(Manager × Subordinate × Operation[R/W] × Backpressure_Profile × Concurrent_Contention)`.
  * CSR / Register-Map kapsamı: her register ofsetinde okuma+yazma, tüm `WSTRB` bayt kombinasyonları, `W1C` eşzamanlı set/clear yarışı, `PULSE`/strobe tek-darbe kontrolü ve `OPT_SKIDBUFFER`/`OPT_LOWPOWER` parametre matrisi.
  * Mid-flight reset sırasında aktif her kanal kombinasyonu.
* **Kod Kapsamı (Code Coverage):** Statement, Branch, Condition, Expression, Toggle ve FSM State/Transition kapsamı (hedef %100; erişilemeyen kod için formal UNR kanıtı veya gerekçeli waiver).
* **Formal Kapsam:** 0 assertion ihlali + tüm protokol `cover` noktalarının erişilebilir (`PASS`) olması + `prove` (sınırsız ispat) veya belgelenmiş BMC derinliği.

### 7.3. Mutasyon Testi (Negative / Fault Injection Verification)
Doğrulama ortamının kendisini test etmek için DUT'a geçici olarak **en az 4 yapay hata** enjekte edilip checker/scoreboard'un bunları **mutlaka yakaladığı** kanıtlanmalıdır:
1. `VALID` sinyalini `READY == 0` iken 1 cycle erken düşür → *Stability assertion yakalamalı.*
2. `BVALID`'i `W` handshake'inden önce yükselt → *Channel dependency assertion yakalamalı.*
3. `WSTRB`'nin 1 bitini maskeleme hatasıyla boz → *Scoreboard veri uyumsuzluğu yakalamalı.*
4. Reset sırasında bir `*VALID` çıkışını `1` bırak → *Reset assertion yakalamalı.*

---

## 8. Resmi Standartlar ve Referanslar

1. **Arm Limited:** *AMBA AXI and ACE Protocol Specification* (**ARM IHI 0022E / H / K / L**), Arm Developer Documentation.
2. **Arm Limited:** *AMBA 4 AXI4-Stream Protocol Specification* (**ARM IHI 0051A/B**), Arm Developer Documentation.
3. **Arm Limited:** *AMBA 4 AXI4, AXI4-Lite, and AXI4-Stream Protocol Assertions User Guide* (**ARM DUI 0534A/B**).
4. **IEEE Standards Association:** *IEEE Std 1800.2-2020 — Standard for Universal Verification Methodology (UVM) Language Reference Manual* (Register Layer / RAL yerleşik sekansları dahil) & *IEEE Std 1800-2023 (SystemVerilog)*.
5. **Accellera Systems Initiative:** *SystemRDL 2.0 Register Description Language Specification* (CSR alan erişim politikaları ve donanım/yazılım semantiği).
6. **AMD / Xilinx:** *AXI Protocol Checker LogiCORE IP Product Guide* (**PG101**), *AXI Verification IP LogiCORE IP Product Guide* (**PG267**, v1.1), *AXI4-Stream Verification IP Product Guide* (**PG277**), *Vivado Design Suite: AXI Reference Guide* (**UG1037**).
7. **Intel / Altera:** *Altera AXI3 and AXI4 Bus Functional Model User Guides* & *Open FPGA Stack (OFS) UVM Simulation User Guide*.
8. **YosysHQ:** *SymbiYosys (sby) Documentation* & *OSS CAD Suite* — `bmc`, `prove`, `cover`, `async2sync`, `multiclock`.
9. **Gisselquist Technology (ZipCPU):** *wb2axip* Formal Property Suite (`faxil_slave.v`, `faxil_master.v`, `faxil_register.v`, `easyaxil.v`, `faxi_slave.v`, `faxi_master.v`) & *Formally Verifying an Asynchronous Reset / AXI-Lite Interfaces*.
10. **OSVVM (IEEE Open Source):** *Open Source VHDL Verification Methodology — AXI4 / AXI4-Lite / AXI4-Stream Verification Component Library* (`github.com/osvvm/AXI4`).
11. **UVVM (EmLogic / ESA-Supported):** *Universal VHDL Verification Methodology — Bitvis VIP AXI4 / AXI4-Lite / AXI4-Stream Documentation* (`uvvm.github.io`).
12. **cocotb & `cocotbext-axi`:** *Coroutine-based Co-simulation Testbench & AXI Interface Verification Modules* (`github.com/alexforencich/cocotbext-axi`).
13. **Ticari Formal, CSR & VIP Referansları:** Cadence *JasperGold (AMBA ABVIP & CSR App)*, Synopsys *VC Formal (FSV-CSR) & VC VIP for AMBA AXI*, Siemens EDA *Questa Formal (VIP AMBA & Register Check) & QVIP*, Aldec *Riviera-PRO*.
