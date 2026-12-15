# FPGA / CPLD Reset Standardı

| | |
|---|---|
| Kapsam | Sentezlenebilir RTL (Verilog, SystemVerilog, VHDL) ve RTL üreten araçlar. Projeden bağımsızdır. |
| Birincil hedef | Intel / Altera (Cyclone, Arria, MAX 10, MAX II / V) ve Microchip (PolarFire, PolarFire SoC, SmartFusion2, IGLOO2, RTG4). Kurallar bu iki üreticinin yayımladığı önerileri izler. |
| İkincil hedef | AMD / Xilinx, Intel Hyperflex (Stratix 10, Agilex), Lattice, ürün terimli CPLD'ler. Farklar Bölüm 5'te. |
| Okuyucu | Öncelikle RTL yazan / değiştiren / denetleyen yapay zeka ajanları; ayrıca tasarımcılar. |
| Dil | Kurallarda **ZORUNLU**, **YASAK**, **ÖNERİLİR** anlamlarıyla kullanılır. |

## 0. Ajanlar için uygulama

1. Bir RTL dosyası yazarken ya da değiştirirken Bölüm 2'deki her kuralı uygula. Kural kimliğini
   (`RST-xx`) değişiklik açıklamasında ve gerekiyorsa kod yorumunda an.
2. Hedef cihaz ailesi biliniyorsa Bölüm 5'teki notları da uygula. Aile bilinmiyorsa birincil hedef
   kurallarıyla yaz; bunlar diğer ailelerde de doğru çalışır.
3. Bir kurala uyulamıyorsa (üçüncü parti kod, aile kısıtı, zamanlama) kuralı sessizce çiğneme:
   istisnayı Bölüm 6'ya göre yaz ve kullanıcıya bildir.
4. Mevcut bir tasarımı bu standarda geçirmek davranışı değiştirir (reset artık clock beklemez).
   Bu bir refaktör değil, tasarım değişikliğidir: kullanıcı onayı olmadan toplu dönüşüm yapma.
5. Bölüm 7'deki denetimleri çalıştır; araç uyarılarını (Quartus Design Assistant `RES-*`, `RDC-*`;
   Libero / Synplify reset uyarıları) kapatmadan işi bitmiş sayma.
6. Bu belgede kaynağı olmayan bir donanım iddiasını kural gibi uygulama; belirsizse kullanıcıya sor.

## 1. Terimler

- **Reset köprüsü (reset synchronizer):** dış ya da başka domain'den gelen reseti bir clock
  domain'ine sokan zincir. Asenkron girişi zincirin bütün flip-flop'larının asenkron reset pinini
  sürer; zincirin başı sabit değer alır; çıkış son flip-flop'tur.
- **Asenkron assert, senkron deassert:** reset clock beklemeden etkin olur, clock'a senkron kalkar.
  Intel bunu "synchronized asynchronous reset" olarak adlandırır ve FPGA için tercih edilen tür
  olarak verir [I1].
- **Hard reset:** cihaz / sistem reseti (güç, dış pin, PLL kilidi, cihaz hazır).
- **Soft reset:** tasarımın kendi ürettiği reset (yazılım biti, protokol komutu, FIFO temizleme).
- **Kontrol yolu:** durum makinesi, valid / ready, sayaç, işaretçi, bayrak, konfigürasyon register'ı,
  pin süren register.
- **Veri yolu:** yalnızca veri taşıyan pipeline register'ları; RAM / FIFO dizileri ve RAM çıkış
  register'ları.

## 2. Kurallar

### Reset yapısı

**RST-01 — Asenkron assert, senkron deassert. ZORUNLU.**
Her clock domain resetini bir reset köprüsünden ya da üreticinin reset IP'sinden alır. Reset
kalkışı o domain'in clock'una senkrondur.
*Gerekçe:* Intel bu yapıyı FPGA için tercih edilen reset türü olarak verir [I1]. Microchip'in
`CORERESET_PF` IP'si aynı yapıyı üretir: assert asenkron, kalkış clock'a senkron; böylece recovery
süresi sağlanır ve bütün flip-flop'lar aynı clock kenarında resetten çıkar [M1][M2]. Senkronsuz
kalkış recovery / removal ihlali, yani metastabilite yaratır (AMD [A1], Intel [I7]). NASA uzay
uçuşu tasarım rehberindeki reset devreleri de "asenkron uygulama, senkron kaldırma" yapısındadır
[N1].

**RST-02 — Her clock domain'in kendi köprüsü vardır. ZORUNLU.**
Bir domain'de senkronlanmış reset başka bir domain'e doğrudan götürülmez; alıcı domain'de yeniden
senkronlanır.
*Gerekçe:* Intel her clock domain için ayrı reset senkronlama devresi önerir [I1]; Quartus Design
Assistant domain'ler arası senkronsuz reseti `RES-30010` ile işaretler [I8]. Cummings ve diğerleri
de domain başına ayrı köprü ve dağıtım ağı önerir [C1].

**RST-03 — Köprü en az iki flip-flop'tur; zincirde fan-out yoktur. ZORUNLU.**
Köprünün asenkron girişi zincirdeki bütün flip-flop'ların asenkron reset pinine bağlanır; zincirin
başı sabit değer alır; ara düğümlerden başka yere çıkış alınmaz. Reset darbesinin en az `n` clock
sürmesi gerekiyorsa zincir `n + 1` flip-flop olur.
*Gerekçe:* Intel `RES-50001` kuralı [I9] ve senkronlanmış asenkron reset bölümü [I1].

**RST-04 — Reset kaynakları köprünün asenkron girişinde birleşir. ZORUNLU.**
Dış reset, PLL kilidi ve cihaz hazır sinyali köprünün **girişinde** birleştirilir. Köprü çıkışı ile
flip-flop'un reset pini arasında kombinasyonel mantık olmaz.
*Gerekçe:* Intel asenkron reseti tek bir flip-flop'tan, arada kombinasyonel mantık olmadan sürmeyi
şart koşar; köprü bu glitch'i önleyemez, glitch'i yalnızca bu kural önler [I7]. Kombinasyonel
çıkışın asenkron girişte glitch üretmesi için ayrıca [I10]. PLL kilidi bekleme şartı: PLL
çıkışındaki domain'ler PLL kilitlenip clock kararlı olana kadar resette tutulur [I1].

**RST-05 — Dış reset pini süzülür. ÖNERİLİR.**
Butondan ya da uzun kablodan gelen reset cihaza girmeden debounce / filtre edilir.
*Gerekçe:* asenkron assert anlıktır; bu yüzden gürültüye ve kısa darbelere duyarlıdır [I1].

**RST-06 — Üreticinin reset IP'si varsa kullanılır. ÖNERİLİR (Microchip ve Hyperflex'te ZORUNLU).**
- PolarFire / PolarFire SoC: `CORERESET_PF`. Dış GPIO reseti, PLL kilidi ve `PF_INIT_MONITOR`
  sinyallerini birleştirip `FABRIC_RESET_N` üretir [M1][M2]. Aynı domain için ayrıca köprü gerekmez.
- SmartFusion2 / IGLOO2: Microchip kullanıcı tasarımının başlatılması için `CoreResetP` önerir
  [M3]. `DEVRST_N` pini kullanıcı mantığının reseti için kullanılmaz [M4].
- Stratix 10 / Agilex: kullanıcı mantığı Reset Release IP'nin `nINIT_DONE` çıkışı yüksek olduğu
  sürece resette tutulur [I11].
- Platform Designer (Intel) sistemlerinde reset senkronlaması Platform Designer'a bırakılabilir;
  IP'lerde reset assert asenkron olabilir, kalkış senkron olmalıdır [I12].

### Reset değeri ve ilk değer

**RST-07 — Sentezlenebilir RTL ilk değere güvenmez. ZORUNLU.**
Kontrol yolundaki her register'ın değeri resetle kurulur. Verilog `initial` ataması ve VHDL sinyal
ilk değeri (`:=`) kontrol register'larında yazılmaz (yalnızca simülasyon / formal koruması altında
olabilir).
*Gerekçe:* PolarFire fabric flip-flop'ları belirsiz bir durumda açılır; bilinen bir değer için reset
darbesi gerekir [M1]. Intel de RTL'de ilk değer kullanılmamasını, tasarımın her zaman resetle
bilinen duruma getirilmesini önerir [I3]. İlk değer yazılmayınca eksik bir reset simülasyonda `X` /
`U` olarak görünür.

**RST-08 — Reset değeri derleme zamanı sabitidir. ZORUNLU.**
Reset dalında atanan değer bir sabit, parametre ya da generic'tir; bir sinyalin değeri asenkron
reset değeri olamaz.
*Gerekçe:* flip-flop'lar asenkron yükleme değerini statik olarak alır (Microchip SLE: `ALn`
etkinken çıkış statik `ADn` değerine gider [M5]). Intel'de dinamik asenkron yükleme ya ayrılmış
donanımla ya da glitch'e açık kombinasyonel mantıkla kurulur; Intel bundan kaçınmayı önerir [I10].
Sabit `1` reset değeri Intel'de "NOT gate push-back" ile ek kaynak olmadan gerçekleşir [I3].

### Ne resetlenir, ne resetlenmez

**RST-09 — Kontrol yolu resetlenir. ZORUNLU.**
Durum makineleri, valid / ready, sayaçlar, FIFO işaretçileri ve doluluk sayaçları, kesme / durum
bayrakları, konfigürasyon register'ları ve cihaz pinini süren register'lar asenkron resetlenir.

**RST-10 — Bellek içeriği resetlenmez. ZORUNLU.**
RAM / FIFO dizilerine reset yazılmaz.
*Gerekçe:* Intel RAM içeriğini temizleyen reseti mimaride desteklenmeyen yapı olarak verir; böyle
bir RAM bellek bloğu yerine mantık hücrelerine düşer [I4]. Intel bellek bloğunun asenkron clear'ı
içeriği temizleyemez, yalnızca giriş / çıkış register katlarına etki eder [I5].

**RST-11 — Saf veri yolu ve RAM çıkış register'ı resetlenmez. ÖNERİLİR.**
Resetteki değeri kullanılmayan veri register'ları (valid'i resetli bir verinin yanındaki veri)
resetsiz bırakılır.
*Gerekçe:* AMD'de RAM çıkış register'ının RAM primitifine girmesi için reset senkron olmalıdır;
asenkron reset bu çıkarımı engeller; DSP ve blok RAM register'larının yalnızca senkron reseti vardır
[A1][A2]. Hyperflex'te reset, register'ların retiming'ine engeldir; Intel gerekmedikçe reset
kullanılmamasını önerir [I13]. Reset ağının fan-out'u da küçülür.

**RST-12 — Bir always / process bloğunda ya hepsi resetlenir ya hiçbiri. ZORUNLU.**
Resetsiz register'lar asenkron resetli bloğun içinde yazılmaz; ayrı, yalnızca clock'lu bir blokta
yazılır.
*Gerekçe:* resetli blokta resetsiz kalan register'ı reset süresince tutmak için sentez aracı onun
clock enable'ına reset koşulunu ekler: gereksiz mantık ve control-set artışı. Bu, RST-11'in
amacını da bozar.

**RST-13 — Asenkron reset dalının koşulu yalnızca resettir. ZORUNLU.**
Asenkron reset dalı tek bir reset sinyalini sınar; başka sinyal ya da parametreyle birleşik koşul
yazılmaz. Parametreye bağlı davranış clock'lu dalda olur.
*Gerekçe:* birleşik koşul RST-04'teki kombinasyonel reset yoluna dönüşür.

### Soft reset ve öncelik

**RST-14 — Soft reset senkrondur. ZORUNLU.**
Tasarımın kendi ürettiği resetler hard reset ile kapıda birleştirilip asenkron reset pinine
sürülmez; clock'lu dalda senkron koşul olarak işlenir.
*Gerekçe:* RST-04 [I7]. Ayrıca bir domain'de üretilip başka domain'de kullanılan reset
senkronlanmalıdır [I8].

**RST-15 — Reset ve clock enable önceliği donanıma uygun yazılır. ÖNERİLİR.**
Intel flip-flop'unda öncelik sırası sabittir: asenkron clear (`clrn`) > clock enable (`ena`) >
senkron clear (`sclr`); bu sıra bütün Intel FPGA ailelerinde aynıdır [I2]. Asenkron reset enable'dan
önce gelir: ek mantık gerekmez. Senkron (soft) reset enable'ın **içinde** kalırsa doğrudan `sclr`'ye
oturur; enable'ı ezmesi gerekiyorsa Intel ek mantık kurar (alan ve gecikme) [I2]. Microchip SLE'de
asenkron yükleme (`ALn`) diğer bütün girişlerden önce gelir [M5].

**RST-16 — Birden çok köprünün çıkışları aynı mantık konisinde birleşmez. ÖNERİLİR.**
Bir fan-out konisindeki bütün register'lar aynı köprü çıkışından resetlenir.
*Gerekçe:* Intel `RDC-50001` farklı reset domain'lerindeki köprülerin yeniden birleşmesini
işaretler [I14].

### Zamanlama ve dağıtım

**RST-17 — Yalnızca köprünün asenkron girişi zamanlama dışıdır. ZORUNLU.**
Dış reset portundan köprüye giden yol false path yapılır (bu yolun clock ile ilişkisi bilinmez).
Köprü çıkışından flip-flop'lara giden ağ analiz edilir: recovery / removal kontrolü bu ağda yapılır.
*Gerekçe:* Intel dış reset girişinin `set_false_path` ile dışarıda bırakılmasını önerir [I6];
recovery / removal analizi için [I15]. Intel `RES-50101` köprü içindeki false path'i ayrıca
işaretler [I16].

**RST-18 — Reset ağı global kaynaktadır; gerekiyorsa köprü çoğaltılır. ÖNERİLİR.**
Yüksek fan-out'lu reset ağı global yönlendirmeye alınır (Quartus ve Libero bunu kendiliğinden yapar).
Tek global reset recovery / removal sorunu çıkarırsa bölüm / büyük blok başına ek köprü konur; bu
reset gecikmesini artırır [I17][I18].

### Sistem ve kart seviyesi

**RST-19 — Pin süren register'lar asenkron resetlenir. ZORUNLU.**
Clock henüz yokken (PLL kilitlenmeden önce) senkron reset hiçbir flip-flop'u resetleyemez [M2];
pin süren register'ların reset sırasında güvenli değerde olması asenkron reset ile sağlanır.

**RST-20 — Konfigürasyon süresindeki pin durumu kartta belirlenir. ZORUNLU.**
Konfigürasyon tamamlanmadan ve reset uygulanmadan önce FPGA pinleri RTL'nin denetiminde değildir.
Hattı meşgul edebilecek ya da güvenlik etkisi olan çıkışlar (örneğin RS-485 sürücü izni, motor /
güç sürücü izinleri) kartta direnç ile güvenli seviyeye çekilir. RTL bu kuralın yerini tutmaz.

**RST-21 — Bus protokolünün reset kuralı uygulanır. ZORUNLU.**
AMBA AXI / AXI4-Lite arayüzlerinde reset `ARESETn` adıyla active-low'dur; reset süresince master
`*VALID`, slave `BVALID` / `RVALID` sinyallerini düşük sürer [R1]. Active-low polarite bu yüzden
standart polaritedir; iç bloklarda da aynı polarite kullanılır (`*_n` adı).

## 3. Neden asenkron reset: birincil hedeflerin ortak noktası

| | Intel / Altera | Microchip |
|---|---|---|
| Üreticinin önerdiği yapı | senkronlanmış asenkron reset [I1] | `CORERESET_PF` / `CoreResetP`: asenkron assert, senkron kalkış [M1][M2][M3] |
| Açılış durumu | konfigürasyonla kurulur, ama Intel ilk değere güvenilmemesini önerir [I3] | belirsiz; reset darbesi şart [M1] |
| Flip-flop reset girişleri | `clrn` (asenkron), `sclr` (senkron) [I2] | `ALn` (asenkron), `SLn` (senkron), ikisi de active-low [M5] |
| Asenkron reset önceliği | en yüksek (`clrn` > `ena` > `sclr`) [I2] | en yüksek (`ALn`) [M5] |

Microchip'te açılış belirsiz olduğu için reset zorunludur ve clock gelmeden de çalışması gerekir;
Intel'de asenkron clear clock enable'dan önce gelir ve ek mantık istemez. İki üreticinin yayımladığı
yapı aynıdır: asenkron assert, senkron deassert.

## 4. Sektör uygulaması

- **Üretici dokümanları:** Intel senkronlanmış asenkron reseti tercih edilen tür olarak verir [I1];
  Microchip reseti `CORERESET_PF` / `CoreResetP` ile üretir [M1][M3]. AMD ise farklı bir çizgide:
  mümkünse reset kullanmamayı, gerekiyorsa senkron reseti önerir ("think local, not global") [A1][A3].
- **Bağımsız kaynaklar:** Cummings, Mills ve Golson'ın SNUG 2003 makalesi senkron ve asenkron
  resetin artı / eksilerini inceler; reset köprüsünü ve domain başına ayrı köprüyü önerir [C1].
  NASA'nın uzay uçuşu dijital elektronik rehberi asenkron uygulama / senkron kaldırma devrelerini ve
  kısa darbe (runt pulse) riskini ele alır [N1].
- **Otomatik denetim:** üretici araçları reset yapısını kural olarak denetler. Quartus Design
  Assistant senkronsuz asenkron reseti (`RES-50001`), domain'ler arası senkronsuz reseti
  (`RES-30010`), köprüde false path'i (`RES-50101`), köprülerin yeniden birleşmesini (`RDC-50001`) ve
  RAM kontrol sinyallerini süren asenkron clear'lı register'ları (`RES-50005`) işaretler
  [I9][I8][I16][I14][I19].

## 5. Aileye özgü notlar

**Intel Hyperflex (Stratix 10, Agilex).** Hyper-Register'ların asenkron reseti yoktur; asenkron
resetli register retiming'e giremez. Intel bu ailelerde resetleri en aza indirmeyi, gerekiyorsa
senkron reseti önerir [I13]. AN 917 yüksek hızlı clock'larda asenkron reseti senkrona çevirmeyi,
yavaş ve zamanlaması rahat bloklarda asenkron resetin kalabileceğini söyler [I20]. RAM kontrol
sinyallerini süren register'larda asenkron clear RAM bozulmasına yol açabilir (`RES-50005`) [I19].
Reset kaynağı Reset Release IP'dir [I11]. Bu ailelerde yüksek hızlı bloklar için RST-01'e Bölüm 6'ya
göre istisna yazılabilir.

**Microchip RTG4.** Fabric'ten bellek elemanının reset pinine doğrudan yol yoktur; register reset
pinlerine özel reset kaynakları (`RGRESET`) üzerinden asenkron olarak ulaşılır [M6]. Libero reset
ağını bu kaynaklara yerleştirir.

**AMD / Xilinx.** AMD senkron reseti tercih eder; DSP ve blok RAM register'larının yalnızca senkron
reseti vardır, asenkron reset bunların çıkarımını engeller [A1][A2]. Konfigürasyon sonunda her
register bilinen değerdedir; yalnızca açılış için global reset gerekmez [A4]. Bu standart RST-11
sayesinde (veri yolu ve RAM çıkışı resetsiz) AMD'de de çalışır; bedeli kontrol yolunda asenkron
reset kullanılmasıdır.

**Lattice ECP5 / MachXO2.** Slice'taki set / reset mantığı senkron ya da asenkron olarak
programlanır [L1][L2]; bu standart ek bedel olmadan uygulanır.

**Ürün terimli CPLD (MAX 7000 sınıfı).** Her register'ın clear'ı active-low ayrılmış global clear
pininden (`GCLRn`) sürülebilir; ürün teriminden gelen clear / preset ise active-high'dır ve
macrocell'in ürün terimini harcar [X1]. Bu cihazlarda dış reset global clear pinine bağlanır; içeride
üretilen köprü çıkışı yalnızca senkron kalkışın şart olduğu küçük bloklarda kullanılır.

## 6. İstisnalar

Bir kurala uyulamıyorsa istisna kodda ve değişiklik açıklamasında yazılır:

- kural kimliği,
- neden (aile kısıtı, üçüncü parti kod, zamanlama sonucu),
- kapsam (hangi modül / register'lar),
- riskin nasıl kapatıldığı.

Tipik istisnalar: Hyperflex yüksek hız blokları (Bölüm 5); değiştirilmeden kullanılan üçüncü parti
IP; senkron reset zorunlu olan primitifler (DSP, RAM çıkış register'ı).

## 7. Denetim listesi

Statik (RTL ya da sentez netlisti üzerinde):

- [ ] Her asenkron reset pini bir köprü çıkışından, üreticinin reset IP'sinden ya da üst seviye
      reset portundan gelir; arada kombinasyonel mantık yoktur (RST-04, RST-13, RST-14).
- [ ] Her clock domain'in kendi köprüsü vardır; domain'ler arası reset yeniden senkronlanır
      (RST-02).
- [ ] Köprü ≥ 2 flip-flop, zincirde fan-out yok, baş sabit (RST-03).
- [ ] Kontrol register'larında ilk değer yok, reset değeri sabit (RST-07, RST-08).
- [ ] RAM dizilerinde reset yok (RST-10); asenkron resetli blokta resetsiz register yok (RST-12).
- [ ] Bir fan-out konisinde tek köprü çıkışı (RST-16).

Araç:

- [ ] Quartus Design Assistant: `RES-50001`, `RES-30007`, `RES-30010`, `RES-50101`, `RDC-50001`
      temiz ya da gerekçeli istisna (Hyperflex'te ayrıca `RES-50005`).
- [ ] Libero / Synplify: ilk değer ve reset uyarıları temiz.
- [ ] Zamanlama: false path yalnızca dış reset girişinde; recovery / removal raporu temiz (RST-17).

Simülasyon:

- [ ] Reset başlangıçta etkin, köprü uzunluğu + birkaç clock tutulur, sonra bırakılır.
- [ ] Reset bırakıldıktan sonra hiçbir kontrol sinyali `X` / `U` değildir (RST-07'nin kanıtı).

Kart:

- [ ] Konfigürasyon süresince tehlikeli çıkışların kartta güvenli çekme direnci vardır (RST-20).

## 8. Kaynaklar

Bağlantılar üreticinin çevrimiçi dokümantasyonuna gider; sürüm numaraları değişebilir, aynı başlık
güncel sürümde aranmalıdır. Bölüm numaraları bu yüzden verilmemiştir.

**Intel / Altera**
- [I1] Quartus Prime Pro Edition User Guide: Design Recommendations — *Use Synchronized Asynchronous Reset*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/23-1/use-synchronized-asynchronous-reset.html
  (Standard Edition: https://www.intel.com/content/www/us/en/docs/programmable/683323/18-1/use-synchronized-asynchronous-reset.html)
- [I2] Design Recommendations — *Secondary Register Control Signals Such as Clear and Clock Enable*.
  https://intel.com/content/www/us/en/docs/programmable/683082/21-3/secondary-register-control-signals-such.html
- [I3] Design Recommendations — *Specifying a Power-Up Value* / *Register Power-Up Values*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/specifying-a-power-up-value.html
  https://intel.com/content/www/us/en/docs/programmable/683082/21-3/register-power-up-values.html
- [I4] Design Recommendations — *Avoid Unsupported Reset and Control Conditions*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/avoid-unsupported-reset-and-control.html
- [I5] Embedded Memory User Guide — *Asynchronous Clear*.
  https://www.intel.com/content/www/us/en/docs/programmable/683240/17-0/asynchronous-clear.html
- [I6] Design Recommendations — *Using Asynchronous Resets*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/using-asynchronous-resets.html
- [I7] Quartus Prime Pro Edition User Guide: Timing Analyzer — *RDC Timing Overview*.
  https://www.intel.com/content/www/us/en/docs/programmable/683243/25-3/rdc-timing-overview.html
- [I8] Design Assistant — *RES-30010: Reset Signal That is Generated in One Clock Domain and Used in Another Clock Domain is Not Synchronized*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/19.3/da_rules/res_30010.htm
  (ilgili: *RES-30007: External Reset Signals Not Synchronized Using Two Cascaded Registers*,
  https://www.intel.com/content/www/us/en/programmable/quartushelp/19.3/da_rules/res_30007.htm)
- [I9] Design Assistant — *RES-50001: Asynchronous Reset Is Not Synchronized*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/21.4/da_rules/res_50001.htm
- [I10] Design Recommendations — *Avoid Asynchronous Register Control Signals*; *Register Combinational Logic Outputs*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/25-1/avoid-asynchronous-register-control-signals.html
  https://www.intel.com/content/www/us/en/docs/programmable/683082/25-1/register-combinational-logic-outputs.html
- [I11] Stratix 10 Configuration User Guide — *Understanding the Reset Release IP*; Agilex Configuration User Guide.
  https://www.intel.com/content/www/us/en/docs/programmable/683762/25-1/understanding-the-reset-release-ip-.html
  https://intel.com/content/www/us/en/docs/programmable/683673/21-4/understanding-the-reset-release-ip-.html
- [I12] Quartus Prime Pro Edition User Guide: Platform Designer — *Reset Polarity and Synchronization*.
  https://www.intel.com/content/www/us/en/docs/programmable/683609/22-4/reset-polarity-and-synchronization-in.html
- [I13] Hyperflex Architecture High-Performance Design Handbook — *Reset Strategies*.
  https://www.intel.com/content/www/us/en/docs/programmable/683353/24-3/reset-strategies.html
- [I14] Design Assistant — *RDC-50001: Reconvergence of Multiple Asynchronous Reset Synchronizers in Different Reset Domains*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/24.3/da_rules/rdc_50001.htm
- [I15] Quartus Prime Standard Edition User Guide: Timing Analyzer — *Recovery and Removal Analysis*.
  https://www.intel.com/content/www/us/en/docs/programmable/683068/18-1/recovery-and-removal-analysis.html
- [I16] Design Assistant — *RES-50101: Intra-Clock False Path Reset Synchronizer*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/current/da_rules/res_50101.htm
- [I17] Design Recommendations — *Use Global Reset Resources*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/use-global-reset-resources.html
- [I18] Quartus Prime Standard Edition User Guide: Design Compilation — *Consider a Cascaded Reset Structure*.
  https://www.intel.com/content/www/us/en/docs/programmable/683283/18-1/consider-a-cascaded-reset-structure.html
- [I19] Design Assistant — *RES-50005: RAM Control Signals Driven by Flip-Flops with Asynchronous Clears*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/current/da_rules/res_50005.htm
- [I20] AN 917: Reset Design Techniques for Intel Hyperflex Architecture FPGAs.
  https://intel.com/content/www/us/en/docs/programmable/683539/20-4/converting-to-synchronous-resets.html

**Microchip**
- [M1] PolarFire Family Power-Up and Resets User Guide — *User Reset Generation Scheme*.
  https://onlinedocs.microchip.com/oxy/GUID-6B69C1E4-1100-489D-9E27-D277F569B7B8-en-US-15/GUID-F9153718-5394-4B38-9E78-254996CCB08D.html
- [M2] CORERESET_PF.
  https://www.microchip.com/en-us/products/fpgas-and-plds/ip-core-tools/corereset-pf
  https://onlinedocs.microchip.com/oxy/GUID-6B69C1E4-1100-489D-9E27-D277F569B7B8-en-US-15/GUID-E805AD5A-375D-42BE-894C-299D888CDA52.html
- [M3] CoreResetP (SmartFusion2 / IGLOO2).
  https://www.microchip.com/en-us/products/fpgas-and-plds/ip-core-tools/coreresetp
  https://onlinedocs.microchip.com/oxy/GUID-199548F4-607C-436B-80C7-E4F280C1CAD2-en-US-1/GUID-0EEAE046-F236-4D79-A6B0-FF2DEBCD798F.html
- [M4] SmartFusion2 / IGLOO2 — *Reset Circuit* (`DEVRST_N`).
  https://onlinedocs.microchip.com/oxy/GUID-2952C8AA-A592-489E-8058-3FD06065EDDB-en-US-7/GUID-267DA90D-4B0C-4029-91C8-990267D84EDC.html
- [M5] PolarFire Macro Library User Guide — *Sequential Logic* (SLE: `ALn`, `ADn`, `SLn`, `SD`, `EN`); PolarFire Fabric User Guide — *Logic Element*.
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-385D2758-AD2F-4D6B-AA94-F811A52ADE0D.html
  https://onlinedocs.microchip.com/oxy/GUID-A24E5843-5F7D-4E27-982B-8490F03A92EB-en-US-8/GUID-5C066C4C-7B48-468A-A652-BA1BFB619243.html
- [M6] Microchip blog — *Make the Most of Rad-Hard RTG4 FPGAs with the Right Approach to Timing and Resets*.
  https://www.microchip.com/en-us/about/media-center/blog/2022/rad-hard-rtg4-fpgas

**AMD / Xilinx**
- [A1] UltraFast Design Methodology Guide (UG949) — *Synchronous Reset vs. Asynchronous Reset*.
  https://docs.amd.com/r/2023.1-English/ug949-vivado-design-methodology/Synchronous-Reset-vs.-Asynchronous-Reset
- [A2] UG949 — *Checking for Reset Signals on the Address/Read Data Registers*.
  https://docs.amd.com/r/en-US/ug949-vivado-design-methodology/Checking-for-Reset-Signals-on-the-Address/Read-Data-Registers
- [A3] WP272 — *Get Smart About Reset: Think Local, Not Global* (K. Chapman).
  https://docs.amd.com/v/u/en-US/wp272
- [A4] UG1387 — *When and Where to Use a Reset*.
  https://docs.amd.com/r/2023.2-English/ug1387-acap-hardware-ip-platform-dev-methodology/When-and-Where-to-Use-a-Reset

**Lattice**
- [L1] ECP5 / ECP5-5G Family Data Sheet (DS1044). https://www.latticesemi.com/ECP5
- [L2] MachXO2 Family Data Sheet (slice set / reset, LSR). https://www.latticesemi.com/MachXO2

**Diğer**
- [X1] Altera MAX 7000 Programmable Logic Device Family Data Sheet (`GCLRn`, ürün terimi clear / preset).
  https://www.digikey.co.uk/en/datasheets/intel-fpgasaltera/intel-fpgasaltera-m7000
- [R1] Arm — AMBA AXI Protocol Specification (IHI 0022), *Reset* (`ARESETn`).
  https://developer.arm.com/documentation/ihi0022/latest
- [C1] C. E. Cummings, D. Mills, S. Golson — *Asynchronous & Synchronous Reset Design Techniques — Part Deux*, SNUG Boston 2003.
  https://docenti.ing.unipi.it/~a011468/didattica/SE/Ppt/CummingsSNUG2003Boston_Resets.pdf
- [N1] NASA Office of Logic Design — *Design Guidelines and Criteria for Space Flight Digital Electronics: Reset*.
  https://klabs.org/DEI/References/design_guidelines/nasa_guidelines/reset/reset.htm
