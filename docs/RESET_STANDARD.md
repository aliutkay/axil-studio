# FPGA / CPLD Reset Standardı

| | |
|---|---|
| Kapsam | Sentezlenebilir RTL (Verilog, SystemVerilog, VHDL) ve RTL üreten araçlar. Projeden bağımsızdır. |
| Birincil hedef | Altera (Intel) ve Microchip (Microsemi, Actel ve Atmel'den gelen ürünler dahil) markalarının **bütün** FPGA, CPLD ve SPLD aileleri: güncel, olgun ve üretimi durmuş. Aile listesi ve aileye özgü kurallar Bölüm 5'te. Kurallar bu iki üreticinin yayımladığı önerileri izler. |
| İkincil hedef | AMD / Xilinx, Lattice. Farklar Bölüm 5.3'te. |
| Okuyucu | Öncelikle RTL yazan / değiştiren / denetleyen yapay zeka ajanları; ayrıca tasarımcılar. |
| Dil | Kurallarda **ZORUNLU**, **YASAK**, **ÖNERİLİR** anlamlarıyla kullanılır. |
| Kod şablonları | [`RESET_TEMPLATES.md`](RESET_TEMPLATES.md) ve `reset_templates/`: üretici kodu ve ondan türetilip eşdeğerliği ispatlanmış köprü. Bu doküman kod içermez. |

## Amaç ve temel kararlar

**Neden bu belge var.** Reset hataları (recovery / removal ihlali, kısmi reset, açılışta belirsiz
durum, reset ağında glitch) simülasyonda çoğunlukla görünmez; kartta seyrek ve tekrarlanamayan
hatalar olarak çıkar [C1][N1]. RTL yazan bir yapay zeka ajanı reset yapısını gördüğü örneğe göre
kurar; örnekler birbirini tutmadığında aynı projede farklı reset stilleri oluşur. Bu belge tek,
kaynaklı ve denetlenebilir bir kural seti verir.

**Hedef.** Aynı RTL, Altera ve Microchip'in bütün ailelerinde en az değişiklikle ve en az kaynak
bedeliyle doğru çalışmalı. Bu hedef aşağıdaki kararları belirler:

1. **Tek yapı: asenkron assert, senkron deassert (RST-01).** İki birincil üreticinin yayımladığı yapı
   budur [I1][M1][M2]. Seçenekler şöyle elendi:
   - *Yalnızca senkron reset:* clock yokken (PLL kilitlenmeden önce) hiçbir flip-flop'u
     resetleyemez [M2]; Microchip flash ailelerinde flip-flop'lar belirsiz açıldığı için [M1][M5]
     pinler bu süre boyunca tanımsız kalır.
   - *Senkronsuz asenkron reset:* reset kalkışı clock'a göre rastgele olur; recovery / removal ihlali,
     yani metastabilite ve flip-flop'ların farklı clock'larda resetten çıkması [I7][A1].
   - *İlk değere güvenmek:* Microchip flash ailelerinde açılış değeri belirsizdir [M1][M5][M9];
     Intel de ilk değere güvenilmemesini önerir [I3]. Taşınabilir değildir.
   Intel'de asenkron clear en yüksek öncelikli donanım girişidir ve ek mantık istemez [I2];
   Microchip'te `ALn` aynı konumdadır [M5]. Bu yüzden seçilen yapının iki üreticide de bedeli yoktur.
2. **Aile farkı RTL'ye değil, kenarlara itilir.** Aileler arasında değişen kısım köprünün girişidir
   (üreticinin reset IP'si: Reset Release IP, `CORERESET_PF`, `CoreResetP`; RST-04, RST-06). Modül
   RTL'si aynı kalır. RTL'yi değiştiren aile kuralları iki dar grupla sınırlıdır: Hyperflex'te yüksek
   hızlı bloklar (RST-22) ve ürün terimli CPLD / SPLD'ler (RST-23).
3. **Az reset (RST-10, RST-11, RST-12).** Kaynak bedeli reset ağının büyüklüğüyle artar. Yalnızca
   kontrol yolu resetlenir; veri yolu ve bellek resetsiz kalır. Bu, bellek bloğu çıkarımını korur
   [I4][I5], Hyperflex'te retiming'i açık bırakır [I13] ve AMD'de RAM / DSP register çıkarımını
   bozmaz [A1][A2]; ikincil hedeflere taşımayı da ucuzlatır.
4. **Active-low polarite (RST-21).** AMBA AXI reseti `ARESETn` active-low'dur [R1]; Microchip
   flip-flop reset girişleri (`ALn`, `SLn`) ve `CORERESET_PF` çıkışı (`FABRIC_RESET_N`) da
   active-low'dur [M2][M5]. Tek polarite, bloklar arasında evirici ve adlandırma hatasını önler.
5. **AMD'nin senkron reset tercihi neden temel alınmadı.** AMD konfigürasyon sonunda bütün
   register'ları bilinen değere getirir ve senkron reseti önerir [A1][A4]. Bu varsayım Microchip
   flash ailelerinde geçerli değildir (belirsiz açılış). Birincil hedefler Altera ve Microchip olduğu
   için onların yapısı temel alındı; AMD'ye taşınabilirlik karar 3 ile korunur.
6. **Kaynaksız kural yok.** Her kural ya bir üretici dokümanına ya da yaygın kabul görmüş bağımsız bir
   kaynağa dayanır (Bölüm 8). Doğrulanamayan aile ayrıntıları Bölüm 5'te açıkça "doğrulanmadı" diye
   işaretlenir; ajan bunları tahminle doldurmaz.

## 0. Ajanlar için uygulama

1. Bir RTL dosyası yazarken ya da değiştirirken Bölüm 2'deki her kuralı uygula. Kural kimliğini
   (`RST-xx`) değişiklik açıklamasında ve gerekiyorsa kod yorumunda an.
2. Hedef cihaz ailesini Bölüm 5'teki tablolarda bul ve satırındaki ek kuralları da uygula. Aile
   bilinmiyorsa Bölüm 2'nin genel kurallarıyla yaz; bunlar bütün FPGA ailelerinde doğru çalışır.
   Hyperflex ailelerinde (RST-22) ve ürün terimli CPLD / SPLD'lerde (RST-23) ek kurallar vardır:
   aile bu gruplardaysa onları atlama. Aile hiçbir tabloda yoksa genel kuralları uygula ve
   kullanıcıya ailenin tabloda olmadığını bildir.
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

**RST-04 — Reset kaynakları köprünün asenkron girişinde birleşir; köprü çıkışından sonra mantık
yoktur. ZORUNLU.**
- Köprü çıkışı ile flip-flop'ların asenkron reset pini arasında kombinasyonel mantık olmaz.
- Birden çok hard reset kaynağı (dış reset, PLL kilidi, cihaz hazır sinyali) köprünün **girişinde**
  birleştirilir. Bu kapıya yalnızca statik, nadiren ve tek yönde değişen kaynaklar girer. Tasarımın
  ürettiği dinamik sinyaller (soft reset, durum makinesi çıkışı) bu kapıya giremez (RST-14).
- Üreticinin reset IP'si varsa birleştirme onun içinde yapılır (RST-06); IP'nin girişleri de aynı
  koşula uyar.
*Gerekçe:* Intel asenkron reseti tek bir flip-flop'tan, arada kombinasyonel mantık olmadan sürmeyi
şart koşar [I7]; kombinasyonel çıkışın asenkron girişte glitch üretmesi için [I10]. Köprü
çıkışındaki bir glitch flip-flop'ları senkronsuz bırakır; köprü bunu önleyemez, yalnızca bu kural
önler. Köprü girişindeki kapı da asenkron pinleri sürer, bu yüzden oradaki bir glitch istenmeyen bir
reset başlatabilir; kalkış yine senkron olduğu için sonuç güvenli yöndedir, ama girişin statik
kaynaklarla sınırlanması bu yüzdendir. Microchip `CORERESET_PF` aynı kaynakları (GPIO reseti, PLL
kilidi, `PF_INIT_MONITOR`) kendi girişinde birleştirir [M1][M2]. PLL kilidi bekleme şartı: PLL
çıkışındaki domain'ler PLL kilitlenip clock kararlı olana kadar resette tutulur [I1].

**RST-05 — Dış reset pini süzülür. ÖNERİLİR.**
Butondan ya da uzun kablodan gelen reset cihaza girmeden debounce / filtre edilir.
*Gerekçe:* asenkron assert anlıktır; bu yüzden gürültüye ve kısa darbelere duyarlıdır [I1].

**RST-06 — Üreticinin reset IP'si varsa kullanılır. ÖNERİLİR (Microchip ve Hyperflex'te ZORUNLU).**
- PolarFire / PolarFire SoC: `CORERESET_PF`. Dış GPIO reseti, PLL kilidi ve `PF_INIT_MONITOR`
  sinyallerini birleştirip `FABRIC_RESET_N` üretir [M1][M2]. Aynı domain için ayrıca köprü gerekmez.
- SmartFusion2 / IGLOO2: Microchip kullanıcı tasarımının başlatılması için `CoreResetP` önerir;
  `CoreResetP` reset sırasını MSS, MDDR / FDDR ve SERDES bloklarıyla birlikte yönetir [M3]. Bu
  bloklardan biri kullanılıyorsa `CoreResetP` ZORUNLU. Yalnızca fabric kullanan tasarımda `SYSRESET`
  makrosunun `POWER_ON_RESET_N` çıkışı ve PLL kilidi RST-04'e göre köprüye bağlanır [M8]; bu ayrım
  Microchip dokümanında açıkça yazmaz, standart seçimidir. `DEVRST_N` pini kullanıcı mantığının
  reseti için kullanılmaz [M4].
- SDM'li Intel aileleri (Stratix 10, Agilex 3 / 5 / 7 / 9): kullanıcı mantığı Reset Release IP'nin
  `nINIT_DONE` çıkışı yüksek olduğu sürece resette tutulur; `nINIT_DONE` köprünün asenkron girişine
  RST-04'teki gibi bağlanır. Bu ailelerde ZORUNLUDUR: konfigürasyon bitmeden fabric'in bir kısmı
  çalışmaya başlayabilir [I11][I21].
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
etkinken çıkış statik `ADn` girişinin tersine gider, `Q = !ADn` [M5]). Intel'de dinamik asenkron yükleme ya ayrılmış
donanımla ya da glitch'e açık kombinasyonel mantıkla kurulur; Intel bundan kaçınmayı önerir [I10].
Sabit `1` reset değeri Intel'de "NOT gate push-back" ile ek kaynak olmadan gerçekleşir [I3].

### Ne resetlenir, ne resetlenmez

**RST-09 — Kontrol yolu resetlenir. ZORUNLU.**
Durum makineleri, valid / ready, sayaçlar, FIFO işaretçileri ve doluluk sayaçları, kesme / durum
bayrakları, konfigürasyon register'ları ve cihaz pinini süren register'lar asenkron resetlenir.

**RST-10 — Bellek içeriği resetlenmez. ZORUNLU.**
RAM / FIFO dizilerine reset yazılmaz.
*Gerekçe:* Intel RAM içeriğini temizleyen reseti mimaride desteklenmeyen yapı olarak verir; böyle
bir RAM bellek bloğu yerine mantık hücrelerine düşer [I4]. Intel bellek bloklarının clear
girişleri içeriği temizlemez, yalnızca blok çıkışına etki eder; Stratix 10 ve Agilex M20K / MLAB
bloklarında asenkron ve senkron clear yalnızca çıkış latch'inde ve çıkış register'ında vardır
[I5][I35][I36].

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

### Sentez ve araç ayarları

**RST-24 — Köprü flip-flop'ları korunur ve senkronlayıcı olarak tanıtılır. ZORUNLU.**
- Köprü zinciri sentezde birleştirilemez, kaydırma register'ına (SRL / MLAB) çevrilemez ve
  retiming'e sokulamaz. Bunun için aracın koruma özniteliği kullanılır: Quartus'ta `preserve`
  (Quartus `syn_preserve`'ü de tanır), Synplify Pro'da (Libero) `syn_preserve`, AMD'de `ASYNC_REG`
  [I34][M15][A1].
- Quartus'ta zincir zamanlama analizine senkronlayıcı olarak tanıtılır: `SYNCHRONIZER_IDENTIFICATION`
  ataması zincirin flip-flop'larına `FORCED IF ASYNCHRONOUS` değeriyle ya da yalnızca zincirin ilk
  flip-flop'una `FORCED` değeriyle verilir (Intel'in yayımladığı reset senkronlayıcısı ikincisini
  kullanır, bkz. `RESET_TEMPLATES.md` T1); bütün tasarıma `FORCED` verilmez [I33].
- Koruma özniteliği yalnızca köprüye ve gerçek senkronlayıcılara verilir; tasarımın geneline
  verilmesi bellek ve DSP çıkarımını bozar. Synplify Pro clock domain geçişlerine kendiliğinden
  koruma ekleyebilir; bu davranış `syn_safe_cdc` ile kapatılabilir [M15].
- Dış reset portu için false path kuralı RST-17'dedir.
*Gerekçe:* koruma olmadan sentez aracı aynı girişi alan zincir flip-flop'larını birleştirebilir ya da
kaydırma register'ına çevirebilir; zincir uzunluğu ve MTBF kaybolur. Senkronlayıcı tanıtımı Quartus'un
metastabilite analizinin zinciri doğru ölçmesi içindir [I33][I34].

### Aile gruplarına özgü kurallar

**RST-22 — Hyperflex ailelerinde yüksek hızlı bloklar senkron resetlenir. ÖNERİLİR (yalnızca
Stratix 10, Agilex 3 / 5 / 7 / 9).**
Bu ailelerde reset yine RST-01 ile üretilir (Reset Release IP + köprü). Köprü çıkışı:
- yavaş ve zamanlaması rahat bloklarda flip-flop'ların asenkron reset pinini sürer (RST-01 aynen);
- yüksek fmax hedefli bloklarda clock'lu dalda **senkron** reset koşulu olarak kullanılır;
  gerekiyorsa köprü çıkışından sonra resetsiz bir pipeline (reset ağaçlaması) eklenir, böylece
  reset ağı da retiming'e girer.
Asenkron reset dalı yine yalnızca bu köprü çıkışını sınar (RST-13); senkron kullanım RST-14'teki
soft reset ile aynı dala yazılabilir. RST-11 bu ailelerde ZORUNLU sayılır (veri yolu resetsiz).
Pin süren register'lar RST-19 gereği asenkron kalır.
*Gerekçe:* Hyper-Register'ların asenkron reseti yoktur; asenkron resetli register retiming'e
giremez. Intel Hyperflex ailelerinde resetleri en aza indirmeyi, yüksek hızlı clock'larda senkron
reseti ve reset pipeline'ını önerir; yavaş bloklarda asenkron reset kalabilir [I13][I20]. Bu aileler
ve bu bölüm için RST-01'den sapma istisna sayılmaz, Bölüm 6'ya göre yazılması gerekmez.

**RST-23 — Ürün terimli CPLD ve SPLD'lerde reset kaynağı açıkça seçilir. ZORUNLU (yalnızca MAX 7000 /
MAX 3000A / MAX 9000 sınıfı, Microchip ATF15xx, ATF16V8 / ATF22V10 / ATF750 sınıfı).**
- Bu cihazlarda register reseti üç yoldan gelir: ayrılmış global clear pini (active-low), macrocell'in
  ürün terimi (active-high, bir ürün terimi harcar) ya da (ATF15xx'te) ikisinin OR'u [X1][M12].
  Seçilen yol tasarım açıklamasına yazılır.
- Senkron kalkış gereken her yerde (RST-01) köprü çıkışı ürün terimi clear'ını sürer. Global clear
  pini köprü çıkışıyla sürülemez (dış pindir); onu yalnızca dış reset kullanabilir.
- Dış reseti doğrudan global clear pinine bağlamak (senkronsuz kalkış) yalnızca reset kalkarken
  clock'un durduğu ya da kalkış anının işlevi etkilemediği gösterilebilen tasarımlarda yapılır ve
  Bölüm 6'ya göre istisna olarak yazılır.
- Bu cihazlarda register'lar açılışta donanımca temizlenir (MAX 7000 / MAX 3000A, ATF22V10) [X2][M13];
  yine de RST-07 geçerlidir: açılış temizliği kontrol yolu resetinin yerini tutmaz, çünkü kart
  seviyesindeki reset darbesini ve brown-out'u karşılamaz.
- Reset köprüsünün iki macrocell'i ve ürün terimi bedeli kaynak hesabına katılır; küçük cihazlarda
  birden çok clock domain'i varsa köprü sayısı (RST-02) cihaz seçimini etkiler.
*Gerekçe:* MAX 7000 `GCLRn` ve ürün terimi clear / preset [X1]; ATF15xx macrocell asenkron reset
seçimi (`GCLEAR`, ürün terimi, ikisinin OR'u) ve VCC açılış reseti seçeneği [M12]; ATF22V10 ortak
asenkron reset ürün terimi, senkron preset ve açılışta bütün register'ların düşük olması [M13].

## 3. Neden asenkron reset: birincil hedeflerin ortak noktası

| | Intel / Altera | Microchip |
|---|---|---|
| Üreticinin önerdiği yapı | senkronlanmış asenkron reset [I1] | `CORERESET_PF` / `CoreResetP`: asenkron assert, senkron kalkış [M1][M2][M3] |
| Açılış durumu | çekirdek register'ları 0 açılır (Hyper-Register'lar: Agilex'te 1, Stratix 10'da 0 ya da 1) [I3][I23]; Intel yine de ilk değere güvenilmemesini önerir [I3] | flash ailelerinde belirsiz; reset darbesi şart [M1][M5][M9] |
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

## 5. Aile kapsamı

Her satırda: aile, mimari sınıfı, reset açısından donanım bilgisi ve Bölüm 2'ye ek olarak uygulanan
kurallar. "Genel kurallar" yazan satırlarda Bölüm 2 aynen uygulanır. Kaynakta doğrulanamayan bir
donanım ayrıntısı tabloya yazılmamıştır; o ailelerde ayrıntı gerekiyorsa ailenin veri sayfasına
bakılır (Bölüm 0, madde 6). Sınıf sütunundaki durum (güncel / olgun / durdurulmuş) üreticinin ürün sayfalarındaki
sınıflandırmadır; yazılmayan yerde durum doğrulanmamıştır [I31][M14]; Altera, Agilex, MAX 10 ve Cyclone V desteğini (entegre HBM2E'li Agilex 7 cihazları hariç) 2045'e
uzatmıştır [I32].

### 5.1 Altera (Intel)

| Aile | Sınıf | Reset açısından donanım | Ek kurallar | Kaynak |
|---|---|---|---|---|
| Agilex 9, Agilex 7 (F / I / M serisi), Agilex 5 (D / E serisi), Agilex 3 | FPGA, Hyperflex, SDM; güncel | Hyper-Register'ların asenkron reseti yok; Hyper-Register'lar konfigürasyonda 1 açılır. Agilex 5'te LAB başına iki asenkron clear, bir senkron clear; clock enable senkron clear'dan önce gelir. RAM kontrolünü süren asenkron clear'lı register RAM'i bozabilir (`RES-50005`). | RST-06 (Reset Release IP ZORUNLU), RST-22, RST-11 ZORUNLU | [I11][I13][I19][I20][I21][I22][I23] |
| Stratix 10 (GX / SX / MX / TX / DX / AX) | FPGA, Hyperflex, SDM; güncel | Agilex ile aynı Hyperflex ve SDM kuralları; tek fark: Stratix 10 Hyper-Register'ları 0 ya da 1 açılabilir (Agilex'te 1). | RST-06 (Reset Release IP ZORUNLU), RST-22, RST-11 ZORUNLU | [I11][I13][I19][I20][I23] |
| Arria 10 (GX / GT / SX), Cyclone 10 GX | FPGA, ALM; güncel | LAB kontrol sinyallerinde asenkron clear ve senkron clear vardır; Cyclone 10 GX çekirdek register'ları 0 açılır. | genel kurallar | [I24][I30] |
| Stratix V, Arria V (GX / GT / GZ / SX / ST), Cyclone V (E / GX / GT / SE / SX / ST) | FPGA, ALM; Stratix V olgun, Arria V / Cyclone V güncel | Stratix V'te LAB başına en fazla iki clear ve cihaz geneli reset pini; Arria V / Cyclone V LAB kontrol sinyallerinde clear girişleri. Cihaz geneli reset pini senkron kalkış yapmaz: kullanılsa da RST-01 köprüsü gerekir. | genel kurallar | [I25][I26][I27] |
| Cyclone 10 LP, MAX 10, Cyclone IV (E / GX) | FPGA, LE; güncel | Cyclone 10 LP ve MAX 10'da LAB başına iki asenkron clear, bir senkron clear. MAX 10 iç flash'tan anında açılır; açılış hızı reset ihtiyacını kaldırmaz (RST-07). | genel kurallar | [I28][I29] |
| Stratix IV, Stratix III, Arria II (GX / GZ), Cyclone III / III LS | FPGA; olgun | Ayrıntı bu belgede doğrulanmadı; çekirdek register'ları 0 açılır kuralı bütün Intel FPGA'ları için yayımlanmıştır. | genel kurallar | [I3] |
| Stratix II / II GX, Stratix / Stratix GX, Arria GX, Cyclone II, Cyclone, HardCopy, APEX, FLEX, ACEX, Mercury, Excalibur | FPGA / yapılandırılmış ASIC; durdurulmuş | Ayrıntı doğrulanmadı. Eski Quartus sürümlerinde Design Assistant `RES-*` / `RDC-*` kurallarının hepsi yoktur; Bölüm 7'nin statik denetimleri elle yapılır. | genel kurallar | — |
| MAX V, MAX II / MAX IIZ | LUT tabanlı CPLD, iç flash; güncel / olgun | MAX II register'ları varsayılan olarak 0 açılır. LAB yapısı FPGA gibidir; ürün terimli değildir, RST-23 uygulanmaz. | genel kurallar | [X2] |
| MAX 7000 (S / AE / B), MAX 3000A, MAX 9000 | ürün terimli CPLD; durdurulmuş | Active-low global clear pini `GCLRn`; ürün terimi clear / preset active-high; register'lar açılışta temizlenir. | RST-23 | [X1][X2] |

### 5.2 Microchip (Microsemi, Actel, Atmel)

| Aile | Sınıf | Reset açısından donanım | Ek kurallar | Kaynak |
|---|---|---|---|---|
| PolarFire, PolarFire SoC, PolarFire Core, RT PolarFire, RT PolarFire SoC | FPGA, SONOS flash; güncel | Fabric flip-flop'ları belirsiz açılır, reset darbesi şart. `CORERESET_PF` GPIO reseti, PLL kilidi ve `PF_INIT_MONITOR` sinyallerinden `FABRIC_RESET_N` üretir. SLE: `ALn` asenkron (değer `ADn`, statik), `SLn` senkron, `EN`. PolarFire Core, PolarFire'ın transceiver'sız ve maliyet odaklı sürümüdür; aynı fabric kuralları uygulanır. | RST-06 (`CORERESET_PF` ZORUNLU) | [M1][M2][M5][M7] |
| SmartFusion2, IGLOO2 | FPGA / SoC FPGA, flash; güncel | Flip-flop'lar bilinen durumda açılmaz (0, 1 ya da metastabil olabilir); reset ile kurulması önerilir. `CoreResetP` önerilir; `SYSRESET` makrosunun `POWER_ON_RESET_N` çıkışı fabric reseti olarak kullanılabilir; `DEVRST_N` kullanıcı reseti değildir. | RST-06 (MSS / MDDR / FDDR / SERDES varsa `CoreResetP` ZORUNLU) | [M3][M4][M5][M8] |
| RTG4 | radyasyona dayanıklı FPGA, flash; güncel | Register reset pinlerine yalnızca özel reset kaynakları (`RGRESET`) üzerinden asenkron ulaşılır; fabric'ten doğrudan yol yoktur. `RGRESET`'in girişi üçlenmiştir; üç girişi, kaynak register'lardan gelen yolları kopyalayan üç ayrı mantık konisinden sürülür. Ayrıntı: AN4829 (eski adı AC463). | RST-18 ZORUNLU (reset ağı `RGRESET` kaynağında) | [M6][M16] |
| ProASIC3 (ProASIC3, ProASIC3 nano, ProASIC3L, ProASIC3E, RT ProASIC3), IGLOO (IGLOO, IGLOO nano, IGLOO PLUS, IGLOOe), Fusion, SmartFusion | FPGA / mixed-signal, flash, VersaTile | Flip-flop'lar belirli bir durumda açılacak şekilde tasarlanmamıştır; reset mekanizması önerilir. VersaTile flip-flop'unda asenkron clear / preset vardır; enable'lı flip-flop'ta SET / CLR yalnızca global VersaNet ağından gelebilir. | RST-18 ZORUNLU (reset ağı global ağda) | [M9][M10] |
| ProASIC PLUS (APA), ProASIC (A500K) | FPGA, flash; eski nesil | Ayrıntı doğrulanmadı. | genel kurallar | — |
| Axcelerator, RTAX-S / SL / DSP, RTSX-SU, SX-A, eX, MX (40MX / 42MX), ACT 1 / 2 / 3 | antifuse FPGA (RTAX / RTSX-SU uzay sınıfı) | Register (R-cell) clear / preset asenkron, active-low. RTAX'ta `GCLR` / `GPSET` açılışta R-cell'leri temizler / kurar; açılış davranışı besleme rampasına ve iç şarj pompasına bağlıdır, bu yüzden kesin açılış değeri varsayılmaz. | RST-07 aynen (açılış değerine güvenilmez) | [M11] |
| ATF1502 / ATF1504 / ATF1508 (AS / ASL / ASV / ASVL / BE sürümleri) | ürün terimli CPLD (Atmel); güncel | Macrocell asenkron reseti: `GCLEAR`, ürün terimi ya da ikisinin OR'u; `GCLR` pini active-low global reset; "VCC power-up reset" seçeneği. | RST-23 | [M12] |
| ATF16V8, ATF22V10 / ATF22LV10, ATF750 | SPLD (Atmel); güncel | ATF22V10: bütün register'lar için ortak asenkron reset ürün terimi ve senkron preset; açılışta bütün register'lar düşük. ATF16V8 / ATF750 ayrıntısı doğrulanmadı. | RST-23 | [M13] |
| AT40K, AT6000, FPSLIC (AT94K) | SRAM FPGA (Atmel); durdurulmuş | Ayrıntı doğrulanmadı. | genel kurallar | — |

### 5.3 Diğer üreticiler (ikincil hedef)

**AMD / Xilinx.** AMD senkron reseti tercih eder; DSP ve blok RAM register'larının yalnızca senkron
reseti vardır, asenkron reset bunların çıkarımını engeller [A1][A2]. Konfigürasyon sonunda her
register bilinen değerdedir; yalnızca açılış için global reset gerekmez [A4]. Bu standart RST-11
sayesinde (veri yolu ve RAM çıkışı resetsiz) AMD'de de çalışır; bedeli kontrol yolunda asenkron
reset kullanılmasıdır.

**Lattice ECP5 / MachXO2.** Slice'taki set / reset mantığı senkron ya da asenkron olarak
programlanır [L1][L2]; bu standart ek bedel olmadan uygulanır.

## 6. İstisnalar

Bir kurala uyulamıyorsa istisna kodda ve değişiklik açıklamasında yazılır:

- kural kimliği,
- neden (aile kısıtı, üçüncü parti kod, zamanlama sonucu),
- kapsam (hangi modül / register'lar),
- riskin nasıl kapatıldığı.

Tipik istisnalar: değiştirilmeden kullanılan üçüncü parti IP; senkron reset zorunlu olan
primitifler (DSP, RAM çıkış register'ı); ürün terimli CPLD'de global clear pinine doğrudan bağlanan
dış reset (RST-23). Hyperflex ailelerinde RST-22'ye göre senkron resetlenen bloklar istisna değildir.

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
- [ ] Köprü flip-flop'ları korunmuş ve Quartus'ta senkronlayıcı olarak tanıtılmış (RST-24).

Araç:

- [ ] Quartus Design Assistant: `RES-50001`, `RES-30007`, `RES-30010`, `RES-50101`, `RDC-50001`
      temiz ya da gerekçeli istisna (Hyperflex'te ayrıca `RES-50005`).
- [ ] Hedef aile Bölüm 5'te bulundu; satırdaki ek kurallar uygulandı (SDM ailelerinde Reset Release
      IP, Microchip flash ailelerinde `CORERESET_PF` / `CoreResetP`, RTG4 / ProASIC3 ailelerinde
      global reset ağı, CPLD / SPLD'de RST-23 seçimi yazılı).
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
  https://www.intel.com/content/www/us/en/docs/programmable/683539/25-1-1.html
- [I21] Agilex 3 Configuration User Guide — *Understanding the Reset Release IP*.
  https://www.intel.com/content/www/us/en/docs/programmable/847422/25-1/understanding-the-reset-release-ip-.html
- [I22] Agilex 5 Logic Array Blocks and Adaptive Logic Modules User Guide — *Clear Logic Control*.
  https://www.intel.com/content/www/us/en/docs/programmable/813159/current/clear-logic-control.html
- [I23] Hyperflex Architecture High-Performance Design Handbook — *Initial Conditions and Hyper-Registers*.
  https://www.intel.com/content/www/us/en/docs/programmable/683353/24-3/initial-conditions-and-hyper-registers.html
- [I24] Arria 10 Core Fabric and General Purpose I/Os Handbook — *LAB Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683461/current/lab-control-signals.html
- [I25] Stratix V Device Handbook — *LAB Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683665/current/lab-control-signals.html
- [I26] Arria V Device Handbook — *LAB Control Signals*.
  https://intel.com/content/www/us/en/docs/programmable/683213/current/lab-control-signals.html
- [I27] Cyclone V Device Handbook — *LAB Control Signals*.
  https://intel.com/content/www/us/en/docs/programmable/683375/current/lab-control-signals.html
- [I28] Cyclone 10 LP Core Fabric and General Purpose I/Os Handbook — *LAB Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683777/current/lab-control-signals.html
- [I29] MAX 10 FPGA Device Architecture — *LAB Control Signals*.
  https://intel.com/content/www/us/en/docs/programmable/683105/current/lab-control-signals.html
- [I30] Cyclone 10 GX Device Design Guidelines — *Register Power-Up Levels and Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683703/17-1/register-power-up-levels-and-control-signals.html
- [I31] Altera — *Device Documentation and Resources* (güncel / olgun / durdurulmuş aile listesi).
  https://www.altera.com/design/devices/resources
- [I32] Altera — *Altera Extends FPGA Product Lifecycle Support to 2045*.
  https://www.altera.com/newsroom/news/press-release/altera-extends-fpga-product-lifecycle-support-2045
- [I33] Design Recommendations — *Identifying Synchronizers for Metastability Analysis*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/24-2/identifying-synchronizers-for-metastability.html
- [I34] Quartus Prime Pro Edition User Guide: Design Compilation — *Preserving Registers During Synthesis*.
  https://www.intel.com/content/www/us/en/docs/programmable/683236/24-1/preserving-registers-during-synthesis.html
- [I35] Stratix 10 Embedded Memory User Guide — *Asynchronous Clear and Synchronous Clear*.
  https://intel.com/content/www/us/en/docs/programmable/683423/24-2/asynchronous-clear-and-synchronous-clear.html
- [I36] Agilex 7 Embedded Memory User Guide — *Asynchronous Clear and Synchronous Clear*.
  https://intel.com/content/www/us/en/docs/programmable/683241/24-3/asynchronous-clear-and-synchronous-clear.html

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
- [M5] Libero Macro Library User Guide — *Sequential Logic* bölümleri (SLE: `ALn`, `ADn`, `SLn`, `SD`, `EN`; SmartFusion2 / IGLOO2 flip-flop'larının bilinen durumda açılmadığı notu); PolarFire Fabric User Guide — *Logic Element*.
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-385D2758-AD2F-4D6B-AA94-F811A52ADE0D.html
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-385D2758-AD2F-4D6B-AA94-F811A52ADE0D_2.html
  https://onlinedocs.microchip.com/oxy/GUID-A24E5843-5F7D-4E27-982B-8490F03A92EB-en-US-8/GUID-5C066C4C-7B48-468A-A652-BA1BFB619243.html
- [M6] Microchip blog — *Make the Most of Rad-Hard RTG4 FPGAs with the Right Approach to Timing and Resets*.
  https://www.microchip.com/en-us/about/media-center/blog/2022/rad-hard-rtg4-fpgas
- [M7] Microchip — *Cost-Optimized PolarFire Core FPGAs and SoCs*.
  https://www.microchip.com/en-us/about/news-releases/products/cost-optimized-polarfire-core-fpgas-and-socs-from-microchip
- [M8] SmartFusion2 / IGLOO2 — *Power-Up to Functional Time Sequence* (`POWER_ON_RESET_N`).
  https://onlinedocs.microchip.com/oxy/GUID-199548F4-607C-436B-80C7-E4F280C1CAD2-en-US-1/GUID-42278260-586C-4758-AFC8-526F8D11A76F.html
- [M9] Microchip AC380 uygulama notu (ProASIC3 / IGLOO flip-flop açılış durumu).
  https://www.microchip.com/content/dam/mchp/documents/FPGA/ApplicationNotes/ApplicationNotes/lpf_ac380_an.pdf
- [M10] ProASIC3 / IGLOO Fabric — *VersaTile* (asenkron clear / preset, VersaNet).
  https://onlinedocs.microchip.com/oxy/GUID-D4B0B980-06B2-4775-9723-AB191BC4A430-en-US-1/GUID-0FBCD891-5925-4E55-AC49-7D16BB28D6EC.html
- [M11] RTAX-S / SL / DSP — *Power-On Reset and Brown-Out FAQs*.
  https://www.microchip.com/content/dam/mchp/documents/FPGA/ProductDocuments/SupportingCollateral/rtax_power_on_reset_brown_out_faqs_v2.pdf
- [M12] ATF15xx CPLD — *Macrocell* (asenkron reset seçimi, `GCLR`, VCC açılış reseti).
  https://onlinedocs.microchip.com/oxy/GUID-F1454631-FFF9-4807-A296-41526776DBA8-en-US-1/GUID-D393E747-3A6A-425F-94F1-952EA7BEEF92.html
- [M13] ATF22V10C / ATF22V10C(Q)Z Data Sheets (asenkron reset ürün terimi, senkron preset, açılış reseti).
  https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/doc0735.pdf
  https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/doc0778.pdf
- [M14] Microchip — *FPGA and PLD Product Overview*.
  https://onlinedocs.microchip.com/oxy/GUID-A4E7650B-AAE4-440A-A626-D12A92072872-en-US-2/GUID-63B3B976-E4DF-4457-975E-4662AB6CD7B2.html
- [M15] Microchip — *SynplifyPro and Identify* (`syn_preserve`, `syn_safe_cdc`).
  https://onlinedocs.microchip.com/oxy/GUID-6D5A3EB1-09CD-431F-A7E9-7BD72B0D029B-en-US-4/GUID-931ED28B-B7E9-4CC9-B8A1-7D5326B9A9E0.html
- [M16] AN4829 — *RTG4 Radiation Mitigated Clock and Reset Network Usage* (eski adı AC463).
  https://microchip.com/en-us/application-notes/an4829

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
- [X2] Intel destek makalesi — MAX II / MAX 7000 register açılış durumu.
  https://intel.com/content/www/us/en/support/programmable/articles/000077577.html
- [R1] Arm — AMBA AXI Protocol Specification (IHI 0022), *Reset* (`ARESETn`).
  https://developer.arm.com/documentation/ihi0022/latest
- [C1] C. E. Cummings, D. Mills, S. Golson — *Asynchronous & Synchronous Reset Design Techniques — Part Deux*, SNUG Boston 2003.
  https://docenti.ing.unipi.it/~a011468/didattica/SE/Ppt/CummingsSNUG2003Boston_Resets.pdf
- [N1] NASA Office of Logic Design — *Design Guidelines and Criteria for Space Flight Digital Electronics: Reset*.
  https://klabs.org/DEI/References/design_guidelines/nasa_guidelines/reset/reset.htm
