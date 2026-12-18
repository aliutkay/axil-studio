# Değişiklik günlüğü

Geliştirme aşamaları: **early-alpha → alpha → beta → release**. AXIL Studio'nun tek bir sürümü vardır
(`axil_studio/__init__.py` → `APP_VERSION`). Eski bölümlerdeki araç sürümü tabloları tarihçe olarak duruyor.

**Sürüm kuralı**
- Uygulamanın tek bir sürümü vardır (0.1.19'dan itibaren araçların ayrı sürümü yok).
- Sürüm yalnızca uygulama yollarını değiştiren commit'lerde (`axil_studio/`, `studio.py`, `ips/`, `hdl/`,
  `generators/`, `interfaces/`, `requirements.txt`) 0.0.1 artırılır; `docs/`, `tests/`, `.github/`,
  `.githooks/`, `scripts/`, `examples/` ve konumu ne olursa olsun `*.md` ve `*.log` (kanıt kayıtları) dosyaları sürümü artırmaz
  (ör. `ips/uart/docs/README.md`). `.githooks/pre-commit` bunu kendiliğinden yapar
  (`git config core.hooksPath .githooks` ile etkinleştir).
- `0.0.x`: düzeltme ve küçük değişiklik · `0.x.0`: yeni özellik · aşama değişimi (alpha, beta …) ayrıca duyurulur.
- Sürüm artan her commit için bu dosyaya `## early-alpha <sürüm> — <başlık>` bölümü eklenir ve
  `early-alpha-<hub sürümü>` etiketi atılır; sürümün değişmediği commit'ler için `## (sürüm değişmedi) — <başlık>`
  bölümü eklenir.
- early-alpha boyunca eski dosya biçimleriyle geriye dönük uyumluluk yoktur; alpha'dan itibaren sağlanır.



## early-alpha 0.1.142 — Register Map & IP Editörü yerleşim ve boyut kararlılığı

- **Pencere ve adım kayması (`ip_editor.py`):** `SourceStep` ve `Inspector` gövdeleri
  `QScrollArea` içine alındı; `SourceStep`'in tüm pencere minimum yüksekliğini `1170 px`'e
  taşırması ve `InterfaceStep`'te port tıkladıkça sağ `Inspector` kutusunun aşağı/yukarı
  sıçraması (`446 → 401 → 455 px`) giderildi (`Inspector` sabit `368 px` genişlikte
  tam yüksekliğe oturdu). `CheckStep` hata listesi ve parametre şeridi kaydırılabilir yapıldı.
- **Register / alan tıklama kaymaları (`regmap.py`):**
  - `reg_sub`, `reg_title`, `blk_state`, `desc_lbl` ve `lock_banner` etiketlerinde
    `SizePolicy.Ignored` kullanıldı; uzun açıklamalar artık `BitMap` ve sütunları itmiyor
    (tam metin ipucunda kalır).
  - Register / blok geçişi temiz bir `QStackedWidget` (`_detail_stack`) içine alındı.
  - `FieldsTree` sütun genişlikleri spec yüklenirken bir kez sınırlı aralıklarla (`_size_field_columns`)
    hesaplanıyor; register değiştirdikçe sütunların titremesi (`0 px` sapma) giderildi.
  - `RegTree` sütunları `Interactive` sabit başlangıç genişliklerine geçirildi; `place_btn` /
    `place_new_btn` metinleri kısaltılarak (`Yerleştir (N)`) satır seçildiğinde sağ panelin
    ani genişlemesi (`406 → 688 px`) önlendi.
- **Doğrulama:** `tests/test_unified_ip.py::test_regmap_ui_geometry_stability` eklendi.

## early-alpha 0.1.141 — Birleşik IP Editörü arayüz iyileştirmeleri (Faz 2)

- **Tek birleşik editör akışı (`regmap.py`, `ip_editor.py`):** 0 çekirdekli salt register haritaları
  ve çoklu çekirdekli/kompozit IP'ler artık tek ortak 4 adımlı `IpSteps` rayı üzerinde açılıyor
  (0 çekirdekli haritalar doğrudan `Registers` adımında başlar); çift menü öğeleri
  (`New register map`, `Add a core…`, eski `PortImportDialog` / `Import ports…`) kaldırıldı.
- **Kütüphaneden kompozit blok seçici (`AddBlockDialog`, `BlockValuesDialog`, `library.py`):**
  Açık IP Kütüphanelerinden (`.axlib.json`) bağlı veya gömülü (`detached`) blok ekleme ve blok
  parametre ifadelerini (`values`) düzenleme desteği eklendi; aynı kütüphaneye kaydedilen kompozit
  IP'lerdeki öz-referanslı doğrulama döngüsü `IPLibrary.load(..., verify=False)` ile önlendi.
- **Çoklu VHDL çekirdeği (`SourceStep`, `InterfaceStep`):** `SourceStep` içine `Additional cores`
  (`cores[]`) ekleme/çıkarma desteği eklendi; `InterfaceStep` ve `suggestions` artık ek kullanıcı
  çekirdeklerinin port rollerini içe aktarılan kütüphane bloklarından bağımsız şekilde düzenleyebiliyor.
- **Canlı parametre önizleme & formül düzenleme (`regmap.py`, `dialogs.py`):** Parametrik
  IP'lerde `Registers` sayfasının salt okunur kilidi kaldırıldı; üstteki canlı `PREVIEW` çubuğu
  ve `RegDialog` / `FieldDialog` içindeki formül/koşul (`offset`, `count`, `stride`, `lsb`, `width`,
  `if`) alanlarıyla doğrudan arayüz üzerinden düzenleme yapılabiliyor.

## early-alpha 0.1.140 — Birleşik IP çekirdek mimarisi (Faz 1)

- **Yol taşıma (`axil_studio/core/sources.py`):** `rebase_regspec(d, from_dir, to_dir)` eklendi;
  `core.sources`, `cores[].sources`, `blocks[].src`, `blocks[].library` ve iç içe gömülü `blocks[].def`
  yolları proje ↔ kütüphane ↔ dosya arası kaydederken otomatik güncellenir.
- **Kompozit ve kütüphane blokları (`axil_studio/core/ipwrap.py`):** `load_block` gömülü (`def`),
  kütüphane bağlı (`library`+`ip`(+`version`)) ve dosya bağlı (`src`) blokları destekler; çoklu
  çekirdek `cores[]`, blok içi slice ifadeleri (`[8*i+7:8*i]`) ve alt-çekirdek bağlantıları çözüldü.
  Yeni yardımcılar: `elaborate_spec`, `to_ipblock`, `block_from_entry`.
- **Instance başına elaborasyon (`model.py`, `axilgen.py`, `cheader.py`):** `Project.definition_of`
  ve `axilgen.spec_from_ipblock` aynı `IPDefinition`'dan üretilen örnekleri `hdl_gen["blocks"][inst.name]`
  parametreleriyle ayrı ayrı elabore eder; `cheader.gen_system_header` farklılaşan örnekler için
  ayrı `<INST>_*_OFFSET` makroları üretir.
- **Doğrulama ve arayüz köprüsü (`filecheck.py`, `library.py`, `project.py`, `regmap.py`, `ip_library.py`):**
  `filecheck.check_regspec` parametrik ve kompozit tanımları doğrulayacak şekilde genişletildi;
  `regmap.py` ve `ip_library.py` artık `IPDefinition` şablonlarını proje, kütüphane (`.axlib.json`)
  ve şablon dosyalarında kayıpsız açıp kaydediyor.
- **Dokümantasyon ve testler:** `docs/ARCHITECTURE_UNIFIED_IP.md` ve `tests/test_unified_ip.py`
  eklendi; `axil_studio/i18n/tr.json` çevirileri tamamlandı ve GHDL `--std=93` elaborasyon dahil
  testler + `scripts/i18n_check.py` geçirildi.

## early-alpha 0.1.139 — Tam VHDL-93 dışa aktarım (cmd_seq, hexbus) ve örnek temizliği

- **hexbus VHDL-93 dışa aktarımı:** `generators/hexbus_axil_top/axil-generator.json` içindeki `source`,
  `sources`, `vhdl_source`, `vhdl_pk` ve `vhdl_sources` yolları `hdl/vhdl/hexbus/` altındaki 13 VHDL-93
  dosyasına derleme sırasıyla geçirildi (`rxuartlite.vhd` .. `hexbus_axil_top.vhd`, `hexbus_axil_top_pk.vhd`).
- **cmd_seq VHDL-93 dışa aktarımı:** `axil_studio/core/sources.py` (`CMD_SEQ_SOURCES`), `cmdseq.py`
  (`_vhdl_entity`, `pk_wrapper`, `instance_template`, `template_name`, `write_templates`) ve `export.py`
  VHDL-93 çıkışına geçirildi (`cmd_seq_core.vhd`, `cmd_seq.vhd`, `<alt_sistem>_cmd_seq_pk.vhd`,
  `<alt_sistem>_cmd_seq_inst.vhd`).
- **HDL Generator arayüz temizliği:** `axil_studio/tools/hdl_generator.py` içindeki eski Verilog/`iverilog`
  testbench çalıştırma düğmesi ve ilgili kodlar kaldırıldı.
- **Tek örnek proje:** Eski/tekrarlı örnek projeler (`examples/gpio_demo.axproj.json`, `examples/gpio_leds_*.axcfg.json`,
  `examples/cmd_seq/`, `examples/cmd_seq_led_fade/`, `examples/cmd_seq_loopback/`,
  `examples/cmd_seq_rs485/{hdl,sim}`) ve eski simülasyon testleri kaldırıldı; tek örnek olarak
  `examples/cmd_seq_rs485/` bırakılıp README'si güncellendi, `cmd_seq_demo.axproj.json` test fikstürü
  olarak `tests/data/` altına taşındı.
- **Doğrulama:** Hedeflenen testler 287 passed, 0 failed (`examples/cmd_seq_rs485` tam VHDL dışa aktarımı
  `ghdl -a --std=93 -Wall` ve `ghdl -e --std=93` ile tüm üst entity'lerde hatasız); `i18n_check.py`: 0 eksik.


## early-alpha 0.1.138 — Register Map Editor ve IP editörü düzeltmeleri

- **Unplaced akışı:** `Interface` adımında bir çekirdek portuna `Field` (Register) rolü verildiğinde artık otomatik
  register açılmıyor; port (32 bitten genişse 32-bit parçalara bölünerek) `Unplaced bit fields` listesine ekleniyor
  (`FieldSpec.core_port`). Kullanıcı alanı bir register'a sürükleyip yerleştirdiğinde `connect` bağlantısı
  kendiliğinden kuruluyor; alan `Unplaced`'a geri çekildiğinde bağlantı korunarak `unplaced` durumuna dönüyor.
- **Silme ve yeniden ekleme senkronu:** `Registers` adımındaki her düzenleme (register/alan ekleme, düzenleme,
  yeniden adlandırma, taşıma, silme, `Unplaced` silme/temizleme, Undo/Redo) artık `template` tanımını ve IP
  adımlarını anında güncelliyor. Bir register, bit alanı veya `Unplaced` öğesi silindiğinde bağlı çekirdek portu
  (giriş ve çıkış dahil) `Interface` adımında temizce `Unassigned` durumuna dönüyor ve yeniden eklenebiliyor;
  `Open` olarak işaretlenen çıkışlar ayrı tutuluyor.
- **Kaynak dosyası, parametre ve kayıt düzeltmeleri:** Kaynak dosya silinip/değiştirilip yeniden eklendiğinde eski
  entity ve bağlantılar temizleniyor. Bir generic `IP parameter` yapıldığında register'larda formül yoksa `Registers`
  sekmesi kilitlenmiyor (`regtemplate.has_register_formulas`); generic `Default`/`Fixed`'a döndürülünce kullanılmayan
  parametre temizleniyor. `Save as… → File` artık tüm IP tanımını (`core`, `pins`, `connect`, `unplaced`) koruyarak
  kaydediyor.
- **Veri kaybı ve arayüz düzeltmeleri:** `RegDialog` ve `FieldDialog` SystemRDL özelliklerini, `mirror` ve `core_port`
  bilgilerini koruyor (`W1S`/`W1T`/`RS` reset, `W0C`/`RC` irq destekleniyor). Mirror'lanmış block silindiğinde yerel
  register'lar silinmiyor; composite block varken yeni yerel register'lar block adres alanının altında açılıyor;
  `Table` görünümü, çoklu seçim satır ikonları (`ui.tree_row_actions`) ve kilitli block menüleri düzeltildi.
- Testler (`tests/test_ip_editor.py`): yeni unplaced akışı ve tüm düzeltmeler için regresyon testleri eklendi
  (`pytest`: 919 passed, 0 failed; `i18n_check.py`: 0 eksik).

## early-alpha 0.1.137 — hexbus reset dönüşümü (3.5b) birleşik dala alındı

- 13 hexbus modülü RST-01 stilinde (`rst_n` / `S_AXI_ARESETN` asenkron, `i_reset` senkron protokol reseti,
  ilk değer yok); 1:1 sürüm `hdl/vhdl/hexbus/ref/` altında V3 altını (`hexbus_reset_v3.py`).
- Libero V8 için kurallara uygun iki elle düzeltme: hbidle'da sayaç kendi 30 bit artırmasıyla (LUT 36→8;
  1:1'de 7), hbauto'da `period_cnt` için tek ortak azaltıcı (`period_src` / `period_dec`; üst modül ARI1 254→222).
  hbauto / hbidle / rxuartlite tek başına FF, ARI1, RAM eşit. `hexbus_axil_top`: RAM eşit; DFF 661→660 ve
  ARI1 219→222 yalnız Synplify eşlemesi (txuartlite `baud_counter`'ın sabit üst biti, ARI1 üzerinde bir
  karşılaştırma ve bir çoklayıcı) (`hdl/vhdl/hexbus/libero.log`).
- V3: üst modül 4 / 4 kanıtlı, hbidle BOUNDED(512), hbauto 3 / 3 BOUNDED(32); 5 / 5 mutasyon yakalandı.
- Dışa aktarım hexbus için şimdilik Verilog (VHDL'ye bağlanması açık iş, `docs/HANDOFF.md`).

## early-alpha 0.1.136 — klasör düzeni (VHDL blok klasörleri)

- `ips/uart/vhdl`, `ips/axilgpio/vhdl`, `ips/axilgpio/core`, `hdl/vhdl/interconnect`, `hdl/vhdl/cmd_seq`:
  kökte yalnız dağıtılan dosyalar; kanıt betikleri `verif/`, kayıtlar (`sweep`, `libero`, `v3_run`) `reports/`
  altında. `ref/` (1:1 altın) yerinde.
- Çift `ips/uart/vhdl/skidbuffer.vhd` kaldırıldı; her yer `hdl/vhdl/common/skidbuffer.vhd` kullanıyor.
- Yol başvuruları (testler, betikler, belgeler, VHDL başlık yorumları) güncellendi; VHDL mantığı değişmedi.
  hexbus, `hdl/v2005` ve `hdl/cmd_seq` sonraki kısımda.

## early-alpha 0.1.135 — yalnız VHDL dışa aktarım

- Uygulama artık bitmiş araçların VHDL sürümlerini dağıtıyor: UART (`ips/uart/vhdl`), GPIO, interconnect
  (`addrdecode`, `axilxbar`, `skidbuffer`), `reset_bridge`, axilgen / xbargen VHDL çıktıları ve IP sarmalayıcıları.
- Dil seçimi kalktı (`hdl="verilog"|"vhdl"` uygulama yolundan çıkarıldı). VHDL'si henüz dağıtılmayan cmd_seq ve
  hexbus Debug Bridge kendiliğinden Verilog olarak gidiyor. Verilog üreticileri yalnız kanıt ve altın
  karşılaştırmaları için duruyor.
- Manifestler (`axil-ip.json`, `*.axlib.json`, üreteç tanımları) ve örnek projeler VHDL dosyalarını listeliyor;
  dışa aktarılan VHDL, WSL'de `ghdl -a --std=93` ile bağımlılık sırasında uyarısız derleniyor ve üst entity'ler
  elaborate ediliyor (testlerde).

## early-alpha 0.1.134 — cmd_seq reset dönüşümü (3.4b) birleşik dala alındı

- `cmd_seq_core`, `cmd_seq`, `cmd_seq_axi4` RST-01 stilinde (asenkron reset, ilk değer yok); 1:1 sürüm
  `hdl/vhdl/cmd_seq/ref/` altında V3 altını.
- V3 (`cmdseq_reset_v3.py`): 10 setin 8'i BOUNDED(12–16); `seq_min_tmo` ve `axi4_small_ids` 30 dk sınırında
  k=15'e kadar karşı örneksiz. 4 / 4 mutasyon yakalandı (`v3_run.log`).
- Libero V8: RAM eşit. DFF 1389→1357: farkın tamamı Synplify'ın ref'teki reset'siz `pc`'yi 41 `pc_ret` FF'ye
  itmesi (yenide `pc` 9 FF); tasarımın register kümesi aynı. ARI1 +1 / −3 farkı sahip tarafından şimdilik kabul
  edildi, nedeni ileride incelenecek (`hdl/vhdl/cmd_seq/libero.log`, `docs/HANDOFF.md`).

## (sürüm değişmedi) — devir notu

`docs/HANDOFF.md`: durum, kurallar ve açık işler (3.4b, 3.5b) bir sonraki oturum için.

## early-alpha 0.1.133 — IP ekranları prototip görünümünde

IP tanım adımları onaylı prototipin görünümüne getirildi (yeni `axil_studio/tools/ip_widgets.py`):
- **Adım listesi:** her adımda durum rozeti (✓ / ! / numara) ve alt satır (çekirdek, port sayısı, reg, hata).
- **Source:** IP ve Generate kartları (iki seçenek satırı, üretilecek dosya adlarıyla), Files kartı
  (core / parsed, Add file…, top entity, Generics / Ports / Inputs / Outputs kutuları, Next) ve sağda
  Entity declaration paneli (dosya:satır bandıyla).
- **Interface:** sayaç çipleri ve Schematic / Table geçişi; generic'ler için Default / IP parameter / Fixed;
  her çekirdek için şema (rol etiketli port çipleri, teller, lejant) ve AXI clock & reset / Register map /
  Pins / Unassigned (block modunda Wired in HDL) grup kartları; sağda rol seçim paneli
  (Advanced…, Auto-assign, Next unassigned). Memory rolü görünür ama bu sürümde devre dışı.
  Eski bağlantı diyagramı şemayla değiştirildi.
- **Registers:** block başlık satırları (ad, gri durum etiketi, Offset sütununda taban adres, açık zemin);
  block seçilince bit haritası yerine block paneli: Reload, Base offset + Auto + bağlantı durumu + Detach,
  Base / Size / Registers / Memories / Port prefix kutuları ve Mirror düğmeli alan tablosu. Mirror,
  salt okunur kopyayı yerleşmemiş alanlara ekler; yerleştirilince block değerini okur.
- **Review:** özet kutuları (Registers, Fields, Blocks / Memories, Address space, Errors), OK / ERROR / WARN /
  INFO satırlı sorun listesi, dosya sekmeleri ve Save IP.

## early-alpha 0.1.132 — birleşik IP ekranları (Register Map Editor)

Onaylı prototip ekranları uygulamada:
- **Registers:** "Block içe al…" ile başka bir IP'nin kayıtlı register haritası bu IP'ye block olarak eklenir
  (tek AXI slave). Liste `local` ve her block için başlık satırıyla gruplanır (taban adres, boyut, durum).
  İçe alınan block'un register'ları gri ve kilitli; Detach ile burada düzenlenir, Attach ile dosyadan geri gelir.
  Block için taban adres (Auto ya da boyutun katı) ve Remove block. Block field'ında sağ tık → "Bu IP'nin bir
  register'ına mirror…": salt okunur kopya, Port sütununda `= crc.RESULT.VAL`.
- **Kaynak:** IP kartı (ad, sürüm, açıklama, arayüz) bu adıma taşındı; yanında ÜRETİM kartı:
  "Wrapper + register'lar" ya da "Register block + top iskeleti" ve top entity adı.
- **Arayüz:** her block çekirdeği kendi tablosuyla alt alta (`u_crc · crc_core`); bağlantı sütunu diğer ucu,
  bağlanmayanlar iskelet modunda "Top iskeletinde TODO".
- **Kontrol ve kaydet:** dosya sekmeleri moda göre (`<ip>_regs.vhd` + `<top>.vhd (iskelet)`); iskelet modunda
  TODO'lar hata değil bilgi.
- Erişim türleri: düzenleyici tüm türleri sunar (RW, RO, PULSE, W1C, W1S, W1T, W0C, RC, RS, CONST); lejant renk başına bir tür.
- Test verisi klasörü (`tests/data/ip/composite`) spec testinin dosya listesinden çıkarıldı.

## early-alpha 0.1.131 — birleşik IP: block'lar, mirror, top iskeleti (üretici)

- Bir IP artık başka IP'lerin kayıtlı register haritalarını block olarak içerebiliyor (`blocks`): tek AXI
  slave, tek register haritası. Block'un register'ları `<BLOCK>_<REG>` adını ve kendi taban adresini alıyor
  (verilmezse block boyutuna hizalı sıradaki adres; boyut en az 0x100, ikinin kuvveti); block'un çekirdeği
  `u_<block>` olarak, pinleri `<block>_<pin>` olarak, kendi bağlantıları da yeniden adlandırılarak geliyor.
  `detached` ile block'un register'ları yerinde düzenlenebiliyor.
- Field `mirror`: başka bir field'ın salt okunur kopyası; girişi, kopyalanan field'ı süren kaynağa bağlanıyor.
- `generate`: `wrapper` (varsayılan, her port bağlı olmalı) ya da `regs`: yalnız register block'u ve bir kez
  yazılan top iskeleti (`top`); register haritasına giden her sinyal bağlı, çekirdekler arası veri yolu
  TODO sinyali olarak kalıyor, okunur sinyal adlarıyla (`crc_clear`, `patgen_enable`).
- Çok çekirdekli wrapper: tanımın kendi bağlantı listesi çekirdekler arası teli de verebiliyor.
- `tests/data/ip/composite/` (patgen + crc), `tests/test_ipwrap.py`: yerleşim, adlar, mirror, iskelet,
  hatalar; iki mod da GHDL `--std=93 -Wall` ile analiz ve elaborate edildi.

## early-alpha 0.1.130 — IP editörü: Kaynak → Arayüz akışı, port rolleri

- Yeni IP artık tek yerden başlıyor: "Yeni IP…" önce çekirdeğin VHDL dosyasını istiyor (seç ya da sürükle);
  entity dosyadan okunuyor, elle yazılmıyor. "Çekirdek yok" ile yalnız register haritası düzenlenebiliyor.
- Adımlar 5'ten 4'e indi: Kaynak → Arayüz → Registerlar → Kontrol ve kaydet.
- Arayüz adımı: her generic için kullanım (entity varsayılanı / IP parametresi / sabit-ifade), her port için
  rol (saat, reset aktif 0/1, register, IP pini, sabit, kullanılmıyor) ve hedef. "+ yeni register" alanı
  kendisi oluşturur (çekirdek çıkışı RO, girişi RW; genişlik generic'ten). Roller bağlantı listesine
  yazılır: dosya biçimi değişmedi.
- Şema, parametreler/kontroller ve ham bağlantı tablosu açılır bölümlerde (gelişmiş kullanım).
- Üretici: `bus.areset` ucu (aktif-yüksek reset, wrapper'da `not S_AXI_ARESETN`); register haritası henüz
  kurulamıyorsa da çekirdek okunuyor.
- Başlık çubuğu: "Yeni IP…" ve "IP aç…"; içe aktarma ve "çekirdek ekle" Dosya menüsünde.

## early-alpha 0.1.129 — birleşik dala 3.5 (hexbus 1:1) eklendi

- `feature/vhdl-step-3.5-hexbus` birleştirildi; ayrıntılar aşağıda.

## (dal feature/vhdl-step-3.5-hexbus) — hexbus VHDL, 1:1 çeviri (3.5)

- `hdl/vhdl/hexbus/`: hexbus_axil_top ve hexbus_axil_top_pk için gereken 13 modül elle VHDL-93'e çevrildi
  (senkron reset ve ilk değerler korunarak; sonraki V3 adımının altın modeli).
- V1/V2 denkliği `equiv_hexbus.py --sweep`: 67/67 set, çoğu PROVEN, `hbauto` setleri BOUNDED(32) (`sweep.log`).
  6 mutasyon testi kanıtça yakalanıyor; `tests/test_hexbus_vhdl.py`.
- `hbauto`: `scan_mem` yazması reset'siz ayrı bir saat sürecinde (davranış aynı, kanıtlı); Libero raporunda
  ayrıca değerlendirilecek.

## early-alpha 0.1.128 — IP editörü: daha okunur wrapper şeması

- Bağlantı şemasında hiçbir kablo artık bir bloğun üstünden geçmiyor: pinlere doğrudan giden register
  portları çekirdeğin üstünden geçiyor, çekirdek portları bağlandığı tarafa bakıyor (register bloğu / bus
  solda, pinler sağda), bloklar arasındaki her kablonun kendi dikey yolu var, pinler bağlandığı portun
  hizasında.
- `tests/test_ipwrap.py`: GHDL'in çalıştırılabilir çıktısı artık depo köküne değil geçici klasöre yazılıyor.

## early-alpha 0.1.127 — Register Map Editor'de IP tanımı ekranları (çekirdek, parametreler, bağlantılar, kontrol)

- Register Map Editor artık bir IP'yi baştan sona tanımlar, Python yazmadan: solda adım listesi
  Çekirdek → Parametreler → Register'lar → Bağlantılar → Kontrol ve kaydet; her adımda tamam / uyarı işareti,
  adımlar arasında serbest geçiş. Parametresiz, IP anahtarı olmayan register haritası eskisi gibi tek sayfa açılır.
- Çekirdek: VHDL kaynak dosyaları seçilir, entity okunur; generic'ler (tip, aralık, varsayılan) ve portlar
  (yön, tip) gösterilir, her generic'e ifade verilir (generic map).
- Parametreler: parametre (isim, tip int / bool, min, max, varsayılan, açıklama), türetilen değer ve kontrol
  (ifade, İngilizce / Türkçe mesaj) tabloları.
- Bağlantılar: tabloda düzenlenir (uç noktalar açılır listeden), canlı ve salt okunur sarmalayıcı şeması
  (AXI solda, register bloğu, çekirdek, pinler sağda; bir tele tıklamak satırını seçer). "Önerileri uygula"
  bağlanmamış çekirdek portlarını isimle bağlar (bus saati / reset, `i_`/`o_<register>_<alan>`), kalanları IP pini yapar.
- Kontrol ve kaydet: önizleme değerleriyle IP üretilir; hatalar / uyarılar listelenir, üretilen AXI sarmalayıcı ve
  register bloğu VHDL'i salt okunur gösterilir; "IP olarak kaydet" tanımı tüm anahtarlarıyla dosyaya yazar.
- "Çekirdek ekle…" düz bir register haritasını çekirdekli IP'ye çevirir.
- Şablon (parametreli) haritalar açılınca register'lar önizleme değerleriyle gösterilir; formülle verilen değerler
  henüz editörde düzenlenemez (salt okunur, açıklama şeridiyle). Projeye / kütüphaneye IP tanımı kaydetme henüz yok.

## early-alpha 0.1.126 — IP'nin AXI wrapper'ı: register bloğu + çekirdek, tanımdan üretim (D13, D14)

- Sahibin kararı (D14): register bloğu ile çekirdek arasındaki kablolar örnek başına üretilen ayrı bir üst
  blokta (yalnızca kablo); kullanıcıya tek bir "AXI wrapper" olarak görünür. Her IP'nin tek çekirdek
  entity'si var, mantık çekirdekte. IP'nin tamamı register editöründen ayarlanıp IP olarak kaydedilecek,
  Python yazılmadan; ekranlar yapılmadan önce sahibe gösterilecek.
- `axil_studio/core/ipwrap.py` (yeni): IP tanımından (register haritası şablonunun içinde: parametreler,
  türetilmiş değerler, kontroller, çekirdek entity'si ve generic'leri, pinler, bağlantılar) bir örnek
  üretir: `<örnek>_regs` register bloğu ve onu çekirdekle birleştiren `<örnek>` AXI wrapper'ı. Çekirdeğin
  generic'leri ve portları VHDL entity'sinden okunur. Bağlantılarda bit dilimi, sabit, koşul ve kanal
  dizisi (`count`, `{i}`) var. Kontroller (her biri mesajlı): her giriş ve çıkış pini sürülüyor, her bit bir
  kez; yön, genişlik, ad, sabit, generic aralığı; kullanılmayan çıkışlar uyarı. Bütün bir porta giden kaynak
  doğrudan port map'e yazılır (saatte simülasyon delta gecikmesi olmaz).
- GPIO bu biçimde tanımlandı (`ips/axilgpio/core/axilgpio_regs.regspec.json`). Üretilen VHDL wrapper,
  axilgpio.v'ye eşit olduğu kanıtlı GPIO pilotunun üst bloğuyla reset sonrası clock clock eşit: 5 / 5 set
  (sınırlı, 12 clock), 4 / 4 kablolama hatası yakalandı (`ips/axilgpio/core/top_eq.py`); üretilen VHDL
  katı VHDL-93.
- Register haritası şablonlarında türetilmiş değerler de ifadelerde kullanılabiliyor.
- Test: `tests/test_ipwrap.py`.

## early-alpha 0.1.124 — birleşik dala 3.4 1. kısım eklendi

- `feature/vhdl-step-3.4-cmdseq` (cmd_seq 1:1 VHDL, V1 / V2, Libero raporu) birleşik dala alındı.

## (dal feature/vhdl-step-3.4-cmdseq, 0.1.119) — cmd_seq VHDL, 1:1 çeviri (3.4, 1. kısım)

- `hdl/vhdl/cmd_seq/` (yeni): `cmd_seq_core`, `cmd_seq`, `cmd_seq_axi4` VHDL-93'e elle, 1:1 çevrildi
  (Verilog'un senkron reseti ve ilk değerleri korunarak; bu sürüm reset dönüşümünün altın referansı).
- Denklik (`hdl/vhdl/cmd_seq/equiv_cmdseq.py`): V1 10 / 10, V2 48 / 48 parametre seti sınırsız kanıtlı
  (üç entity, bileşimsel); 3 / 3 hata enjeksiyonu yakalandı (ALU, generic map, bellek yazma önceliği);
  `ghdl --std=93 -Wall` temiz.
- Kaynak koruması: PolarFire'da Yosys, Verilog register dosyasının okuma mux'larını `MX4`'e, GHDL'den
  gelen aynı yapıyı CFG LUT'larına eşliyor (Verilog dizisi Yosys'ta bellek olarak, VHDL dizisi ayrı
  register + `$bmux` olarak geliyor). Sahibin kararı: patlama korumasında her `MX4` 2 LUT sayılır;
  asıl karşılaştırma Libero raporuyla yapılır. FF ve RAM eşit; Cyclone V LUT farkı %2–5.
- Libero (Synplify Pro, PolarFire MPF100T, varsayılan generic'ler): LUT farkı %1–2 (Yosys'taki `MX4` farkı
  Libero'da yok), FF ve RAM eşit veya çok yakın; `cmd_seq` sarmalayıcısında VHDL %20 fazla carry hücresi (ARI1)
  kullanıyor: fazlanın tamamı CSR okuma mux'ı için Synplify'ın ARI1'i geniş mux olarak kullanması (LUT4
  karşılığında azalıyor, aritmetik eşit); kod değiştirilmedi. Rapor: `hdl/vhdl/cmd_seq/libero.log`.
- Test: `tests/test_cmdseq_vhdl.py`; 1:1 dosyalar reset dönüşümüne kadar `tests/test_vhdl_rules.py`'de
  bekleyen listede.

## early-alpha 0.1.123 — birleşik dala 3.3 2. parti eklendi

- `feature/vhdl-step-3.3-axilgen-vhdl` (axilgen VHDL çıktısı, tüm özellikler) birleşik dala alındı.

## (dal feature/vhdl-step-3.3-axilgen-vhdl, 0.1.119) — axilgen VHDL çıktısı, 2. parti: tüm özellikler (3.3)

- `axil_studio/core/axilgen_vhdl.py`: 2. partinin özellikleri de VHDL üretiyor: sayaçlar (artırma /
  azaltma değerleri, doyum, eşikler, taşma), geniş register'lar (64 / 128 bit) ve yazma / okuma
  tamponları, tampon tetikleri, dış register'lar, bellek pencereleri. Artık her axilgen özelliğinin VHDL
  çıktısı var.
- Denklik (`scripts/axilgen_vhdl_eq.py`): 15 harita x 4 ayar = 60 / 60, VHDL çıktısı V5 ile kanıtlı Verilog
  çıktısına reset bırakıldıktan sonra clock clock eşit (sınırlı: 16 clock; skid buffer'lı `sparse` 12,
  `wide` / `trig` 8, çünkü 16 clock 30 dakikayı aşıyor); 10 / 10 hata enjeksiyonu yakalandı. Miter,
  senkronlayıcı girişlerinin reset çevresinde boşta olduğunu varsayar (VHDL senkronlayıcıları resette 0'lanır,
  Verilog'unkiler resetlenmez) ve OPT_LOWPOWER kapalıyken okuma verisini yalnızca RVALID varken karşılaştırır.
- Testler: `tests/test_axilgen_vhdl.py`, `tests/test_axilgen_vhdl_eq.py` genişletildi.
## early-alpha 0.1.122 — GPIO çekirdeği VHDL (3.3b pilotu)

- `ips/axilgpio/core/axilgpio_core.vhd` (yeni): GPIO çekirdeği VHDL-93'te, yeni reset biçiminde (asenkron
  aktif-düşük `i_reset_n`, ilk değer yok): iki clock'luk giriş senkronlayıcısı (Libero / Quartus koruma
  öznitelikleriyle), ACTIVE = MASK and CHANGED, bir clock gecikmeli kesme pini.
- Kanıt (`ips/axilgpio/core/core_eq.py`): reset bırakıldıktan sonra Verilog çekirdekle (pilotun işlem
  düzeyi kanıtında kullanılan) her clock'ta eşit, NIN = 1 / 5 / 32 için k-induction ile kanıtlı; 4 / 4
  hata enjeksiyonu yakalandı; GHDL `-Wall` temiz, V4 kuralları temiz. Test: `tests/test_gpio_core_vhdl.py`.

## early-alpha 0.1.121 — register haritası şablonları, örnek başına çözme (D13)

- Sahibin kararı (D13): yalnızca VHDL, uygulamada dil seçimi yok; HDL Generator her IP örneği için register
  haritasından VHDL sarmalayıcıyı üretir ve çekirdeğin generic'lerini örneğin ayarlarından doldurur;
  üreteç betikleri yalnızca değer hesaplar.
- `axil_studio/core/regtemplate.py` (yeni): ayara bağlı register haritası (kanal sayısı, bit genişliği …)
  için şablon. Register spec'e isteğe bağlı eklemeler: `parameters` (ad, aralık, varsayılan, `int` /
  `bool`), register ve alanda `if`, register dizileri (`count`, `stride`, adda / açıklamada `{i}`),
  sayılarda ve adlarda parametre ifadeleri (kısıtlı, güvenli değerlendirici). SystemRDL'in parametreli
  bileşenleri gibi HDL üretilmeden önce çözülür; sonuç düz bir register haritası, doğrulanır. Şablon
  olmayan register haritaları olduğu gibi kalır.
- GPIO pilotunun haritası şablon oldu (`ips/axilgpio/core/axilgpio_regs.regspec.json`, NOUT / NIN /
  DEFAULT_OUTPUT); 125 ayarda (kanıt setleri dahil) eski haritayla ve ürettiği HDL ile birebir aynı,
  yani pilotun kanıtları geçerli. `gpio_regspec.gpio_spec` artık şablonu çözüyor.
- Test: `tests/test_regtemplate.py` (GPIO eşitliği, çok kanallı dizi örneği, koşullar, çakışma, ifade
  güvenliği, parametre tanımları).

## early-alpha 0.1.120 — birleştirme: xbargen VHDL çıktısı (3.2)

- 3.2 dalı (`feature/vhdl-step-3.2-xbargen-vhdl`) birleştirildi: interconnect sarmalayıcıları VHDL olarak
  üretilebiliyor. Sahibin kararıyla dil seçeneği (`hdl="verilog"|"vhdl"`, `--hdl`) kaldırılacak; VHDL
  tek çıktı olacak (sonraki adım).

## (dal feature/vhdl-step-3.2-xbargen-vhdl, 0.1.112) — xbargen VHDL çıktısı (yol haritası 3.2)

- `axil_studio/core/xbargen.py`: `gen_xbar_vhdl` ve `gen_xbar_pk_vhdl`; interconnect sarmalayıcısı ve
  paketli `_pk` bloğu VHDL-93 olarak üretilir. Adres haritası generic: `SLAVE<j>_ADDR` / `SLAVE<j>_MASK`
  (`std_logic_vector(31 downto 0)`) birleştirilip `axilxbar`'ın `SLAVE_ADDR` / `SLAVE_MASK` generic'lerine
  verilir. Yalnızca kablolama.
- Dil seçimi: `write_xbar(..., hdl="vhdl")`, `hdlspec.generate(..., hdl="vhdl")` ve
  `axilgen --xbar ... --hdl vhdl`; varsayılan Verilog, mevcut projeler ve Verilog çıktısı değişmedi.
  Arayüzde henüz seçenek yok (ekranlar önce sahibine gösterilecek).
- Denklik (`scripts/xbargen_vhdl_eq.py`): örnek projelerin adres haritaları ve bir 2x2 harita için VHDL
  sarmalayıcı + VHDL crossbar, Verilog sarmalayıcı + Verilog crossbar ile reset bırakıldıktan sonra her
  clock'ta eşit (sınırlı, 12 clock): 9 / 9 (3'ü `_pk`), adres hatası enjeksiyonu yakalandı.
  Test: `tests/test_xbargen_vhdl.py` (V4 kuralları, GHDL, Yosys sentezi, SBY).

## early-alpha 0.1.119 — VHDL adımları tek dalda: UART 1.3 / 1.4, GPIO 2.2 / 2.3 / 2.5, interconnect 3.1

- `feature/vhdl-integration` (yeni dal): ayrı dallarda yapılan VHDL adımları 3.3'ün üstünde birleştirildi
  (UART generic'leri ve üreteç generic map'i, GPIO reset dönüşümü / paketli sarmalayıcı / V5 kanıtı,
  axilxbar VHDL'i ve reset dönüşümü). Aşağıdaki "(dal …)" bölümleri o dallardaki sürüm numaralarıyla
  yazılmış asıl kayıtlardır; numaralar bu dalın sürümleriyle çakışır, içerik değişmedi.
- Sahibin kararı (2026-12-17): bundan sonra yalnızca VHDL; HDL Generator her IP örneği için register
  haritasını örneğin ayarlarıyla çözüp VHDL sarmalayıcıyı üretir ve çekirdeğin generic'lerini doldurur.

## (dal feature/vhdl-step-2.3-gpio-generics, 0.1.114) — GPIO VHDL için AXI protokol kanıtı, V5 (yol haritası 2.5)

- `ips/axilgpio/vhdl/v5_gpio_vhdl.py` (yeni): VHDL `axilgpio` (GHDL eklentisiyle) wb2axip `faxil_slave`
  ile denetlenir (`F_OPT_ASYNC_RESET = 1`, `F_OPT_INITIAL = 0`, `async2sync`). Protokolün yanında register
  davranışı da kanıtlanır: LOAD / SET / CLEAR / TOGGLE (bayt strobe'larıyla) bir sonraki clock'ta
  `o_gpio`'yu doğru değiştirir; okumalar INDATA (2-FF senkronlayıcı modeli), CHANGED (W1C ve kenar
  yakalama), MASK, ACTIVE değerlerini döndürür; `o_int` maskeye uyar; OPT_LOWPOWER'da boştaki RDATA 0.
- Sonuç: 6 / 6 parametre setinde sınırsız kanıt (k-induction), cover'lar ulaşıldı (yazma / okuma
  yanıtları, eşzamanlı B + R, `o_gpio` değişimi, kesme); 6 / 6 hata enjeksiyonu yakalandı.
  Test: `tests/test_gpio_v5_vhdl.py`.

## (dal feature/vhdl-step-2.3-gpio-generics, 0.1.113) — GPIO VHDL paketli sarmalayıcı, generic'ler aktarılır (yol haritası 2.3)

- `ips/axilgpio/vhdl/axilgpio.vhd`: yedi generic'in tipi, aralığı ve varsayılanı kontrol edildi; hepsi
  bölüm 2'ye ve Verilog'a uygundu, değişmedi (`NIN = 32`'yi Libero'da Verilog reddediyor, VHDL kabul ediyor).
- `ips/axilgpio/vhdl/axilgpio_pk.vhd` (yeni): HDL Designer için paketli blok; REQ / RSP bit düzeni Verilog
  `axilgpio_pk.v` ile aynı, `NOUT` / `NIN` / `DEFAULT_OUTPUT` / `OPT_SKIDBUFFER` / `OPT_LOWPOWER` ve adres
  genişliği generic olarak çekirdeğe aktarılır. Yalnızca kablolama, register yok.
- Kanıt (`ips/axilgpio/vhdl/pk_equiv.py`): çekirdek ile sarmalayıcı her clock'ta eşit, 6 / 6 generic
  setinde sınırsız kanıtlı (PDR); hata enjeksiyonları yakalandı; GHDL 6 / 6 seti elabore ediyor ve aralık
  dışı değerleri reddediyor; Yosys FF sayısı çekirdekle aynı (131). Test: `tests/test_gpio_pk_vhdl.py`.

## (dal feature/vhdl-step-2.3-gpio-generics, 0.1.112) — GPIO VHDL: asenkron reset, başlangıç değeri yok (2.2)

- `ips/axilgpio/vhdl/axilgpio.vhd` `docs/RESET_STANDARD.md` ve `docs/VHDL_CODING_RULES.md`'ye göre elle,
  süreç süreç dönüştürüldü: `S_AXI_ARESETN` aktif-düşük asenkron reset (`skidbuffer` örneklerine doğrudan
  `rst_n => S_AXI_ARESETN`, ters çevrilmiş `i_reset` yok), `:=` başlangıç değeri yok, çıkış pinlerini süren
  `r_gpio` (`C_DEFAULT_GPIO`) ve `r_int` ile kontrol/CDC register'ları (`axil_awready`, `axil_bvalid`,
  `axil_read_valid`, `q_gpio`, `qq_gpio`, `last_gpio`, `toggled`, `r_mask`) asenkron reset alır;
  `axil_read_data` yalnızca `OPT_LOWPOWER` iken asenkron sıfırlanır, aksi halde resetsiz saat-süreci veri
  yoludur.
- 1:1 çeviri `ips/axilgpio/vhdl/ref/axilgpio.vhd` altına V3 altını olarak kopyalandı (dışa aktarılmaz);
  `ips/axilgpio/vhdl/equiv.py` ve `tests/test_gpio_vhdl.py` (V1 / V2) artık `ref/` dosyasını kanıtlıyor.
- V3 (`ips/axilgpio/vhdl/gpio_reset_v3.py`, `tests/test_gpio_reset.py`): skid buffer ve maske
  register'larının gözlenmeyen durumu nedeniyle tam indüksiyon kapanmadığından resetten sınırlı kanıt
  kullanıldı; 6 / 6 parametre seti geçti (12 / 8 / 16 / 16 / 10 / 16 saat çevrimi, 0 başarısız;
  `not OPT_LOWPOWER` durumunda `S_AXI_RDATA` `S_AXI_RVALID` ile nitelenir). Unutulan reset mutasyonu
  (`bvalid_proc`) yakalanıyor. PolarFire ve Cyclone V'te tüm setlerde FF sayıları birebir eşit
  (`CARRY = 0`, `RAM = 0`), 1,5x + 4 patlama koruması geçiyor.
- V4 (`tests/test_vhdl_rules.py`): `axilgpio.vhd` statik kurallardan ve `ghdl -a --std=93 -Wall`
  denetiminden hatasız geçiyor; `ref/axilgpio.vhd` `PENDING_CONVERSION` ve `DEP_OVERRIDE` listelerine
  taşındı. `ips/axilgpio/docs/README.md` ve `docs/ROADMAP_VHDL.md` güncellendi.

## (dal feature/vhdl-step-2.3-gpio-generics, 0.1.111) — interconnect VHDL reset dönüşümü (yol haritası 3.1)

- `addrdecode.vhd` ve `axilxbar.vhd` `docs/RESET_STANDARD.md`'ye göre elle dönüştürüldü: asenkron
  aktif-düşük reset (`addrdecode`'da `rst_n`, `axilxbar`'da `S_AXI_ARESETN` doğrudan; alt bloklara ters
  çevrilmiş reset yok), kontrol register'ları asenkron reset alır, veri yolu yalnızca `OPT_LOWPOWER` iken
  sıfırlanır, `:=` başlangıç değeri yok. 1:1 çeviriler `hdl/vhdl/interconnect/ref/` altında V3 referansı
  olarak kaldı (dışa aktarılmaz); V1 / V2 artık `ref/` dosyalarını kanıtlıyor.
- `hdl/vhdl/interconnect/xbar_reset_v3.py`, `tests/test_interconnect_reset.py`: V3 `addrdecode`'da 8 / 8
  parametre setinde tam indüksiyonla kanıtlandı; `axilxbar`'da indüksiyon kapanmadığı için resetten
  sınırlı kanıt: 9 / 9 set geçti (10 / 8 / 7 / 6 clock, `defaults` 5 clock, `AXIL_LONG_PROOFS=1`).
  Unutulan reset mutasyonu (`S_AXI_BVALID`) yakalanıyor. Kaynak denetimi: LUT / FF / RAM ve LUT + CARRY
  için 1,5x + 4 patlama koruması; FF sayıları eşit.
- `scripts/hdlproof.py`: V3 `qualify` çok bitlik valid vektörlerini şerit şerit karşılaştırıyor (veri
  genişliği / valid genişliği bit, valid biti 1 iken); `tests/test_hdlproof.py`'ye üç test eklendi.
- `tests/test_vhdl_rules.py`: `ref/addrdecode.vhd` `PENDING_CONVERSION`, `ref/axilxbar.vhd` `DEP_OVERRIDE`
  listesinde. UART'ın `reset_v3.py`'siyle ad çakışmasın diye interconnect betiğinin adı `xbar_reset_v3.py`.

## (dal feature/vhdl-step-2.3-gpio-generics, 0.1.110) — axilxbar VHDL-93 çevirisi (yol haritası 3.1)

- `hdl/vhdl/interconnect/axilxbar.vhd`: `hdl/v2005/interconnect/axilxbar.v` dosyasının 1:1 VHDL-93 çevirisi (`addrdecode.vhd` ve 1:1 `ips/uart/vhdl/ref/skidbuffer.vhd` ile, senkron reset ve başlangıç davranışını korur, `FORMAL` bölümü çevrilmedi). VHDL-93 kısıtı nedeniyle `SLAVE_ADDR` ve `SLAVE_MASK` 2048 bitlik sabit genişlikte generic olarak tutuldu; türetilen parametreler (`LGLINGER`, `LGNM`, `LGNS`, `NMFULL`, `NSFULL`) fonksiyonlarla sabit olarak hesaplanır.
- `hdl/vhdl/interconnect/equiv_axilxbar.py` ve `hdl/vhdl/interconnect/sweep_axilxbar.log`: V1 denkliği 9 / 9 parametre setinde (`defaults` `NM=4, NS=8, AW=32, DW=32` dahil, 265,1 sn) kanıtlandı; V2 taraması `NM=1..4 x NS=1..4` aralığında 36 / 36 seti kanıtladı (en büyük PolarFire LUT farkı +%4,2, tüm setlerde `FF` sayıları birebir eşit; sayaç/karşılaştırıcı eşlemesi nedeniyle PolarFire `ARI1` ve Cyclone V `MISTRAL_ALUT_ARITH` CARRY sayıları 26 sette farklılık gösterir).
- `scripts/hdlproof.py`: birden fazla parametreli `chparam` + `rename -top` düzeltmesi ve açık Verilog dizileriyle paketlenmiş VHDL dizilerini `equiv_make` öncesinde eşleştiren salt okunur `_array_aliases` desteği eklendi (`no_match` kullanılmadan tüm iç yazmaçlar ve çıkışlar kanıtlanır).
- `tests/test_axilxbar_vhdl.py`: V1 (`defaults` `AXIL_LONG_PROOFS=1` ile), PolarFire / Cyclone V için `LUT`, `FF`, `RAM` ve `LUT + CARRY` 1,5x kaynak koruması, katı `ghdl -a --std=93 -Wall` + `ghdl --synth` denetimi ve mutasyon testi (`test_array_alias_still_catches_a_wrong_design`).
- `tests/test_vhdl_rules.py`, `hdl/vhdl/README.md`, `docs/ROADMAP_VHDL.md`: `axilxbar.vhd` `PENDING_CONVERSION` ve `DEP_OVERRIDE` (`ref/skidbuffer.vhd`) listelerine eklendi, kaynak tablosu ve yol haritası durumu güncellendi.
## (dal feature/vhdl-step-1.3-uart-generics, 0.1.111) — üreteç VHDL generic map yazar (yol haritası 1.4)

- `axil_studio/core/vhdlparse.py` (yeni): VHDL entity / generic bölümü ayrıştırıcısı (yorumlar, çok
  satırlı generic listeleri, `std_logic_vector(N downto 0)`, `boolean`, aralıklı `integer` / `natural` /
  `positive`, varsayılanlar); 1.5'te generic düzenleme ekranı da bunu kullanacak.
- Verilog tarzı parametre değerleri (`31'd434`, `32'h000000C2`, `1'b1`, `4`) generic'in entity'deki
  tipine göre VHDL literaline çevrilir: 4'ün katı genişlikte `x"..."`, değilse tam genişlikte ikili
  dizgi, `true` / `false`, ondalık tamsayı; genişlik uyuşmazlığı ve aralık dışı değer açık hata verir.
- `generators.py`: `vhdl_generic_map`, `vhdl_inst_text`, `vhdl_block_text`, `write_vhdl_block`; üreteç
  bildirimi isteğe bağlı `vhdl_source` / `vhdl_pk` / `vhdl_sources` alır (UART'ınki eklendi). Verilog
  çıktısı ve dışa aktarım değişmedi (VHDL dışa aktarımı 1.6).
- Doğrulama: UART üretecinin 5 ayarı (varsayılan, 9600 baud + RS-485 + 1024'lük FIFO, yalnız TX + akış
  denetimi, yalnız RX, 4 telli RS-485) için üretilen VHDL GHDL'de uyarısız derlenip elabore ediliyor;
  simülasyonda register'lardan okunan generic değerleri Verilog parametreleriyle aynı.

## (dal feature/vhdl-step-1.3-uart-generics, 0.1.110) — UART VHDL generic'leri ve paketli sarmalayıcı (yol haritası 1.3)

- `ips/uart/vhdl/axiluart_phy.vhd`: `LGFLEN` artık aralıklı tamsayı (`integer range 2 to 10`, 4 - 1024
  kayıtlık FIFO); diğer sekiz generic'in tipi ve varsayılanı Verilog ile aynıydı, değişmedi.
- `ips/uart/vhdl/axiluart_phy_pk.vhd` (yeni): HDL Designer için paketli blok; `SLAVE_AXI_REQ` /
  `SLAVE_AXI_RSP` bit düzeni Verilog `axiluart_phy_pk.v` ile aynı, dokuz generic'in hepsini çekirdeğe
  aktarır (Verilog'dakinin aksine değerler sabit değil). Yalnızca kablolama, register yok.
- Kanıt (`ips/uart/vhdl/pk_equiv.py`): çekirdek ile sarmalayıcı aynı girişlerle her clock'ta eşit,
  k-induction ile 6 / 6 generic setinde kanıtlı (varsayılan + 5 farklı); 3 / 3 hata enjeksiyonu
  yakalandı; GHDL 6 / 6 seti elabore ediyor ve `LGFLEN` 1 / 11'i reddediyor; Yosys FF sayısı çekirdekle
  aynı. Test: `tests/test_uart_pk_vhdl.py`.
## early-alpha 0.1.118 — axilgen VHDL çıktısı, 1. parti: düz register'lar (3.3)

- `axil_studio/core/axilgen_vhdl.py` (yeni): `gen_vhdl(spec)` aynı register haritasından VHDL-93 sarmalayıcı
  üretir; yeni reset biçiminde: asenkron aktif-düşük `S_AXI_ARESETN`, ilk değer yok, okuma verisi yalnızca
  `OPT_LOWPOWER` açıkken resetlenir. Generic'ler `C_AXI_ADDR_WIDTH`, `OPT_SKIDBUFFER`, `OPT_LOWPOWER`.
  Bu partide: RW / RO / CONST / W1C / W1S / W1T alanlar, alias'lar, okuma / yazma strobe'ları, 2-FF giriş
  senkronlayıcıları (Libero ve Quartus koruma öznitelikleriyle), kenar / seviye kesmeleri, `hw = rw`,
  `swe`, `err_if_bad_addr` / `err_if_bad_rw`. 2. partinin özellikleri (sayaçlar, geniş / tamponlu
  register'lar, tetikler, dış register'lar, bellek pencereleri) şimdilik açık bir hata verir.
- `hdl/vhdl/common/skidbuffer.vhd`: ortak skid buffer (UART'takinin kopyası).
- Denklik (`scripts/axilgen_vhdl_eq.py`, yeni): VHDL çıktısı, V5 ile kanıtlı Verilog çıktısına reset
  bırakıldıktan sonra clock clock eşit (sınırlı, 16 clock, `sparse` 12): 8 harita x 4 ayar = 32 / 32,
  5 / 5 hata enjeksiyonu yakalandı. Bilinen ve istenen fark: VHDL senkronlayıcıları resette 0'lanır,
  Verilog'unkiler resetlenmez; resetten sonraki ilk iki clock'ta kabul edilen bir okuma farklı
  senkronlayıcı verisi döndürebilir, bu okuma karşılaştırılmaz.
- Testler: `tests/test_axilgen_vhdl.py` (V4 kuralları, GHDL analiz / elaborasyon, sentez, simülasyon) ve
  `tests/test_axilgen_vhdl_eq.py`.

## early-alpha 0.1.117 — GPIO pilotu: çekirdek + üretilen AXI tarafı (3.3b, D9) ilk kısım

- `ips/axilgpio/core/`: GPIO, ilke 8'in istediği gibi ikiye ayrıldı. Register'lar `axilgen`'in register
  haritasından (`gpio_regspec.py`) ürettiği AXI4-Lite sarmalayıcıda; çekirdek (`axilgpio_core.v`) yalnızca
  register olmayanları tutar: iki clock'luk giriş senkronlayıcısı, ACTIVE = MASK & CHANGED ve bir clock
  gecikmeli kesme pini. Harita `axilgpio.v` ile aynı: LOAD ve SET / CLEAR / TOGGLE alias'ları (W1S / W1C /
  W1T), INDATA, CHANGED (`intr bothedge`, `hw = rw`, `enable = MASK.EN`), MASK, ACTIVE; NIN = 0'da 0x10-0x1C
  LOAD'un dört alias'ı daha.
- İşlem düzeyinde denklik (`teq_gpio.py`, yeni kontrol): aynı AXI işlemleri iki IP'ye, her birine kendi
  serbest handshake zamanlamasıyla ve kendi OPT_SKIDBUFFER / OPT_LOWPOWER ayarıyla verilir; her okuma aynı
  veri ve yanıtı, boştayken çıkış ve kesme pinleri aynı. Sınırlı (24 clock) 5 / 5 parametre seti geçti,
  cover ulaşıldı, 5 / 5 mutasyon yakalandı. Daha derin koşular (28 clock ≈ 1 saat / set) ertelendi.
- V5 üretilen sarmalayıcılarda (`v5_gpio.py`): 4 parametre seti x 4 matris = 16 / 16 kanıtlandı.
- Henüz yapılmadı: IP paket biçimi ve HDL dışa aktarımı (sarmalayıcı + çekirdek); Studio'nun GPIO IP'si
  şimdilik eski `axilgpio.v`'yi üretmeye devam ediyor.

## early-alpha 0.1.116 — axilgen: harici register'lar, bellek pencereleri ve hata yanıtları (3.3b, F grubu tamamlandı)

- SystemRDL `external`: register'ı IP tutar. Erişim bir clock `o_<reg>_req` verir (`o_<reg>_req_is_wr`,
  RW alanlar için `o_<reg>_wr_data` / `o_<reg>_wr_biten`); IP `i_<reg>_rd_ack` + `i_<reg>_rd_data` /
  `i_<reg>_wr_ack` ile aynı clock'ta ya da sonra bitirir (PeakRDL-regblock gibi). 32 bit, özelliksiz RW ve RO
  alanlar; alias, strobe ve tampon yok.
- Aynı anda tek harici erişim: harici yazma ve okuma sırayla gider, diğer erişimler beklemeden sürer; yanıtlar
  sırasını korur.
- PeakRDL `err_if_bad_addr` (kullanılmayan offset) ve `err_if_bad_rw` (yazılacak bir şeyi olmayan register'a
  yazma / okunacak bir şeyi olmayanı okuma) SLVERR verir; ikisi de varsayılan olarak kapalı. HDL spec'e
  yalnızca kullanıldığında yazılır.
- V5: `ext`, `ext2`, `err` haritaları 4 / 4 parametre setinde kanıtlandı; kanıt IP'nin bir clock içinde
  yanıt verdiğini varsayar, bekleme sınırları bu bir clock kadar büyüdü. 18 mutasyonun hepsi yakalandı; Icarus
  testbench (`ext_regs`, 0 / 1 / 3 clock gecikmeli ack) 18'in 15'ini yakalıyor, eşzamanlılık durumları
  yalnızca kanıtta.
- SystemRDL `mem`: `mementries` (2'nin kuvveti, offset pencere boyutunun katı) ile harici register bir bellek
  penceresi olur; her girdi pencereye düşer, IP ayrıca girdinin byte adresini `o_<reg>_addr` ile alır
  (PeakRDL `addr`). `mem` ve `memonly` haritaları 4 / 4 kanıtlandı; 7 mutasyonun hepsi hem V5 hem Icarus
  (`mem_win`) tarafından yakalandı. Proje register haritası, C başlığı, Excel ve Debug Bridge pencereyi ilk
  girdisiyle gösterir.
- Mevcut haritaların çıktısı birebir aynı (67 golden dosyası).

## early-alpha 0.1.115 — axilgen: tetikli okuma / yazma tamponları (3.3b, D grubu tamamlandı)

- PeakRDL `wbuffer_trigger` / `rbuffer_trigger`: tampon bir girişle (`true`: `i_<reg>_wbuffer_trigger` /
  `i_<reg>_rbuffer_trigger`), başka bir register'la (en üst kelimesine yazma commit eder, en alt kelimesini
  okuma yakalar) ya da başka bir register'ın özelliksiz 1 bitlik RW, RO (sync de olabilir) veya PULSE alanıyla
  (1 olduğu sürece) tetiklenebilir.
- Tetikleyici varsa her kelime tampondan geçer, 32 bitlik register da: yazmalar tetikleyici gelene kadar
  bekler, tetikleyici son commit'ten beri yazılan byte'ları uygular (tetik clock'undaki yazma bir sonrakini
  bekler); okuma tetikleyicisi register'ın tamamını yakalar, her kelime yakalanan değeri okur.
- V5: `trig` haritası 4 / 4 parametre setinde kanıtlandı; 10 mutasyonun hepsi yakalandı. Icarus testbench
  (`trig_bufs`, 125 kontrol) 10 mutasyonun 8'ini yakalıyor; tetik clock'undaki yazma ve sync tetik alanının
  gecikmesi yalnızca kanıtta.
- Mevcut haritaların çıktısı birebir aynı (62 golden dosyası).

## early-alpha 0.1.114 — axilgen: yazma izinleri swwe / swwel (3.3b, E grubu)

- SystemRDL `swwe` / `swwel`: bus alanı yalnızca izin 1 (`swwe`) / 0 (`swwel`) iken yazar. İzin bir giriş
  (`i_<alan>_swwe` / `i_<alan>_swwel`) ya da başka bir 1 bitlik RW, RO, W1S, W1T veya RS alan olabilir
  (`ALAN` veya `REG.ALAN`, yazmadan önceki değeri).
- RW, W1S, W1T, RS, W1C ve W0C alanlarında, alias üzerinden yazmada da geçerli. Engellenen yazma yazma
  sayılmaz: alan değerini korur ya da çekirdeğin yazmasını (hwset / hwclr / we) alır, `swmod` vermez.
- V5: `swe` haritası 4 / 4 parametre setinde kanıtlandı; 9 mutasyonun hepsi yakalandı, önceki kanıtlar ve
  mutasyonlar yeniden geçti. Icarus testbench (`swe_fields`, 93 kontrol) 9 mutasyonun 8'ini yakalıyor;
  çekirdeğin hwset'iyle aynı clock'taki engellenmiş yazma yalnızca kanıtta.
- Mevcut haritaların çıktısı birebir aynı (62 golden dosyası).

## early-alpha 0.1.113 — axilgen: geniş register'lar, okuma / yazma tamponları (3.3b, D grubu)

- SystemRDL geniş register: `regwidth` 64 veya 128 (bus 32 bit). Register, ofsetinden başlayarak her adreste
  bir 32 bit kelime kaplar (en düşük kelime önce); alanlar kelime sınırını geçebilir. Tampon yoksa her
  kelime ayrı yazılıp okunur.
- `buffer_writes`: alt kelimelere yazılanlar bekletilir; en üst kelimenin yazılması register'ı o clock'ta
  tek seferde günceller (son güncellemeden beri yazılan byte'lar). `buffer_reads`: en düşük kelimenin
  okunması diğer kelimeleri tutar, onlar tutulan değeri okur (tutarlı 64 / 128 bit okuma).
- Şimdilik geniş register yalnızca özelliksiz RW, RO ve CONST alanları tutar.
- Proje register haritasında, C başlığında, Excel'de ve Debug Bridge'de geniş register `<REG>_0`, `<REG>_1` ...
  kelimeleri olarak görünür; kelime sınırını geçen alan `<ALAN>_<k>` parçalarına bölünür.
- V5: `wide` haritası 4 / 4 parametre setinde kanıtlandı; 10 mutasyonun hepsi V5'te ve Icarus testbench'te
  (`wide_regs`, 159 kontrol) yakalandı; önceki kanıtlar ve mutasyonlar yeniden geçti (157).
- Mevcut haritaların çıktısı birebir aynı (57 golden dosyası).

## early-alpha 0.1.112 — axilgen: sayaçlar (3.3b, C grubu)

- SystemRDL `counter`: RW alanda bus sayacı yazar, RC alanda okuma sayacı siler; aynı clock'ta bus
  sayımdan önce gelir. `i_<alan>_incr` ile `incrvalue` kadar artar, `decrvalue` verilirse
  `i_<alan>_decr` ile azalır (ikisi aynı clock'ta: fark). `incrsaturate` / `decrsaturate` ile doyar,
  yoksa döner; `o_<alan>_overflow` / `o_<alan>_underflow` dönüşten bir clock sonra strobe verir;
  `o_<alan>_incrthreshold` (değer >= eşik) ve `o_<alan>_decrthreshold` (değer <= eşik) çıkışları.
  Sayacın değeri `o_<alan>` çıkışıdır; her sayacın kendi register'ı vardır.
- V5: `cnt` haritası (yukarı, yukarı / aşağı, yalnız aşağı, 1'den büyük adımlar, doyma, eşikler, dönme,
  RC, 32 bit sayaç) 4 / 4 parametre setinde kanıtlandı; 11 mutasyonun hepsi yakalandı, önceki kanıtlar ve
  mutasyonlar yeniden geçti (139). Icarus testbench (`cnt_fields`, 115 kontrol) 11 mutasyonun 9'unu yakalıyor;
  sayımla aynı clock'taki bus yazması yalnızca kanıtta.
- Mevcut haritaların çıktısı birebir aynı (52 golden dosyası); hdlspec / regspec sayaç özelliklerini yalnızca
  kullanıldıklarında yazar.

## early-alpha 0.1.111 — axilgen: çekirdeğin yazdığı alanlar, alan strobe'ları, kenar kesmeleri (3.3b, B grubu)

- Alan özellikleri (SystemRDL adlarıyla): `hwset` / `hwclr` / `we` ile çekirdek RW, W1S, W1T veya RS
  alanını da yazar (`i_<alan>_hwset`, `i_<alan>_hwclr`, `i_<alan>_we` + `i_<alan>`). Aynı clock'ta bus
  yazması kazanır (SystemRDL varsayılanı); çekirdeğin yazmaları arasında we > hwset > hwclr.
- `swmod` (alan yazıldı veya okuma onu değiştirdi) ve `swacc` (alan okundu veya yazıldı) strobe'ları:
  `o_<alan>_swmod`, `o_<alan>_swacc`; register strobe'ları gibi erişimden bir clock sonra, alanın yeni
  değeriyle birlikte gelir.
- Olay bayraklarında `hw = rw` (bayrağın değeri `o_<alan>` çıkışı), `posedge` / `negedge` / `bothedge`
  kesme girişi ve başka bir alanla kesme `enable` / `mask`.
- V5: `hwb` haritası 4 / 4 parametre setinde kanıtlandı, 13 mutasyonun hepsi yakalandı; mevcut kanıtlar ve
  mutasyonlar yeniden geçti (120). Icarus testbench yeni özellikleri sınıyor (`hwb_props`, 127 kontrol) ve
  13 mutasyonun 12'sini yakalıyor; aynı clock'ta bus yazması + `we` yalnızca kanıtta.
- Mevcut haritaların Verilog ve testbench çıktısı birebir aynı (47 golden dosyası). hdlspec ve regspec yeni
  özellikleri yalnızca kullanıldıklarında yazar; Markdown çıktısı alan türünün yanında gösterir.

## early-alpha 0.1.110 — axilgen: SystemRDL erişim türleri ve alias register'lar (3.3b, A grubu)

- Yeni alan türleri: `W1S` (woset, 1 yazılan bit set), `W1T` (wot, 1 yazılan bit terslenir), `RS`
  (rset, okununca tüm bitler 1), `W0C` (wzc, olay bayrağı 0 yazınca silinir), `RC` (rclr, olay bayrağı
  okununca silinir). W0C / RC irq verebilir; W1S / W1T / RS reset değeri alır ve çekirdeğe çıkış verir.
- Alias register (SystemRDL `alias`): başka bir register'ın alanlarına ikinci adres; okuma birincil
  register'ı döndürür, yazma alias'taki türe göre (RW / W1S / W1C / W1T) birincil değeri değiştirir.
  GPIO SET / CLEAR / TOGGLE bunun için.
- PULSE alanı bir RO alanıyla aynı bitleri paylaşabilir: yazma darbe verir, okuma çekirdeğin değerini
  döndürür (UART RXREG / TXREG).
- V5: `rdl` haritası 4 / 4 parametre setinde kanıtlandı, 10 yeni mutasyonun hepsi yakalandı; mevcut 16
  kanıt ve 11 mutasyon yeniden geçti. Icarus testbench üreteci yeni türleri ve alias'ları sınıyor
  (`rdl_kinds`, 89 kontrol), aynı 10 mutasyonu o da yakalıyor. Mevcut haritaların Verilog ve testbench
  çıktısı birebir aynı kaldı.
- Debug Bridge okununca değişen (RC / RS) register'ları "Hepsini oku"da ve canlı izlemede okumaz; tek
  tek okunabilirler.
- hdlspec `alias` anahtarını taşır; Excel / Markdown çıktıları yeni türleri yazar. Register editörü şimdilik
  eski beş türü sunar (yeni ekranlar önce gösterilecek); dosyada yeni tür varsa korunur.

## (sürüm değişmedi) — Yol haritası: SystemRDL adlarıyla register özellikleri, saat köprüsü, değişim biçimleri

- 3.3b yeniden yazıldı (D10): özellikler önce `axilgen`'in Verilog çıktısına eklenip 3.3a'nın V5'iyle
  kanıtlanacak; adlar ve davranışlar SystemRDL 2.0 / PeakRDL-regblock'tan: `woset`/`wot`/`wzc`/`rclr`/
  `rset` (okuma yan etkili alanları Debug Bridge taramaz), `singlepulse` + salt okunur alan aynı bitlerde,
  `hwset`/`hwclr`/`we`/`swmod`/`swacc`, `stickybit` + `intr` (`enable`/`mask`), `counter`, 32 bitten
  geniş register'lar (`buffer_reads`/`buffer_writes`), `swwe`/`swwel`, `external` register ve `mem`
  pencereleri, isteğe bağlı SLVERR. 64 bit anlık kopya ayrı özellik olarak ve dolu FIFO bayrağı çıkarıldı.
- 3.3c (D11, acil değil): çekirdeği başka saatte çalışan IP'ler için interconnect'te AXI4-Lite saat
  geçiş köprüsü (wb2axip `axixclk.v` örneği); register mantığında saat geçişi yok.
- Faz 5 (D12): SystemRDL ve IP-XACT (IEEE 1685) içe/dışa aktarma; Studio'nun kendi biçimleri kaynak kalır.

## (sürüm değişmedi) — Yol haritası: D9 kapsamı

- İlke 8'e kapsam eklendi: üretilen bus tarafı register slave'i olan IP'ler için (GPIO, UART, `cmd_seq`'in
  register/bellek tarafı, yeni IP'ler). Bus master'ları (hexbus `hbexecaxi`, `cmd_seq`'in master tarafı)
  ve interconnect (`axilxbar`, `addrdecode`) kendi AXI mantığını korur, her portta AXI özellik setleriyle
  doğrudan doğrulanır.

## early-alpha 0.1.109 — UART VHDL reset dönüşümü (yol haritası 1.2)

- `ips/uart/vhdl/*.vhd` elle, süreç süreç `docs/RESET_STANDARD.md` biçimine çevrildi: kontrol
  register'ları `S_AXI_ARESETN` / `rst_n` ile asenkron resetleniyor, başlangıç değeri yok, FIFO belleği
  ve yüklenmeden okunmayan veri yolu resetlenmiyor (ayrı saat süreçlerinde), pinler (TX, RTS, DE, /RE)
  boşta seviyesine resetleniyor. Yalnızca başlangıç değeri olan register'lar o değeri reset değeri
  olarak aldı (`txuart_v2` `r_setup`, `uart_phy_adapter` `rx_sync`, `rxuart` `zero_baud_counter`).
- Senkron `i_reset` girişleri: yalnızca bus reset'ini tekrarlayan ya da `'0'`a bağlı olanlar kaldırıldı
  (`skidbuffer`, `txuart_v2`, `uart_phy_adapter`); register yazımıyla gelen gerçek soft reset'ler adını
  işlevinden aldı: `ufifo` `i_flush`, `rxuart` `i_rx_reset`.
- Bilinçli fark: `S_AXI_ARESETN` artık vericiyi de resetliyor (orijinalde bağlı değildi); reset bir
  karakterin ortasına gelirse karakter kesilir ve TX hemen boşta seviyesine döner.
- 1:1 çeviri `ips/uart/vhdl/ref/` klasörüne taşındı (V1 / V2 onu kanıtlıyor, dışa aktarılmıyor).
- V3 (`ips/uart/vhdl/reset_v3.py`, `tests/test_uart_reset.py`): `skidbuffer` 8 / 8 tam kanıt; diğer
  modüller ve IP'nin tamamı sınırlı kanıt (`txuart_v2` 40, `uart_phy_adapter` / `rxuart` 24, `ufifo`
  en çok 20, `axiluart_v2` / `axiluart_phy` 16 saat çevrimi), karşı örnek yok. Unutulmuş bir reset
  yakalanıyor (mutasyon testi). Uzun durumlar `AXIL_LONG_PROOFS=1` ile koşuyor.
- `scripts/hdlproof.py` V3: hard reset'in en az iki saat çevrimi sürdüğü varsayılıyor (RST-03 köprüsü);
  ayarlı altın modeller için yalnızca hard reset alan `v3_hard_reset` girişi; sınırlı kanıt
  (`baseonly`) ve iki tarafta da tanımsız veri bitini fark saymayan `undef_equal` seçeneği.
- `uart_phy_adapter.vhd`: `not x"000000CB"` tipli `CTRL_HW` sabitine çevrildi; Libero'nun varsayılanı
  VHDL-2008'de de derleniyor.
- Kaynak: FF sayıları her yerde eşit. `rxuart` LUT artışı (asenkron reset + senkron alıcı reseti):
  Yosys PolarFire 170 → 234, Libero 86 → 106 LUT4. Test PolarFire'da 1,5 kat korumasını uyguluyor,
  Cyclone V yalnızca raporlanıyor (`synth_intel_alm` bu flip-flop'u eşleyemiyor).
- `ips/uart/docs/README.md` (*Reset* bölümü), `docs/ROADMAP_VHDL.md` 7. bölüm güncellendi.
## (sürüm değişmedi) — axilgen register slave'leri için V5 formal AXI kanıtı

- `scripts/axilgen_v5.py`: `axilgen`'in ürettiği AXI4-Lite slave, her register haritası ve parametre seti
  için SymbiYosys ile k-indüksiyonla kanıtlanır: AXI protokolü (projenin kendi `faxil_slave_props.v`'si ve
  easyaxil'in bağladığı ZipCPU `faxil_slave`), bus'taki her işlemin slave içinde aynı adres/veri/strobe
  ile yapıldığı ve her alan türünün (RW, RO, RO sync, PULSE, W1C, irq, CONST, okuma/yazma strobe'ları,
  kullanılmayan adresler, adres aynalaması) spec'ten yazılmış referans modele eşitliği. 4 harita × 4
  parametre seti = 16 / 16 kanıtlandı.
- `tests/test_axilgen_v5.py`: 16 kanıt + 11 mutasyon (AXV-26); her hata kanıtı düşürür. Mutasyon testi
  harness'ın kendisindeki bir öncelik hatasını (`o_irq == a | b`) yakaladı, düzeltildi.
- `verif/axil/`: `faxil_slave_props.v` ve ZipCPU wb2axip `faxil_slave.v` / `faxil_master.v` (Apache 2.0,
  değiştirilmeden, commit `2e8d3bc`).

## (sürüm değişmedi) — Yol haritası: IP'lerin bus tarafı Studio tarafından üretilir (D9)

- `docs/ROADMAP_VHDL.md`: sahip kararı D9 ve ilke 8. IP'ler sade register portlu bir *çekirdek* olarak
  gelir; AXI4-Lite register sarmalayıcısını AXIL Studio IP'nin register haritasından `axilgen` ile
  üretir. AXI protokolü tek yerde uygulanıp doğrulanır (V5); register haritası sarmalayıcının, C
  header'ın, belgelerin, Debug Bridge görünümünün ve kart test aracının tek kaynağı olur. Çekirdek +
  sarmalayıcı, IP'nin önceki AXI üst modülüne işlem düzeyinde eşit kanıtlanır. Yeni adım 3.3b:
  `axilgen` eksikleri (bekleme, bellek penceresi, 64 bit anlık kopya, okuyunca temizlenen bit, dolu
  FIFO'ya yazma bayrağı) ve GPIO pilotu; ardından UART, `cmd_seq`, hexbus.

## (sürüm değişmedi) — Biten VHDL blokları için Libero V8 sentez raporları

- `scripts/libero_report.py`: PolarFire (`MPF100T FCG484 STD`) için Libero SoC 2026.1 / Synplify Pro `Y-2026.03M` toplu sentez ve `.srr` kaynak ayrıştırma aracı eklendi; generic/parametreler `SYNPLIFY_OPTIONS` (`set_option -hdl_param -set`) ve `project_settings -vhdl_mode {VHDL_93}` ile uygulanıp sentez günlüklerinden doğrulanıyor.
- `ips/uart/vhdl/libero.log`, `ips/uart/vhdl/libero_skidbuffer.log`, `ips/axilgpio/vhdl/libero.log`, `hdl/vhdl/interconnect/libero_addrdecode.log`: dört blok ve toplam 30 koşum (`axiluart_phy` 8, `skidbuffer` 6, `axilgpio` 8, `addrdecode` 8) 0 hatayla tamamlandı; hiçbir metrikte >1,5x şişme görülmedi.
- Synplify bulguları: 2048 bitlik `SLAVE_ADDR`/`SLAVE_MASK` ve 64 bitlik `ACCESS_ALLOWED` generic'leri `x"..."` biçiminde sorunsuz çalıştı (`addrdecode` 1:1 eşit); Libero varsayılanı `VHDL2008` seçiliyse `uart_phy_adapter.vhd:93` (`@E: CD371`) reddedildiğinden `VHDL_93` modu şart; `axilgpio.v:467` ise `NIN=32` iken `CS101` hatası verirken `axilgpio.vhd` hatasız sentezlendi (HDL dosyalarına dokunulmadı). Quartus kurulu olmadığı için açık bırakıldı.
- `tests/test_libero_report.py`, `ips/uart/docs/README.md`, `ips/axilgpio/docs/README.md`, `hdl/vhdl/README.md` ve `docs/ROADMAP_VHDL.md` V8 Libero sonuçlarıyla güncellendi.


## (sürüm değişmedi) — Yol haritası: fazlı doğrulama, IP kart test aracı, Libero ile V8

- `docs/ROADMAP_VHDL.md`: sahip kararları işlendi. İlke 6: doğrulama fazlı; önce büyük ölçüde test
  edilmiş çalışan kod, tam kapanış (sınırsız kanıtlar, ertelenen setler) blok başına sonraki aşama.
  Tam kanıt makul sürede bitmezse sınırlı kanıt şimdilik kabul edilir ve *bounded* diye işaretlenir
  (ilk örnek `ufifo` V3). İlke 7: kart testlerini sahip yapar; her IP, kartta denemeyi sağlayan bir IP
  arayüzüyle gelir (UART'taki gibi); GPIO için 2.5b adımı eklendi. Quartus kurulana kadar V8 yalnızca
  Libero ile yapılır. Kararlar D6–D8 olarak 5. bölüme eklendi.

## early-alpha 0.1.108 — addrdecode'un VHDL-93 çevirisi (yol haritası 3.1)

- `hdl/vhdl/interconnect/addrdecode.vhd`: `hdl/v2005/interconnect/addrdecode.v`'nin 1:1 VHDL-93
  çevirisi (aynı entity, generic ve port adları; senkron reset ve başlangıç değerleri reset adımına
  kadar korunuyor; ZipCPU `FORMAL` bölümü çevrilmedi). `SLAVE_ADDR` / `SLAVE_MASK` 2048 bit,
  `ACCESS_ALLOWED` 64 bit `std_logic_vector` generic olarak tanımlandı (düşük `NS*AW` / `NS` bitleri
  kullanılır).
- `hdl/vhdl/interconnect/equiv_addrdecode.py`: V1 ispatı 8 / 8 set (varsayılan, `NS=1` tekli/maskeli,
  varsayılan slave 0, kısmi `ACCESS_ALLOWED`, çakışan pencereler, 16 slave / 32-bit MSB maskeli,
  `OPT_REGISTERED` × `OPT_LOWPOWER`), V2 taraması 48 / 48 set (`sweep_addrdecode.log`); FF sayıları
  tüm setlerde özdeş, PolarFire ve Cyclone V LUT farkı −%15,4 … +%12,5.
- `tests/test_addrdecode_vhdl.py` (yeni): V1 denklik + PolarFire / Cyclone V kaynak patlama kontrolü
  (1,5 kat) ve `ghdl --std=93 -Wall` + `ghdl --synth` generic çözümleme testleri.
- `tests/test_vhdl_rules.py`: `hdl/vhdl/interconnect/addrdecode.vhd`, reset adımına kadar
  `PENDING_CONVERSION` listesine eklendi (diğer statik kurallar temiz).
- `hdl/vhdl/README.md` (yeni) ve `docs/ROADMAP_VHDL.md` 7. bölüm güncellendi.

## early-alpha 0.1.107 — Kaynak ölçümü hedef ailelere geçti; GPIO 1:1 düz case

- `scripts/hdlproof.py`: kaynak karşılaştırması artık yalnızca hedef aileler için: PolarFire (Yosys
  `synth_microchip`, ana ölçü) ve Cyclone V (`synth_intel_alm`); Xilinx akışı kaldırıldı. PolarFire
  akışı başlangıç değerli flip-flop kabul etmediği için 1:1 kodda başlangıç değerleri sentezden önce
  atılıyor. Sonuçlar `gold` / `gate` (PolarFire) ve `gold_<hedef>` / `gate_<hedef>` olarak dönüyor.
- Testlerde yüzde tolerans yok: amaç çeviride kaynak patlamasını yakalamak. LUT / FF / CARRY / RAM için
  yalnızca kaba bir koruma (1,5 kat) var, farklar raporlanıyor; `txuart_v2` istisna listesi kalktı.
  Aynı davranışın kanıtı eşdeğerlik ispatı. `docs/ROADMAP_VHDL.md` V7 buna göre güncellendi.
- `ips/axilgpio/vhdl/axilgpio.vhd`: okuma çoklayıcısı yeniden Verilog `casez`'in 1:1 karşılığı olan düz
  `case`. `if` + `case` biçimi yalnızca Yosys Xilinx sayısı için seçilmişti; PolarFire ve Cyclone V
  eşleyicileri bu kod için zıt sonuç veriyor (+%21 / −%1), kesin sayılar Libero / Quartus'tan gelecek.
- `tests/test_uart_vhdl.py`: VHDL netlist testbench testi kaynakları geçici klasöre kopyalıyor (GHDL
  eklentisi tırnaklı yol kabul etmiyor; depo yolu boşluk içerebilir).
- `tests/test_uart_vhdl.py`: `ghdl -e` artık geçici klasörde çalışıyor (önceden depo köküne çalıştırılabilir
  `axiluart_phy` ve `e~axiluart_phy.o` bırakıyordu).
- Libero SoC 2026.1 lisansı kuruldu (`C:\Microchip\License\License.dat`); Synplify Pro ile PolarFire
  sentezi çalışıyor.
## early-alpha 0.1.106 — GPIO IP'nin VHDL-93 çevirisi (yol haritası 2.1)

- `ips/axilgpio/vhdl/axilgpio.vhd`: `hdl/axilgpio.v`'nin 1:1 VHDL-93 çevirisi (aynı entity, generic ve port
  adları; senkron reset ve başlangıç değerleri 2.2'ye kadar korunuyor). UART için çevrilmiş
  `ips/uart/vhdl/skidbuffer.vhd`'yi kullanıyor. `DEFAULT_OUTPUT` 32 bit generic (VHDL-93'te generic başka
  generic'e bağlanamıyor).
- `ips/axilgpio/vhdl/equiv.py`: V1 ispatı 6 / 6 set, V2 taraması 88 / 88 set (`vhdl/sweep.log`); FF sayıları
  her sette eşit, LUT farkı −%10,0 … +%2,5.
- Okuma çoklayıcısı `if` + `case` olarak yazıldı: tek düz `case` ile varsayılan ayarlarda 140 LUT (Verilog
  110) çıkıyordu, şimdi 116.
- `scripts/hdlproof.py`: `check_v1(..., no_match=[...])` seçeneği (`equiv_make -blacklist`). Hiçbir yere
  bağlanmayan ve Yosys'in iki tarafta farklı sadeleştirdiği iç ağlar eşleştirilmez; çıkışlar yine
  karşılaştırılır. GPIO'da `OPT_LOWPOWER` + skid buffer ayarında WDATA'nın kullanılmayan üst bitleri için
  gerekli. Bilerek bozulmuş bir VHDL'in bu seçenekle de reddedildiği test ediliyor.
- `tests/test_gpio_vhdl.py` (yeni); `tests/test_vhdl_rules.py`: GPIO dosyası 2.2'ye kadar bekleyen dönüşüm
  listesinde.

## (sürüm değişmedi) — UART VHDL parametre taraması (yol haritası 1.1)

- `ips/uart/vhdl/sweep.log`: `axiluart_phy` için 288 setin 272'si ispatlandı, başarısız set yok. LGFLEN 2–9
  eksiksiz (256 set), LGFLEN = 10 için 32 setin 16'sı. Kalan 16 set ertelendi: her biri ~17 dakika, aynı kod
  farklı pin setleriyle; `--resume` ile sonra tamamlanabilir.
- LUT farkı VHDL/Verilog: −%11,8 … +%8,3 (ortalama −%1,3), LUT eşleyicisinin (ABC) farklı netlist şekli.
- `HAS_TX = 0` ve `LGFLEN` ≥ 9 olan 24 sette VHDL'de 1 fazla FF var; mantık eşdeğerliği ispatlı, fazla FF
  davranışı değiştirmiyor. Hangi sinyal olduğu henüz bulunmadı (açık iş). Ayrıntılar `ips/uart/docs/README.md`.
- `scripts/bump_version.py`: `*.log` dosyaları (ör. `sweep.log` kanıt kaydı) da `*.md` gibi sürümü artırmaz.
- `tests/test_hdlproof.py`: tarama kaydı testi sabit 268 set yerine kaydın tutarlılığını denetliyor (her satır
  288 setten biri, eksikler yalnızca LGFLEN = 10).

## (sürüm değişmedi) — UART LUT toleransı: istisna açıkça işaretlendi

- `tests/test_uart_vhdl.py`: 0.3 adımında `txuart_v2` için genel LUT toleransı %5'ten %15'e çıkarılmıştı; bu
  tüm modüllerdeki %5–15 farkları gizliyordu. Genel tolerans yeniden %5 (+4 LUT). Bilinen fark
  `LUT_KNOWN_DIFF` tablosunda nedeniyle tutuluyor: Yosys 0.72 `synth_xilinx`, `txuart_v2` VHDL'ini
  Verilog'dan yaklaşık %13 fazla LUT'a eşliyor (99 → 112; FF ve CARRY4 eşit, mantık eşdeğerliği ispatlı;
  Yosys 0.33'te fark %5 içindeydi). Bu durum her çalıştırmada beklenen hata (xfail) olarak görünür;
  istisna sınırını aşan veya listede olmayan bir modül testi kırar.
- WSL'de (Yosys 0.72 + GHDL) `skidbuffer`, `rxuart`, `txuart_v2` eşdeğerlik testleri: 11 geçti, 3 xfail
  (`txuart_v2`).

## early-alpha 0.1.105 — Ortak HDL doğrulama aracı

- Yeni `scripts/hdlproof.py` modülü ve komut satırı aracı (yol haritası adım 0.3):
  - **V1**: Verilog (gold) ile VHDL (gate) arasında 1:1 denklik ispatı (`equiv_make` / `equiv_induct` + başlangıç değerleri veya `miter -equiv` + `sat -verify -tempinduct`).
  - **V2**: Paralel (`--jobs`), kaldığı yerden devam edebilen (`--sweep LOG --resume`), çöken setleri (`0/-1`) tek tek yeniden deneyen ve mevcut `sweep.log` biçimini koruyan parametre taraması.
  - **V3**: Senkron reset + başlangıç değerli 1:1 VHDL (gold) ile asenkron reset + başlangıç değersiz VHDL (gate) arasında reset-değişim miter'ı (`check_v3`); gate başlangıç değerleri temizlenip rastgele durumdan başlatılır, reset en az 2 saat tutulur ve daha sonra da yeniden uygulanabilir, çıkışlar yalnızca reset'in hem bu saatte hem önceki saatte bırakıldığı saatlerde karşılaştırılır.
  - Yosys komutlarında dosya yolları tırnaklanır; boşluklu yollar `ghdl` eklentisi için çalışma dizininde güvenli alt klasör üzerinden aktarılır; `stat` ayrıştırıcısı hem Yosys 0.33 hem Yosys 0.72 çıktı biçimini destekler.
- `ips/uart/vhdl/equiv.py` dosyası `scripts/hdlproof.py` üzerinde ince bir sarmalayıcıya dönüştürüldü (mevcut CLI ve `ips/uart/vhdl/sweep.log` uyumu korundu).
- `tests/hdlproof_examples/` altına V3 geçen (`tiny_reg_gate_pass.vhd`) ve reset'siz bırakılmış bozuk (`tiny_reg_gate_fail.vhd`) VHDL-93 örnekleri ile `tests/test_hdlproof.py` eklendi.
- `tests/test_uart_vhdl.py` içinde Yosys 0.72 `synth_xilinx` çıktısının gerçek LUT sayılarını okumasıyla ortaya çıkan `txuart_v2` LUT farkı (112 ↔ 99 LUT, FF ve CARRY4 özdeş) için tolerans `1.05 + 4` yerine `1.15 + 4` olarak güncellendi.
- `docs/ROADMAP_VHDL.md` 7. bölüm durum tablosu güncellendi (`0.3` → `done`, `0.4` ve `0.5` ayrı satırlarda `not started`).

## early-alpha 0.1.104 — UART VHDL simülasyon çatısı (cocotb ve VHDL-93 testbench)

- Yol haritası adım 0.4 (`docs/ROADMAP_VHDL.md`, karar D2 — çifte doğrulama) kapsamında UART VHDL-93
  RTL (`ips/uart/vhdl/*.vhd`) için aynı senaryoyu (`tb_formats_loopback`: `5E1`, `6O2`, `7N1`, `8N2`,
  `8E1`, `7O1` biçimlerinde kesintisiz 100 bayt TX→RX geri döngü) bağımsız olarak doğrulayan iki
  simülasyon düzeneği eklendi:
  - `ips/uart/sim/cocotb/cocotb_formats_loopback.py`: `ips/uart/interface/uart_phy.py` Python
    modelini yeniden kullanan GHDL üzeri cocotb testbench'i.
  - `ips/uart/sim/vhdl/tb_formats_loopback.vhd`: katı `--std=93 -Wall` ve ASCII kurallarına uyan
    öz-denetimli (PASS/FAIL) sade VHDL-93 testbench'i.
- `tests/test_uart_sim.py` eklendi: her iki testbench'i `axiluart_phy` VHDL üzerinde çalıştırır;
  GHDL veya cocotb kurulu olmayan ortamlarda (ör. Windows) temiz biçimde atlar.
- `docs/ROADMAP_VHDL.md` 5. bölümdeki D2 kararı (`both`, çifte doğrulama) işlendi; 7. bölüm durum
  tablosundaki `0.3 – 0.5` satırı ayrı `0.3` / `0.4` / `0.5` satırlarına bölünerek `0.4` durumu
  `done` yapıldı.
- `ips/uart/docs/README.md` dosya tablosu ve *Simulation* bölümü VHDL-93 çifte doğrulama notuyla
  güncellendi.

## (sürüm değişmedi) — VHDL statik kural denetimi (yol haritası adım 0.5)

- Yeni `tests/test_vhdl_rules.py` (V4): `ips/`, `hdl/vhdl/` ve `docs/reset_templates/reset_bridge.vhd`
  altındaki `.vhd` dosyalarını saf Python ile denetler: tüm dosyada 7-bit ASCII (yorumlar dahil),
  sentezlenen `signal` bildirimlerinde `:=` başlangıç değeri yasağı (RST-07; `constant`, `generic` ve
  `variable` hariç), asenkron resetli saatli süreçlerde `if <rst> = '0' then` koşulunun yalnızca reset
  sinyalini sınaması (RST-13), `docs/VHDL_CODING_RULES.md` içinde listelenen VHDL-2008 yapılarının
  (`process(all)`, `?=`/`??` eşleştirme işleçleri, `process` içinde koşullu/seçmeli atama, `out` port
  okuma) yasağı ve `ghdl` PATH üzerindeyse isteğe bağlı `ghdl -a --std=93 -Wall` analizi.
- Henüz adım 1.2'de dönüştürülmemiş 1:1 UART VHDL dosyaları (`ips/uart/vhdl/*.vhd`) `PENDING_CONVERSION`
  listesiyle `xfail(strict=False)` olarak işaretlendi; `docs/reset_templates/reset_bridge.vhd` tüm
  kurallardan geçiyor.
- `docs/ROADMAP_VHDL.md` 7. bölüm durum tablosunda adım `0.5` `done` olarak güncellendi.

## early-alpha 0.1.103 — Boşluk içeren klasör yollarında Yosys betikleri

- Depo boşluk içeren bir klasördeyken (ör. `Yeni Proje`) Yosys betiklerindeki tırnaksız dosya yolları
  bölünüyor ve kanıtlar başarısız oluyordu. Yollar artık tırnaklı: `tests/test_reset_templates.py`,
  `tests/test_hdl_generator.py` (UART varsayılan blok eşdeğerliği) ve `hdl/cmd_seq/formal/run_formal.py`
  (`-I "<klasör>"` biçimi; `"-I<klasör>"` Yosys'te dosya adı sanılıyor).
- GHDL eklentisi tırnaklı yol kabul etmediği için `reset_bridge.vhd` kanıtında dosya, Yosys betiğinin
  çalıştığı geçici klasöre kopyalanıp kısa adıyla okunuyor.
- Boşluklu yolda (WSL, Yosys 0.72 + GHDL eklentisi) `test_reset_templates.py` 10/10 ve UART varsayılan blok
  eşdeğerliği geçti; `run_formal.py` her iki yapılandırmanın SMT2 modelini üretti.

## early-alpha 0.1.102 — Ortak VHDL reset köprüsü

- `docs/reset_templates/reset_bridge.vhd` şablonu bayt düzeyinde birebir kopyalanarak
  `hdl/vhdl/common/reset_bridge.vhd` konumuna eklendi (yol haritası adım 0.2).
- `tests/test_reset_templates.py` dosyasına `hdl/vhdl/common/reset_bridge.vhd` kopyasının
  `docs/reset_templates/reset_bridge.vhd` şablonuyla bayt düzeyinde özdeş olduğunu doğrulayan
  test eklendi.
- `docs/ROADMAP_VHDL.md` 7. bölüm durum tablosunda adım `0.2` durumu `done` yapıldı;
  `docs/RESET_TEMPLATES.md` (T2) içine dağıtılan kopyanın konumu ve özdeşlik testi notu eklendi.

## (sürüm değişmedi) — Sürüm artırma kuralı: yalnızca uygulama değişikliklerinde

- `scripts/bump_version.py` (`--hook`) güncellendi: yalnızca uygulama yollarından (`axil_studio/`, `studio.py`,
  `ips/`, `hdl/`, `generators/`, `interfaces/`, `requirements.txt`) en az biri stage edildiyse `APP_VERSION`
  0.0.1 artırılır; `docs/`, `tests/`, `.github/`, `.githooks/`, `scripts/`, `examples/` ve her yerdeki `*.md`
  dosyaları hariç tutulur. `APP_VERSION` elle stage edildiyse yine dokunmaz; `--hook` olmadan her zaman artırır.
- `.githooks/pre-commit` yorumu güncellendi ve Windows'ta bozuk Store `python3` saplaması yerine çalışan
  Python yorumlayıcısını seçmesi sağlandı.
- Sürüm kuralı `README.md`, `CHANGELOG.md` ve `docs/ROADMAP_VHDL.md` içinde güncellendi;
  `tests/test_bump_version.py` eklendi.

## (sürüm değişmedi) — VHDL-93 kodlama kuralları

- Yeni `docs/VHDL_CODING_RULES.md` (doğrudan İngilizce): `docs/ROADMAP_VHDL.md` 2. bölümdeki tüm
  VHDL-93 kodlama kuralları (`Language`, `Reset`, `Initial values`, `What is reset`, `Generics`, `Names`,
  `Attributes`, `Formal code`). Her kural `docs/RESET_STANDARD.md` (RST-xx) ve
  `docs/AXI_VERIFICATION_STANDARD.md` (AXV-xx) kimliklerine bağlandı; yalnızca VHDL-93 ve ASCII kod
  örnekleri ile `docs/reset_templates/reset_bridge.vhd` öznitelikleri yer aldı.
- `docs/ROADMAP_VHDL.md` 7. bölüm durum tablosu güncellendi: adım `0.1` durumu `written, awaiting owner review`
  yapıldı; `0.2 – 0.5` satırı `not started` olarak korundu.

## early-alpha 0.1.101 — VHDL ve yeni reset mimarisi yol haritası

- Yeni `docs/ROADMAP_VHDL.md`: IP'lerin yeni reset mimarisine ve Verilog'tan VHDL-93'e geçişi, generic'lerin
  geri gelmesi ve HDL Generator'ın generic'leri düzenlemesi için aşamalı plan. Sahibinin bilgisayarındaki
  Claude oturumunun tek başına uygulayabileceği şekilde yazıldı: proje kuralları, gerekli araçlar, VHDL
  kodlama kuralları, doğrulama yöntemleri (V1–V8), aşamalar (UART pilot → GPIO → Studio blokları ve
  üreticiler → bütünleme; a429 ayrı iş), kararlar, riskler ve durum tablosu.
- UART parametre taraması kaldığı yerden devam edebiliyor: `equiv.py --sweep LOG --resume --jobs N`.
  Sonuçlar `ips/uart/vhdl/sweep.log` dosyasında: 288 setin 268'i ispatlandı, hepsi işlevsel olarak eşdeğer;
  24'ünde yalnızca kaynak farkı var (VHDL'de bir FF fazla, LUT ±%1). Kalan 20 setin hepsi `LGFLEN = 10`.
  Daha önce "319 set, 51 başarısız" diye verilen sayılar yanlıştı (çöküp yeniden denenen satırlar ve kaynak
  farkını başarısız sayan yardımcı script).
- `ips/uart/docs/PLAN.md` yol haritasına bağlandı.

## early-alpha 0.1.100 — Gemini'nin üçüncü incelemesi

- Siemens EDA AXI Verification IP Suite: 0.1.99'daki "kaldırıldığı doğrulanamadı" notu yanlıştı. Altera
  kaldırmayı yazılım sürüm notlarında değil, *Altera FPGA Software Installation and Licensing* 26.1
  dokümanının revizyon tablosunda (2026.07.24) ilan etmiş: "The Siemens EDA® AXI Verification IP Suite
  (Altera FPGA Edition) is no longer provided. Use the Altera AXI3 and AXI4 BFMs instead." Tablo ve
  kaynak ([INT7]) buna göre düzeltildi.
- AXV-05: AXI4'teki "rising ACLK edge after ARESETn is HIGH" ifadesi Arm Figure A3-1 ile açıklandı:
  `VALID`, reset'i bırakan kenarda değil, bir sonraki kenardan sonra yükselebilir.
- `RESET_TEMPLATES.md`: T3'te artık atıf almayan [K4] tekrar metne bağlandı; T2'de eksik boş satır eklendi.

## early-alpha 0.1.99 — Gemini'nin ikinci incelemesi; reset şablonları iki araçta (Quartus + Synplify)

- Reset köprüsü şablonları (`reset_bridge.v` / `.vhd`) artık Quartus `altera_attribute`'un yanında
  Synplify Pro `syn_preserve` de taşıyor; her araç kendi özniteliğini okur (RST-24, Seçenek B). Söz dizimi
  Microchip'in yayımladığı *Synplify Pro for Microchip User Guide*'dan (Ekim 2021); Intel'in MIT kodunda da
  aynı kalıp var. Mantık değişmedi, eşdeğerlik ispatları geçiyor.
- VHDL şablonunda `DEPTH` artık `integer range 2 to integer'high`; `DEPTH = 1` derlemede reddediliyor
  (RST-03). Yeni test eklendi.
- T3 (Quartus SDC) yeniden yazıldı: Intel'in MIT lisanslı `mem_ss_tg_axi.sdc` dosyasındaki
  `apply_sdc_reset_synchronizer` prosedürü aynen alındı (`vendor/intel/` altına eklendi). Yol `clrn`
  pinlerinden kesiliyor; böylece PLL lock ve `nINIT_DONE` dahil köprü girişindeki tüm kaynaklar kapsanıyor.
  Eski `*|reset_bridge:*|...` kalıbı köprü en üst seviyedeyken hiçbir şeyle eşleşmiyordu (Quartus
  `get_pins` yardımı: joker karakter tek hiyerarşi seviyesini eşler).
- RST-17 buna göre güncellendi; RST-24'e araçların yan yana öznitelik kuralı ve Synplify'ın
  `syn_preserve`'lü flip-flop'ları retime etmediği bilgisi eklendi; kural kimliklerinin konu sırasına göre
  dizildiği notu eklendi.
- T1'de kanıtın kapsamı (`async2sync` altında saat kenarı düzeyinde denklik) yazıldı; RST-02 T1'den çıkarıldı
  (sistem düzeyi kuralı).
- AXI şablonları: F1'deki yanlış bölüm atfı (F3 → F4) düzeltildi; low-power görevlerinde cover olmadığı ve
  `depth 3`'ün bu küçük tasarıma özel olduğu yazıldı; F4'e `F_OPT_NO_RESET`'in kaynaktaki davranışı eklendi.
- AXI standardı: AXV-05'e AXI4-Stream `TVALID` çıkış kuralı (IHI 0051B §2.8.2) eklendi; AXV-23'te
  AXI4 → AXI4-Lite hata birleştirmesinde `DECERR` durumu tanımlandı (spesifikasyonda kural yok; tasarım
  kararı olarak belgelenir ve test edilir).
- Gemini'nin "Siemens AXI VIP Quartus Pro 26.1'de tamamen kaldırıldı" iddiası doğrulanamadı: 26.1 ve 26.1.1
  sürüm notları kaldırılan özellik listelemiyor. Bu bilgi kaynağıyla birlikte eklendi ([INT6]).

## early-alpha 0.1.98 — Standartlar İngilizce; Gemini AXI incelemesi; AXI doğrulama şablonları

- `docs/RESET_STANDARD.md` ve `docs/AXI_VERIFICATION_STANDARD.md` sıfırdan, doğrudan İngilizce yazıldı
  (çeviri değil). Kural kimlikleri (RST-xx, AXV-xx) ve kaynak numaraları aynı kaldı.
- Gemini'nin AXI doğrulama incelemesi birincil kaynaklarla kontrol edildi ve şu düzeltmeler yapıldı:
  - [ARM4] artık 2019 tarihli Issue G blog yazısı değil; Issue J PDF'inin revizyon tablosu
    ("AXI3, AXI4, AXI4-Lite, ACE, and ACE5 content removed", 2023/Mar/01).
  - `wb2axip`: AXI4-Lite (`faxil_*`) ve AXI4-Stream (`faxis_*`) tam; AXI4 (full) `faxi_*` yalnızca işlevsel
    olmayan bir alt küme (README ve `faxi_slave.v` başlığı). AXI4 (full) formal boşluğu, seçenekleri ve
    istisna yazımı eklendi.
  - Siemens AXI VIP: AXI3 BFM artık desteklenmiyor; AXI4 BFM Quartus Pro 25.1'de kullanımdan kaldırılacak
    (deprecated) ilan edildi ve Altera AXI4 BFM'e geçiyor. Gemini'nin "lisans tamamen kaldırıldı" iddiası
    kaynakta doğrulanamadı; yazılmadı.
  - AXV-14: AXI4'te farklı `ARID`'li okuma verisinin araya karışabileceği (IHI 0022 H.c E1.12,
    `Read_Interleaving_Disabled`) eklendi; manager ve interconnect senaryolarına ve kapanış ölçütlerine işlendi.
  - CSR tablosu: `W1C` / `W1S` / pulse adlarının SystemRDL adı değil endüstri kısaltması olduğu yazıldı;
    SystemRDL karşılıkları (`onwrite = woclr` / `woset`, `singlepulse`, `sw = rw / r / w`) verildi.
  - AXV-12: H.c B1.1.3'e göre bellek erişimi sağlayan subordinate'in strobe'ları tam desteklemesi zorunlu
    olduğu eklendi.
- `RESET_STANDARD.md` [R1] artık AXI4 kurallarını içeren Issue H.c PDF'ine gidiyor (güncel sürüm yalnızca AXI5).
- Yeni `docs/AXI_VERIFICATION_TEMPLATES.md` (İngilizce): `wb2axip`'ten aynen alınmış SymbiYosys işi, AXI4-Lite
  property bağlantısı, indüksiyon invariant'ları ve reset parametreleri. Bu oturumda çalıştırılmadı; dokümanda
  böyle yazılı.
- `RESET_TEMPLATES.md` T1: Intel modülü alıntısındaki boş satırlar geri kondu (artık birebir aynı).
- Arm doküman sunucuları (developer.arm.com, documentation-service.arm.com) ağ izin listesine eklendi.

## early-alpha 0.1.97 — Reset şablonları (üretici kodundan)

- `docs/RESET_TEMPLATES.md` eklendi (İngilizce, doğrudan İngilizce yazıldı): T1 köprü (Verilog), T2 köprü (VHDL-93), T3 Quartus SDC false path,
  T4 SDM ailelerinde Reset Release IP, T5 PolarFire `CORERESET_PF`, T6 koruma / senkronlayıcı öznitelikleri.
  Her şablon uyguladığı RST kurallarını verir; üretici kodu ile bu dokümanın yazdığı satırlar ayrı işaretlidir.
- Kod kaynakları: Altera OFS `ofs-fim-common` (MIT) içindeki Intel reset senkronlayıcısı ve Reset Release
  örneği; Microchip PolarFire SoC Icicle Kit referans tasarımındaki `CORERESET_PF` Tcl'i (MIT); Quartus
  yardımındaki `preserve`, `altera_attribute`, `set_false_path` örnekleri; Microchip `syn_safe_cdc` örneği.
  Özgün dosyalar lisanslarıyla `docs/reset_templates/vendor/` altında değiştirilmeden duruyor.
- `docs/reset_templates/reset_bridge.v` / `.vhd`: Intel kodunun sentezlenen kısmı, active-low giriş / çıkış.
  `tests/test_reset_templates.py` Verilog şablonun Intel modülüyle (DEPTH 3) ve VHDL şablonun Verilog'la
  (DEPTH 2, 3, 4, 6) eşdeğerliğini SAT tümevarımıyla ispatlar; yanlış derinlikte ispatın başarısız olduğunu
  ve VHDL'in katı VHDL-93'te uyarısız derlendiğini de denetler.
- `RESET_STANDARD.md`: başlık tablosuna şablon dokümanının bağlantısı eklendi. RST-24: `SYNCHRONIZER_IDENTIFICATION`
  için `FORCED` değerinin yalnızca zincirin ilk flip-flop'una verilmesi de geçerli seçenek olarak yazıldı
  (Intel'in kendi kodu böyle).
- intel.com otomatik indirmeyi engellediği için Intel tasarım önerisi sayfalarındaki kod (senkronlanmış asenkron
  reset sayfası, AN 917, soft reset örnekleri) alınamadı; dokümanda nedeniyle listelendi.

## early-alpha 0.1.96 — Reset standardı: dış gözden geçirme düzeltmeleri

- Microchip SLE: `ALn` etkinken çıkış `ADn`'nin tersine gider (`Q = !ADn`); önceki metin polariteyi
  ters veriyordu.
- Stratix 10 Hyper-Register'ları 0 ya da 1 açılabilir (Agilex'te 1); tablo ve karşılaştırma
  düzeltildi.
- Intel bellek bloklarında clear yalnızca blok çıkışına etki eder; Stratix 10 / Agilex M20K ve
  MLAB'de yalnızca çıkış latch'i ve çıkış register'ı (önceki metin "giriş / çıkış" diyordu).
- RST-04 netleştirildi: köprü girişindeki kapıya yalnızca statik hard reset kaynakları girer;
  çıkıştan sonra mantık yasağı ile giriş kapısı ayrı ayrı gerekçelendirildi.
- SmartFusion2 / IGLOO2: `CoreResetP` MSS / MDDR / FDDR / SERDES kullanılıyorsa zorunlu; yalnızca
  fabric kullanan tasarımda `POWER_ON_RESET_N` + PLL kilidi köprüye bağlanır (standart seçimi).
- RTG4: `RGRESET`'in üçlenmiş girişi ve AN4829 (eski AC463) eklendi.
- 2045 ömür uzatmasında entegre HBM2E'li Agilex 7 istisnası eklendi.
- Yeni kural RST-24: köprü flip-flop'ları sentezde korunur (`preserve` / `syn_preserve` /
  `ASYNC_REG`) ve Quartus'ta `SYNCHRONIZER_IDENTIFICATION` ile senkronlayıcı olarak tanıtılır.

## early-alpha 0.1.95 — Değişiklik günlüğü düzeltmesi

- 0.1.94 günlüğündeki "`.sby` satır içi yorumu hata verir" iddiası kaldırıldı: SymbiYosys
  `[engines]` bölümünde satır içi yorumu siler; o satır hatalı değildi.

## early-alpha 0.1.94 — AXI doğrulama standardı gözden geçirildi

- `docs/AXI_VERIFICATION_STANDARD.md` reset standardıyla aynı biçime getirildi: amaç ve temel
  kararlar, ajan prosedürü, kural kimlikleri (AXV-01..AXV-26), kapanış ölçütleri, istisnalar,
  bağlantılı kaynaklar; kod örnekleri çıkarıldı.
- Düzeltilen hatalar: AXI4 / AXI4-Lite içeriği Issue L'de değil Issue J'de spesifikasyondan
  çıkarıldı (kaynak sürüm Issue H.c); Manager / Subordinate adı Issue H.b ile geldi; "EXTREME_STALL"
  bir AMD VIP profili değil (profiller araçtan bağımsız P0..P3 olarak tanımlandı); UVVM lisansı
  Apache-2.0.
- Eklenenler: Altera ve Microchip araç akışları (Altera AXI4 BFM'leri, Siemens VIP Intel FPGA
  Edition, Libero BFM'leri, CoreAXI4Interconnect); ilk değersiz RTL için formal ayarı
  (`F_OPT_INITIAL = 0`); VHDL tasarımların GHDL-Yosys ile formal doğrulanması; reset standardına
  bağlantı.

## early-alpha 0.1.93 — Reset standardına gerekçe bölümü

- `docs/RESET_STANDARD.md` başına "Amaç ve temel kararlar" bölümü eklendi: belgenin neden var
  olduğu, hedef (bütün Altera / Microchip ailelerinde en az değişiklik ve bedel) ve bu hedeften
  çıkan kararlar (tek reset yapısı ve elenen seçenekler, aile farkının kenarlara itilmesi, az reset,
  active-low polarite, AMD yaklaşımının neden temel alınmadığı), her biri kaynaklı.

## early-alpha 0.1.92 — UART doğrulaması çalışan sıralayıcıyı sorar

- **UART arayüzü → Validation:** UART bir komut sıralayıcının altındaysa ve sıralayıcı program
  çalıştırıyorsa doğrulama başlamadan uyarır. Program çalışırken sıralayıcı PC'nin yazmalarını
  reddettiği için doğrulama "hexbus hatası" ile düşüyordu. Seçenekler: *Durdur ve doğrula*
  (en üstteki sıralayıcıdan başlayarak durdurur, rapora yazar), *Yine de doğrula*, *İptal*.
- 0.1.91 günlüğündeki kaynak sayısı düzeltildi (21).

## early-alpha 0.1.91 — Reset standardı: Altera ve Microchip aile kapsamı

- `docs/RESET_STANDARD.md` artık Altera (Intel) ve Microchip (Microsemi, Actel, Atmel) markalarının
  bütün FPGA, CPLD ve SPLD ailelerini kapsıyor: güncel, olgun ve durdurulmuş aileler Bölüm 5'te
  tablo halinde, her ailenin reset donanımı, ek kuralları ve kaynağıyla.
- Yeni kurallar: RST-22 (Hyperflex ailelerinde yüksek hızlı bloklar senkron reset; Stratix 10,
  Agilex 3 / 5 / 7 / 9) ve RST-23 (ürün terimli CPLD / SPLD'de reset kaynağı seçimi).
- Reset Release IP bütün SDM ailelerinde (Agilex 3 / 5 dahil) zorunlu olarak yazıldı.
- Kaynaklara 21 yeni üretici dokümanı eklendi (LAB kontrol sinyalleri, Agilex 3 / 5, PolarFire Core,
  AC380, RTAX, ATF15xx, ATF22V10).

## early-alpha 0.1.90 — Reset standardı yeniden yazıldı
- `docs/RESET_STANDARD.md` (main'den alındı) proje bağımsız, yapay zeka ajanlarının uygulayacağı
  bir standart olarak yeniden yazıldı:
  - Birincil hedef Intel / Altera ve Microchip.
  - Kimlikli kurallar (`RST-01` … `RST-21`), her biri ZORUNLU / YASAK / ÖNERİLİR olarak işaretli.
  - Her kuralın gerekçesi üreticinin çevrimiçi dokümanına bağlantıyla veriliyor: Intel Design
    Recommendations ve Design Assistant kuralları, Microchip PolarFire reset kılavuzu ve
    CORERESET_PF / CoreResetP, AMD UG949 / WP272, Arm AXI, Cummings SNUG 2003, NASA rehberi.
  - Ayrıca: aileye özgü notlar (Hyperflex, RTG4, AMD, Lattice, ürün terimli CPLD), istisna kuralı,
    denetim listesi.
- Kod örnekleri ve projeye özgü geçiş planı çıkarıldı. Doğrulanamayan iddialar kaldırıldı ya da
  düzeltildi.

## early-alpha 0.1.89 — VHDL eşdeğerlik taraması
- `python3 ips/uart/vhdl/equiv.py --sweep`: `axiluart_phy` için generator'ın sunduğu her FIFO
  derinliği (LGFLEN 2–10) ile her HAS_TX / HAS_RX / HAS_DE / HAS_RE / HAS_FLOW kombinasyonu,
  toplam 288 set.
  - 31/32 bitlik reset değerleri (INITIAL_SETUP, DEF_CTRL, DEF_TIMING) her sette farklı: kimi
    generator'ın yazdığı gibi, kimi rastgele. Böylece her bit bazı setlerde 0, bazılarında 1.
  - Davranış ispatı başarısızlık sayılıyor. FF / CARRY / LUTRAM sayısı farkları ayrıca listeleniyor.
- `equiv.py`: GHDL 4.1 büyük FIFO'larda ara sıra kendi iç hatasıyla duruyor ("GHDL Bug occurred");
  böyle bir çalıştırma tekrarlanıyor. Verilog ve VHDL ayrı Yosys süreçlerinde okunuyor.

## early-alpha 0.1.88 — uart IP'si VHDL-93'te
- `ips/uart/vhdl/`: UART'ın bütün Verilog'u elle VHDL-93'e çevrildi. Dosyalar:
  `skidbuffer`, `ufifo`, `rxuart`, `txuart_v2`, `axiluart_v2`, `uart_phy_adapter`, `axiluart_phy`.
  Entity, generic ve sinyal adları Verilog'dakiyle aynı; yorumlar ve lisans başlıkları korundu.
  ZipCPU'nun `FORMAL` bölümleri ve `USE_LITE_UART` seçeneği çevrilmedi.
- Kanıt `ips/uart/vhdl/equiv.py` ve `tests/test_uart_vhdl.py` ile:
  - Her modül, 3–8 parametre setinde, Verilog aslıyla çevrim çevrim eşdeğer. İspat Yosys + GHDL
    `equiv_induct` ile yapıldı; flip-flop ilk değerleri de karşılaştırıldı.
  - `synth_xilinx` sonucunda FF, CARRY4 ve LUTRAM sayıları aynı. LUT sayısı eşleyiciye göre birkaç
    yüzde aşağı ya da yukarı oynuyor; varsayılan `axiluart_phy`: Verilog 625, VHDL 617.
  - Dosyalar `ghdl --std=93 -Wall` ile uyarısız derleniyor.
  - VHDL'den çıkan netlist IP'nin Verilog testbench'lerini geçiyor: 40 formatlı loopback, parity, PHY.
- `_pk` sarmalayıcı ve IP kütüphanesi şimdilik Verilog; VHDL'e geçiş `PLAN.md`'de sırada.

## early-alpha 0.1.87 — uart IP yol haritası
- `ips/uart/docs/PLAN.md`: kararlaştırılan iki iş. Önce bütün UART Verilog'unun okunabilir
  VHDL-93'e çevrilmesi (çalışma farkı yok, kaynak tüketimi aynı, Yosys + GHDL ile formal
  eşdeğerlik ispatı); sonra bloklu UART (tek AXI arayüzüne parametrik sayıda kanal ve port,
  üretilen register haritası, doğrulama planı).

## early-alpha 0.1.86 — Eski IP adı dönüşümü kaldırıldı
- early-alpha boyunca geriye dönük uyumluluk yok: 0.1.85'te eklenen `axiluart_phy` → `uart`
  dönüşümü (`model.RENAMED_IPS`) ve testi kaldırıldı. Eski adla kaydedilmiş projeler yeniden
  oluşturulmalı (IP'yi `ips/uart` kütüphanesinden ekle).

## early-alpha 0.1.85 — UART PHY IP'sinin adı artık uart
- IP'nin AXIL Studio'daki adı `uart`: paket klasörü `ips/uart`, kütüphane `uart.axlib.json`, IP
  tanımı, arayüz ve generator kimliği `uart`; görünen adlar "UART" ("UART üreteci"). Örnek proje
  `ips/uart/examples/uart_demo.axproj.json`.
- Verilog üst modülü ve dosyaları değişmedi (`axiluart_phy`, `axiluart_phy_pk`): kartta / Vivado
  projesinde modül adına bağlı her şey aynen çalışır. Dışa aktarılan dosyalar `ip/uart/` altına gider.
- Eski adla (`axiluart_phy`) kaydedilmiş projeler ve kütüphaneler açılırken kendiliğinden `uart`'a
  döner: IP tanımı, adres haritası girdileri, arayüz, generator blokları, `@studio/ips/...` kaynak
  yolları ve kütüphane yolları (`model.RENAMED_IPS`).
- **Dikkat:** sistem C başlığındaki IP makroları IP adından türer: `AXILUART_PHY_SETUP_OFFSET` gibi
  adlar artık `UART_SETUP_OFFSET`. Başlığı yeniden üreten yazılım bu adlara geçmeli; örnek başına
  adlar (`UART0_BASE`, `UART0_PHY_CTRL` …) değişmedi.

## early-alpha 0.1.84 — UART self-test'i: 2 telli + 2 telli bus, iki yön
- `uart_selftest.s`: yeni `SWAP` ayarı. 1 olunca testler bitince roller değişir (B gönderir, A alır)
  ve hepsi ters yönde tekrarlanır. 4 telli kurulum: iki UART'ın her birinin 2 telli RS-485
  transceiver'ı aynı bus'ta; gönderen `0x41` (DE high, TX açık, RX kapalı), alan `0x80` (DE low, RX
  açık). Alıcının PHY_CTRL'i önce yazılır, iki sürücü bus'ta çakışmaz.
- D-mem: D[11] çalışan yön, D[32] ilk hatanın yönü (0 A → B, 1 B → A).
- Baud tablosu yerine `dobaud` alt programı; tur sayacı tek karşılaştırmaya indi. Program hâlâ
  511 / 512 komut.
- Simülasyon: ortak bus modeli (DE high iken sürer, /RE low iken okur, boş bus 1). 2 telli + 2 telli
  bus iki yönde geçer (976 kontrol); B'nin transceiver'ı süremeyince ilk hata B → A yönünde DATA.

## early-alpha 0.1.83 — PC'siz UART self-test'i; doğrulama hatalarının nedeni
- UART doğrulaması: SLVERR ile biten bir erişimin rapordaki açıklaması olası nedeni söyler (UART'ın
  üstündeki sıralayıcı program çalıştırırken PC'nin yazmalarını reddeder; durdur ya da PT_WR_RUN).
- "TX FIFO stays full" artık "Hexbus communication" değil, **UART transmitter** hatası olarak
  raporlanır: hexbus bağlantısı çalışıyor, UART göndermiyor.
- **`ips/axiluart_phy/examples/selftest/uart_selftest.s`:** cmd_seq için PC'siz, otonom loopback
  self-test'i (511 / 512 komut). Tek UART (TX→RX kablo, ya da 2 telli RS-485'te echo ile kablosuz)
  ya da iki UART. Her baud hızında 40 formatın hepsi, dolu FIFO burst, TX_EN tutma, TX reset, break,
  RX taşması, RX_EN, polarite, half duplex / echo, DRIVING ve DE durum bitleri; iki UART'ta parity
  ve frame hatası enjeksiyonu; bir kez register testleri. Sonuç D-mem'de (geçti / kaldı, sayaçlar,
  ilk hata, test başına hata); register'lar sonda geri yüklenir; soak modu.
- `sim/run_selftest.py`: program gerçek RTL'de (cmd_seq + iki axiluart_phy) dört bağlantıyla çalışır:
  tek ve iki UART geçer, kopuk ve ters hat hatayla yakalanır.

## early-alpha 0.1.82 — Kırmızı-yeşil LED şovu (cmd_seq + axilgpio)
- `examples/cmd_seq_led_fade/led_show_rg.s`: 3 kırmızı + 3 yeşil LED (`o_gpio[0..5]`) için PCS
  programı. Her LED'de 16 kademe yazılım PWM'i; efektler: kuyruklu yıldız, düello (kırmızı ↔ yeşil
  nefes), buluşma, doldur, parıltı, flaşör. Hız ve efekt çalışırken D-mem'den seçilir.
- `sim/run_show_rg.py`: program gerçek RTL'de (cmd_seq + axilgpio) çalıştırılır, her kare Python
  modeliyle karşılaştırılır; `run_show.py` başka şov programlarını da denetleyebilir.

## early-alpha 0.1.81 — Her ARINC 429 örneği kendi ayarıyla; IP ayarları System Builder'da
- **Örnek başına ayar** (0.1.80'deki "IP başına tek ayar" geri alındı): aynı projede farklı ayarlı ARINC 429'lar
  (örn. 2 RX ve 4 RX, farklı saat) olabilir. HDL'i kendisi yazan üreticiler (`"wrap": false`, eski `"scope": "ip"`
  yerine) her örnek için çalışır:
  - Üreticinin verdiği register haritası **örneğin** haritası olur; IP'nin kendi haritası değişmez. Debug Bridge,
    C header ve adres penceresi örneğin haritasını kullanır (örn. RX'siz bir ARINC 429 4 KB'lık pencereye sığar).
  - Export'ta her örneğe kendi slave'i (`<örnek>_axil.v`, `_pk.v`) ve üreticinin yazdığı dosyalar
    (`<örnek>_ip.vhd`) yazılır; modül adları örnekten türediği için çakışmaz. Ortak kaynaklar bir kez kopyalanır;
    bütün örneklerin kullanmadığı kaynak (depodaki `arinc429_ip.vhd`) export'a girmez.
  - Bir örneği yeniden adlandırmak üretici ayarlarını kaybettirmez (önceden tüm üreticilerde kayboluyordu).
  - Kayıtlı harita bozuksa örnek IP'nin kendi haritasına döner.
- **System Builder → IP AYARLARI kartı**: üreticisi olan bir örnek seçilince sağ panelde üretici, durum etiketi
  (yapılandırıldı / varsayılan), üreticinin bildirdiği değerler (saat, RX kanalı, RAM'ler, register sayısı …)
  kutucuklar halinde ve *Configure…* düğmesi. Ayar değişince register haritası ve adres bilgisi hemen güncellenir.
- **UART, GPIO ve hexbus de aynı kartı kullanır**: SDK artık her üreticinin ayarlarını etiket ve birimleriyle
  (`shown`, yalnız etkin alanlar) yazar; kartta ayarlar kutucuklarda, üreticinin hesapladığı değerler
  (gerçek baud, baud hatası, register'lar …) altta **SONUÇ** listesinde görünür. Üreticisi olan master
  (hexbus) bağlantı sayfasında **MASTER AYARLARI** kartıyla oradan yapılandırılır.
- **Add → Command sequencer…**: sol paneldeki Add menüsünde, System menüsünde ve sağ tık menüsünde; alt sistem
  penceresi türü "Command sequencer" seçili olarak açılır (ad SEQ_0, SEQ_1 …).
- HDL Generator ve System Builder üretici penceresini ortak koddan açar (`tools/gen_config.py`).
- ARINC 429 (a429 deposu): üretici her örnek için `<örnek>_ip` entity'si ve `<örnek>_axil` slave'i üretir.
  Örnek adlı top ile a429'un entegrasyon testleri (AXI okuma/yazma, TX→RX loopback) geçti; 4 RX'li örnek
  GHDL'de sentezlendi.

## early-alpha 0.1.80 — ARINC 429 IP'si HDL Generator'dan yapılandırılır
- **IP üreticileri** (`"scope": "ip"`): ayarları yalnız parametre değil, register haritasını ve IP'nin kendi top
  dosyasını da değiştiren IP'ler için yeni üretici türü. IP başına tek yapılandırma vardır; HDL Generator IP'yi
  bir kez listeler, System Builder'da herhangi bir örneğin *HDL bloğunu yapılandır* komutu da onu açar.
  - Üreticinin döndürdüğü `regspec` IP'nin projedeki register haritası olur; Debug Bridge, C header ve üretilen
    AXI4-Lite slave yeni haritayı izler, adres penceresi gerekirse büyür.
  - Üreticinin döndürdüğü `files` (örn. `arinc429_ip.vhd`) export'ta IP'nin aynı adlı kaynak dosyasının yerine
    yazılır, derleme sırası korunur. Dosya listesinde "generator üretti" olarak görünür.
  - Üreticiye IP'nin slave modül adı (`module`) gönderilir; IP projede başka adla kullanılsa da dosyalar uyumlu kalır.
  - Bozuk sonuç (geçersiz register haritası, klasörlü dosya adı) reddedilir, IP'nin haritası değişmez.
  - SDK: `Result.regspec`, `Result.files`, `axil_gen.REQUEST`; parametresi olmayan üreticide sonuç tablosunun
    sonundaki boş satır kalktı.
- **ARINC 429** (a429 deposu): `generator/` klasöründe IP üreticisi. Saat, RX kanal sayısı, TX / TX BIT, Word /
  Error RAM derinliği, Bit Diagnostic, RAM stili ve top portları HDL Generator'daki *Configure…* penceresinden
  seçilir; HS / LS preset'leri saatten hesaplanır. Varsayılan ayarlar depodaki `arinc429_ip.vhd` ve kütüphanedeki
  haritanın aynısını verir. Kütüphane kaydına `"hdl_gen": "arinc429"` eklendi.
- HDL Generator: IP üreticisinin bloğunda "Packed AXI wrapper" kutusu gösterilmez (top portlarını üretici seçer).
- Testler: `tests/test_ip_generator.py` (örnek bir IP üreticisiyle register haritası, kaynak değişimi, bozuk
  sonuçlar; a429 deposu yanındaysa ARINC 429 üreticisi). 2, 4 ve 16 RX ile üretilen VHDL GHDL'de, slave
  Icarus Verilog'da hatasız derlendi.

## early-alpha 0.1.79 — Bozuk dosyalar programı kilitlemez
- **Takılma düzeltildi**: elle düzenlenmiş ya da bozulmuş bir proje, kütüphane veya register spec dosyasında bir bit
  alanının konumu ya da genişliği dev bir sayı olunca (örn. `"width": 1099511627776`) maske hesabı milyonlarca bitlik
  bir sayı üretmeye çalışıyor, program yanıt vermez olup belleği tüketiyordu. Bit alanları artık okunurken
  denetlenir: `lsb` 0–31, `width` 1–32, ikisi birlikte 32 bite sığmalı.
- **Dosya okunurken denetim** (`core/filecheck.py`): proje, IP kütüphanesi ve register spec dosyalarındaki değerlerin
  türü ve sınırları açılırken kontrol edilir (adlar metin, adresler 32 bit, listeler liste …). Uymayan dosya yarım
  açılmaz; yeri belirten tek bir hata mesajıyla reddedilir (örn. `ips[0].registers[3].fields[1].width: 0 is outside
  1…32`). Önceden bu tür dosyalar açılıyor, sonra her yeniden çizimde hata veriyordu.
- **Kayıtlar yarım dosya bırakmaz**: cmd_seq programları (`.s`), blok çalışma alanı ve HDL Editor dosyaları artık proje
  dosyası gibi önce geçici bir dosyaya yazılıp yerine konur; kayıt sırasında disk dolsa ya da program kapansa eski
  dosya sağlam kalır.
- Doğrulama: örnek projeleri rastgele bozan 13 000 denemelik fuzz koşularında takılma ve beklenmeyen hata yok
  (önceden 3000 denemede 35 takılma ve 30'dan fazla farklı çökme). Yeni testler: `tests/test_filecheck.py`.

## early-alpha 0.1.78 — README güncel
- README'de kaldırılan **Wrapper** aracına ve eski Interconnect listesine yapılan atıflar düzeltildi; `--tool`
  listesi bugünkü araçları gösterir (`regmap | system | hdlgen | debug | library`), dosya düzeni tablosuna
  `system_builder.py`, `hdl_generator.py` ve yardımcıları eklendi.
- Sağ panel anlatımı panelde düzenlenen ayarlara, port sıralamasına ve HDL Generator'a taşınan wrapper
  stiline göre güncellendi.

## early-alpha 0.1.77 — Sade sağ panel, ayarlar panelde
- **Sol panel**: lejantta yalnızca Master, Slave, Interconnect ve Bridge (sequencer) kaldı.
- **Sağ panel** yeniden düzenlendi: üstte tür satırı (küçük büyük harf), ad ve etiket; altında ad–değer
  ızgaraları (adresler monospace, seçilebilir). Port adları kısaldı: `S0`, `M0`.
- **Slave ve alt sistem ayarları panelde düzenlenir**, alttaki Edit / düğme bölümü kalktı: ad, base (yanında kilit),
  boyut, harici slave'de kullanılan bayt; alt sistemde tip (slave grubu / cmd_seq), kendi penceresi ve cmd_seq
  parametreleri (I-mem / D-mem bitleri, zaman aşımları). Yazmaç haritası, HDL Generator, bağlantıya git ve sil
  başlığın sağında küçük simgeler.
- **Bağlantı sayfası**: master'lar ve slave'ler ↑ ↓ ile yeniden sıralanır (bir alt sistemin M0'ı sabit);
  modül adı burada kalır.
- **Wrapper biçimi HDL Generator'a taşındı**: bir interconnect bloğu seçildiğinde "Packed AXI wrapper for HDL
  Designer" kutusu tüm interconnect'ler için ayarlar.

## early-alpha 0.1.76 — Her alt sistemde bir komut sıralayıcı
- **Kural**: bir alt sistem = köprü (cmd_seq ya da düz bridge) + arkasındaki ağaç; bir alt sisteme ikinci bir
  komut sıralayıcı bağlanmaz. Sıralayıcının register'ları alt sistem penceresinin başında durur, gerisini alt bus'a
  geçirir. Aynı birimleri başka bir sıralayıcıyla sürmek için bir alt seviyede yeni bir alt sistem kurulur
  (ölçüm: iki 1×2 crossbar, bir 2×4 crossbar'dan yaklaşık %40 daha az mantık harcar; flip-flop sayısı aynı).
- 0.1.71'de gelen `drives` (slave'i olmayan bir sıralayıcının başka bir alt sistemin interconnect'ine ek master
  olarak bağlanması) kaldırıldı: sağ paneldeki **Drives**, *Ekle → Bir alt sistemi süren komut sıralayıcı…*,
  ağaçtaki paylaşılan interconnect ve soluk slave satırları, diyagramdaki sıralayıcı hatları. Projedeki eski bir
  `drives` alanı okunurken yok sayılır.
- Kalanlar: sol paneldeki çoklu master gösterimi (ek master'lar, örn. bir DMA, `UART_DMA ↗` ile aynı çizgiye
  bağlanır), diyagramda tek hat gösterimi, simetrik yerleşim ve master'larına ortalanmış interconnect'ler.

## early-alpha 0.1.75 — Simetrik diyagram yerleşimi
- Sistem diyagramında her interconnect'in master'larının ortası slave'lerinin ortasıyla aynı hizadadır: bloklar hep
  üstten dizilmez, her blok kendi alt ağacının ortasında durur (hexbus ana interconnect'in slave'lerinin, bir bridge
  kendi interconnect'inin slave'lerinin ortasında).
- Interconnect kutusu master'larının ortasına ortalanır: bridge'den (yeşil blok) çıkan hat kutuya tam ortadan
  girer; kutu portlarını sarar, üstte ve altta eşit boşluk kalır (eskiden alt ağacın tepesinden aşağı uzuyordu).
- Direct link'in iki ucu da ortalanınca birlikte kayar, hat düz kalır; sıralayıcı hatları yeni yerlere bağlanır.

## early-alpha 0.1.74 — Çok kanallı bağlantılar tek hat olarak
- Diyagramın çok kanallı görünümlerinde (AXI Lite, AXI tam, HDL Designer REQ / RSP) her bağlantının kanalları
  yalnızca iki uçta, okları ve adlarıyla ayrı çizgiler olarak görünür; aradaki yol tek kalın bir hat (bus) olarak
  gider. Sıralayıcının yönlendirilmiş hattı da böyledir. Tek çizgili görünüm (Master / slave) değişmedi.
- Bloklar arası boşluk büyüdü: yatayda uçlardaki kanallar için, dikeyde bloklar arasında (çok kanallı
  görünümde 34 px, tek çizgide 26 px).

## early-alpha 0.1.73 — Sıralayıcı diyagramda tek blok, bağlantısı tam çizilir
- **Diyagram**: başka bir alt sistemi süren sıralayıcı artık bir yerde master, bir yerde bridge olarak iki kez
  görünmez. Tek bloktur (adres haritasındaki yerinde) ve M portundan sürdüğü interconnect'teki master portuna
  (`M1`, `M2` …) gerçek bir hat çekilir. Hat sıralayıcının sağından çıkar; hedef daha derindeyse aradaki alt
  sistemin yanında ayrılan boş bir sıradan geçer, hedefin şeridinden porta iner. Kestiği çizgilerde boşluk
  bırakır. AXI kanal görünümlerinde de kanallar paralel, birbirini kesmeden döner. Sıralayıcı hedefin üstündeyse
  portu interconnect'in başına yakın, altındaysa alta konur.
- Bridge bloğunda sürdüğü yer yazar: `Sequencer → SEQ_UART`.
- **Sol ağaç**: bir satır kapatılınca altındaki bağlantı düğümleri (interconnect / direct link işaretleri) artık
  ağacın en üstüne fırlamıyor; kapalı satırların düğümleri çizilmiyor.

## early-alpha 0.1.72 — Proje satırı geri geldi
- Sistem ağacında en üstte yine proje durur; en üst seviye master'lar (örn. hexbus) onun altındadır. Proje satırına
  tıklamak otomatik adres ayarlarını açar, okuyla tüm ağaç kapanır.

## early-alpha 0.1.71 — Alt sistem ve sıralayıcı ayrıldı, master'lar ağacın kökünde
- **Model**: komut sıralayıcı artık bir alt sistemden ayrı da durabilir. İçinde slave olmayan bir sıralayıcı
  `drives` ile başka bir alt sistemin interconnect'ine bir master daha olarak bağlanır (sağ panelde **Drives**,
  *Ekle → Bir alt sistemi süren komut sıralayıcı…*). Port sırası: MASTER0 alt sistem, sonra onu süren sıralayıcılar,
  sonra ek master'lar. Ad değişince bağ izlenir, alt sistem silinince bağ kalkar; `_inst.v` şablonu
  `M_AXI_*: MASTER1 of axil_xbar_SEQ_UART` yazar.
- **Kural (döngü yok)**: sıralayıcı yalnızca bulunduğu bus'taki kardeş alt sistemi ya da onun altındakileri sürer;
  kendisini, içinde durduğu alt sistemi ya da üstündekileri süremez. İhlal, hedefin olmaması ve hem sürüp hem slave
  tutmak doğrulamada hata verir.
- **Sistem ağacı**: en üstte proje, altında en üst seviye master'lar. Master ve bridge satırlarında açma / kapama oku.
  Başka yerde duran master'lar italik `↗` satırı ve *also drives this* ile anılır (M0 / M1 yok). Süren sıralayıcı
  paylaşılan interconnect'i (`paylaşılan ↗`) ve hedefin slave'lerini soluk gösterir. Açıklamaya
  "Aynı interconnect'in başka bir master'ı" eklendi.
- **Diyagram**: süren sıralayıcı paylaşılan interconnect'in master'ları arasında `SEQ_LOG ↗` olarak durur.

## early-alpha 0.1.70 — Master'lar sağdan, slave'ler soldan
- Ağaç çizgileri ikonların içinden geçmez: bir bağlantının çizgisi master'ların **sağından** çıkar, düğümün
  ortasından geçer ve slave'lere **soldan** girer. Akış yönü ok gerekmeden okunur.
- Bir bağlantının ek master'ları (örn. *DMA0*, *UART_DMA*) slave'lerle değil ilk master'la aynı hizada durur ve
  aynı çizgiye sağdan bağlanır.

## early-alpha 0.1.69 — Her bağlantının kendi satırı
- Tek master'lı bağlantılar da çok master'lılar gibi görünür: düğüm süren bloğun altında kendi satırındadır ve
  bağlantının adını taşır (`axil_xbar_SEQ_MAIN · 1×2` ya da `→ direct link`); slave'ler onun altından ayrılır.

## early-alpha 0.1.68 — Birden fazla master System Builder ağacında
- Bir bağlantıda birden fazla master varsa ağaç hepsini gösterir: ilk master bağlantıyı sürer, diğerleri
  (örn. *DMA0*, bir bridge'in ek master'ı *UART_DMA*) onun altında durur ve oku onun çizgisine dönük olarak katılır.
  Önceden ek master'lar ya proje altında bağlantısız kalıyor ya da slave gibi görünüyordu.
- Düğüm böyle bağlantılarda kendi satırına iner ve interconnect'in adını taşır (`axil_xbar · 2×1`); slave'ler
  düğümün altından ayrılır. Satıra ya da düğüme tıklamak bağlantıyı seçer.
- Interconnect düğümü ve diyagram rozeti `⇉` yerine çapraz çizgili interconnect işaretini kullanır.

## early-alpha 0.1.67 — Hub özetlerinde tekil / çoğul
- Araçların altındaki proje özetleri tekilde doğru yazar (*1 IP*, *1 connection*, *1 file*); a429 paketi ve projesiyle
  denendi (paket sorunsuz yüklenir, IP arayüzü bulunur, System Builder ve HDL Generator hatasız).

## early-alpha 0.1.66 — İkonlar, adlar ve menüler bir arada
- **System Builder** ikonu bir bloğun iki bloğu sürdüğü şema; **HDL Generator** için yeni ikon (üzerinde `</>` olan
  kaynak dosyası). Yeni ikonlar hub'da, araç pencerelerinde ve *HDL'i göster* düğmelerinde aynı.
- Araç açıklamaları güncel adlarla yazıldı (bridge, bağlantı, interconnect, doğrudan bağlantı); bağlantı türü her
  yerde **Auto / Interconnect / Direct link** (önceden yer yer *Crossbar / Direct*). HDL Generator'daki *Interconnect
  ayarları…* düğmesi artık *System Builder'da bağlantılar…*; dosya grupları *Interconnect'ler* ve *Komut sıralayıcılar*.
- Her araç penceresinde **Araçlar** (Ctrl+1 … Ctrl+5, diğer araca geç) ve **Yardım** menüsü; HDL Generator'a kendi
  **HDL** menüsü (blok ekle, ayarla, editörde aç, dışa aktar, export klasörü, üreticileri yenile).
- Pencere başlıkları tek biçimde: *proje — araç — AXIL Studio* (proje yokken proje adı yazmaz).

## early-alpha 0.1.65 — Araçlarda proje bilgisi
- Araçlar proje açmadan da açılır (soluk / kapalı değil).
- Proje açıkken araç listesi *Araçlar · bu projede* olur; her aracın altında projedeki durumu: Register Map Editor
  IP ve register sayısı, System Builder blok ve bağlantı sayısı, HDL Generator export edilecek dosya sayısı (sorun
  varsa turuncu), Debug Bridge bağlı / bağlı değil.

## early-alpha 0.1.64 — Başlatıcıda açık proje
- Başlatıcının üstünde **proje kartı**: proje yokken *Açık proje yok* (Yeni / Aç kartta, araçlar soluk ve kapalı);
  proje açıkken *AÇIK PROJE*, büyük adı, kayıt yolu, kaydedilmemiş değişiklik rozeti, **Kaydet** ve **Projeyi kapat**.
- Proje adı karttan **yeniden adlandırılır** (kalem düğmesi ya da çift tık; geri alınabilir).
- **IP'leri yönet** proje açmadan da kullanılır. Açık proje Son kullanılanlar listesinde tekrar görünmez.
- Pencere başlığı *proje — AXIL Studio*. Proje açıldıktan sonra Son kullanılanlar listesinin bir an üst üste
  binmesi giderildi.

## early-alpha 0.1.63 — Ağaçta ve diyagramda tıklanır bağlantılar
- System Builder ağacında bağlantı şeritleri kalktı. Her blok onu süren bloğun altında; üst bloktan çıkıp alt
  blokta biten dirsek çizgiler bağlantının rengindedir (turuncu: interconnect, yeşil: doğrudan bağlantı, ikisi de
  düz çizgi). Süren bloğun altındaki düğüm (`⇉` / `→`) bağlantının kendisidir.
- Diyagramda her bağlantının rozeti var (`→ direct` kablonun üstünde, `⇉ n×m` interconnect'in üst kenarında).
- Düğüme ya da rozete tıklamak bağlantıyı seçer ve türünü değiştiren menüyü açar (Auto / Interconnect /
  Direct link, ayrıca bu bağlantıya ekle); geçersiz seçenek soluk ve nedeniyle gösterilir. Seçili bağlantı
  ağaçta ve diyagramda halkayla işaretlenir. Sağ tık menüsünde *Bağlantı…*.

## early-alpha 0.1.62 — Bağlantılar ve bridge'ler
- System Builder ağacı **projeyle** başlar; bus düğümleri yok. Her slave grubunun başında ona ulaşan **bağlantı**
  şerit olarak durur (interconnect: modül adı, doğrudan bağlantı: `master → slave`); derinlik eklemez.
- Bağlantı seçilince sağda türü, modülü, master'ları ve slave'leri; bridge seçilince penceresi ve iki tarafı;
  proje seçilince adres başlangıcı ve bağlantı listesi.
- Diyagramda alt sistemler **BRIDGE** başlıklı bloklar; komut sıralayıcılar *Command Sequencer* yazar. Adres
  haritasında aynı giriş alt sistem olarak kalır.

## early-alpha 0.1.61 — Ana bus, adres çözme, palet
- "Top bus" adı **Main bus / Ana bus** oldu.
- **cmd_seq adresin tamamını çözer** (`ADDR_CHECK`, `SELF_HI`, `FWD_BASE`, `FWD_MASK`; üretilen `_pk` dosyaları
  bunları kullanır): kendi penceresi ve ilettiği pencere dışındaki her erişime kendisi DECERR döner. Böylece
  hexbus → cmd_seq doğrudan bağlantısında ve crossbar'sız alt sistemlerde yanlış adres başka bir register'a düşmez.
  Yeni test: `hdl/cmd_seq/verif/tb_addr_check.v`.
- Ana bus'ta **Auto** tek slave'e doğrudan bağlantıyı yalnızca o slave adresi kendisi çözüyorsa (cmd_seq) seçer;
  düz bir IP'nin önüne crossbar konur. Bağlantı bölümündeki uyarı metni kaldırıldı (açıklama `?` düğmesinde).
- Blok renkleri daha yumuşak, uyumlu bir palete geçti; crossbar başlığı açık bant ve koyu yazıyla.

## early-alpha 0.1.60 — System Builder düzeni
- System Builder taslaktaki düzene geçti: solda tek **Sistem** ağacı (üst bus, master'lar, alt sistemler ve
  slave'ler; rol rengi, `xbar` / `direct` etiketi, adres), arama ve **Ekle** menüsü; sağda seçime göre değişen panel
  (bus: adres, bağlantı, master'lar, slave portları · slave: adres, bağlantı, Register Map Editor / HDL Generator).
- Üst çubukta artık yalnızca *İçe aktar*, *Dışa aktar* ve *HDL'i göster* var; slave / alt sistem / master ekleme ve
  register haritasını düzenleme Ekle menüsüne, sağ panele, sağ tık menüsüne ve System menüsüne taşındı.

## early-alpha 0.1.59 — System Builder
- **System Builder**: Address Map Editor ile Interconnect Configurator tek araçta birleşti. Solda bus'lar ve adres
  varsayılanları, ortada **Adres haritası / Diyagram / Pinler** görünümleri, sağda seçili bus'ın bağlantısı,
  master'ları ve slave portları. Seçim ağaç, bus listesi ve diyagram arasında eşlenir. Eski araçlara giden her
  bağlantı (HDL Generator, IP Library, Debug Bridge) System Builder'ı açar.
- **Bus bağlantısı: Auto / Crossbar / Direct** (her bus için). Auto yalnızca birden fazla master ya da slave varsa
  crossbar üretir; **üst bus da** buna dahil: hexbus'ın arkasında tek slave varsa `axil_xbar` üretilmez, hexbus
  doğrudan o slave'e bağlanır. Crossbar her zaman crossbar (adres çözme ve decode hatası için); Direct yalnızca
  bir master ve bir slave ile.
- **Diyagram**: rol başına ayrı renk (master mor, crossbar kehribar, slave IP mavi, alt sistem teal, harici gri);
  her bağlantının master ucunda **M**, slave ucunda **S** rozeti, direkt bağlantılarda *direkt* etiketi.

## early-alpha 0.1.58 — HDL Generator: bölümlü bloklar
- **Bölümler**: Masters (Interconnect'teki hexbus ve sıralayıcı köprüleri, kendiliğinden; ayarlanmamışsa
  işaretli), Slaves, Interconnect, Sequencers, Elle eklenen. Her blok işaretlenebilir, altında dosyaları.
- **Seçilenleri export et**: yalnızca işaretli bloklar yazılır; diğer dosyalar ve `export.json` kayıtları korunur.
- **Editörde aç**: Notepad++ (kuruluysa) ya da yerleşik editör (kaydet, geri al, bul, satıra git).
- **Blok ekle…** penceresi: kütüphaneden IP, üreticili blok ya da hazır modülü sarma.
- **Bloğu kaldır** yalnızca elle eklenen bloklarda; diğerlerinde menü nedenini gösterir.
- hexbus artık `ip/hexbus/` altında kendiliğinden export edilir.

## early-alpha 0.1.57 — IP paketleri
- **IP paketi**: AXIL Studio için yapılmış her IP tek klasörde, sabit düzende: `axil-ip.json` (manifest),
  `<id>.axlib.json` (kütüphane), `hdl/`, `generator/`, `interface/`, `docs/`, `examples/`, `tests/`.
  Kendi düzeni olan bir repo klasörlerini manifest'te adlandırır (ör. ARINC 429: `"hdl": "vhdl/rtl"`,
  `"interface": "."`). Ayrıntılar `ips/README.md`.
- **IP Library → IP paketi aç…**: paket klasörü tek seferde açılır; generator ve arayüz kendiliğinden bulunur.
  Paketin kütüphanesi seçilince klasörleri görünür, **Belgeler** paketin belgelerini açar.
- UART PHY ve GPIO paketlere taşındı: `ips/axiluart_phy/` (HDL, yamalar, generator, arayüz, testbench'ler, örnek
  proje, hat ön ayarları, belge) ve `ips/axilgpio/` (HDL, generator, belge). hexbus, crossbar, komut
  sıralayıcı, `skidbuffer` ve wbuart32 uygulamanın `hdl/` klasöründe kalır. Örnek projeler yeni yolları kullanır.
- Generator ve arayüz aramasında aynı klasör iki yoldan bulunursa bir kez sayılır.

## early-alpha 0.1.56 — Hazır HDL'li IP'lerde register kilidi; düz AXI wrapper
- **Register Map Editor**: HDL'i hazır olan bir IP (generator'ı ya da kendi kaynak dosyaları var, ör. GPIO,
  UART PHY) açıldığında register yapısı kilitlenir: register / bit alanı ekleme, silme, taşıma, ad, ofset,
  genişlik ve tip değiştirilemez. Açıklamalar, veri tipleri ve değer anlamları düzenlenebilir; üstte nedenini
  söyleyen bir bant çıkar.
- Düzeltme: böyle bir IP Register Map Editor'da kaydedilince generator ve kaynak dosya bilgisi siliniyor,
  export çakışan bir slave üretiyordu. Artık yalnızca belgeleme bilgisi güncellenir.
- **HDL export / HDL Generator**: generator bloklarında `<örnek>_pk.v` yanında `<örnek>_axi.v` de üretilir:
  ayrık AXI-Lite portlu, parametreleri içine gömülü düz wrapper (Libero, Vivado gibi araçlarda doğrudan
  kullanılabilir).

## early-alpha 0.1.55 — Üst bar; HDL Generator'da IP ayarları
- **Üst bar** her araçta aynı: araç adının altında üzerinde çalışılan proje, sabit yükseklik, sade (gri) komut
  ikonları; açılır kutularda ayrı ok kutusu yerine düz ok. Debug Bridge'in bağlantı kutusu bara oturur.
- **HDL Generator**: IP'nin başlık satırı (ya da dosyalarından biri) seçiliyken *Yapılandır…* o IP'nin
  bloklarını kendi üretici uygulamasında açar (birden çok örnekte hangisi olduğu sorulur); blok satırında
  örnek adı ve üretici görünür; sağ tık menüsü (yapılandır, bloğu kaldır, register haritasını düzenle,
  testbench, Interconnect ayarları, HDL spec kaydet). Wrapper'dan gelen iki özellik geri geldi:
  *HDL Designer için paketli AXI wrapper* seçeneği (register haritasından üretilen slave'ler için, IP ile
  saklanır) ve önizlemede **Spec** sekmesi (slave ya da crossbar'ın HDL spec'i, *.hdlspec.json* olarak kaydet).

## early-alpha 0.1.54 — Araçlar başlangıç sayfasının görünümünde
- Araç sayfaları başlangıç sayfasıyla aynı sade, düz görünümde: beyaz zemin, pencere genişliğinde araç çubuğu
  (altında ince çizgi, kutu yok), daha küçük köşe yuvarlaklıkları, beyaz liste satırları ve ince çerçeveler.
  Koyu temada sayfa zemini kartlarla aynı ton. Yalnızca görünüm değişti; hiçbir komut ya da özellik kalkmadı.

## early-alpha 0.1.53 — Tek export klasörü: HDL Generator
- **HDL Generator** projenin tüm HDL'ini tek export klasöründe toplar (`core/export.py`): `ip/<IP>/` (IP'nin
  kendi kaynakları, register haritasından slave, örneklerin üretici blokları), `ip/interconnect/`, `ip/cmd_seq/`,
  birden çok grubun kullandığı dosyalar için `ip/common/`; `files.f` (derleme sırası) ve `export.json`. Her dosya
  bir kez yazılır, aynı adlı farklı dosyalar export'u durdurur, değişmeyen dosya yeniden yazılmaz, artık üretilmeyen
  dosya yalnızca elle değiştirilmediyse silinir. Doküman, testbench ve şablonlar export'a girmez. Ekran: solda
  gruplu dosya listesi (tür, durum, ayar / kaynak), sağda önizleme; *Tümünü export et*, *Testbench çalıştır*,
  *Hazır modülü sar…*.
- **Slave Interface Wrapper kaldırıldı**: slave üretimi, testbench ve hazır modül sarma HDL Generator'da.
  Register Map Editor ve IP Library'de *Wrapper'da aç* yerine *HDL'i göster*.
- **Interconnect Configurator** yalnızca ayarlar ve blok diyagramı: Verilog önizleme, Spec sekmesi ve *Üret…*
  HDL Generator'a taşındı (*HDL'i göster*).
- **IP kaynak dosyaları**: `IPBlock.sources` (derleme sırasıyla; `@studio/...` ya da listeyi tutan dosyaya göre
  yol), kütüphaneden projeye alınca ve proje başka yere kaydedilince yollar taşınır (`core/sources.py`). IP Library
  → *Kaynak dosyalar…*. Üretici manifestlerinde `sources`. Yerleşik GPIO, UART PHY, hexbus, cmd_seq ve axilxbar
  listeleri ile örnek kütüphane / projeler güncellendi.
- Kayıtlı register spec'inin modül adı korunur (ör. ARINC429 IP'si → `arinc429_axil`).
- Araç sırası: Register Map Editor, Address Map Editor, Interconnect Configurator, HDL Generator, Debug Bridge,
  IP Library (Ctrl+1 … Ctrl+6).
- Testler: export planı (tek kopya, `ip/common/`, sıra), çakışma, eksik kaynak, güvenli temizlik, yol taşıma,
  export edilen tasarımın iverilog ile derlenmesi.

## early-alpha 0.1.46 — HDL Generator
- Yeni araç **HDL Generator** (Ctrl+7): üreticisi olan her IP örneği ve elle eklenen bloklar (ör.
  hexbus) tek listede. Her blok IP'nin kendi **üretici uygulamasında** anlamlı değerlerle ayarlanır
  (saat, baud, hat tipi, pinler …; hesaplanan değerler, hata ve uyarılar canlı); Studio örnek başına
  parametresiz `<örnek>_pk.v` yazar. Ayarlar projede (`hdl_gen`) saklanır; *Hepsini üret* penceresiz
  yeniden üretir. Address Map Editor sağ tık kısayolu.
- `axil_studio/core/generators.py`: manifest (`axil-generator.json`), bulma, protokol (`--in/--out/--batch`),
  blok yazma. `IPBlock.hdl_gen`, `Project.hdl_gen`.
- `generators/`: SDK (`sdk/axil_gen.py`: alan tanımlarından pencere, canlı hesap, batch) ve üreticiler
  `axiluart_phy` (INITIAL_SETUP, DEF_CTRL, DEF_TIMING, LGFLEN, HAS_*; gerçek baud ve hata), `hexbus_axil_top`
  (CLK_FREQ_HZ, BAUD_RATE), `axilgpio` (NOUT, NIN, DEFAULT_OUTPUT). UART ve GPIO kütüphaneleri ile örnek
  projeler üreticilerini belirtiyor.
- Testler: değerler, hatalı ayarların reddi, blokların Verilog-2005 derlenmesi, UART bloğunun hazır
  `axiluart_phy_pk` ile Yosys eşdeğerliği, araç sayfası ve SDK penceresi.

## early-alpha 0.1.44 — Çok PCS'li örnek, sıralayıcı başına HDL Designer bloğu
- Interconnect Configurator her komut sıralayıcı alt sistem için `<alt sistem>_cmd_seq_pk.v`
  üretiyor: parametresiz, SELF_ID ve ayarları içinde, sıralayıcı başına ayrı modül (tek
  `cmd_seq_pk` farklı SELF_ID'li birden fazla sıralayıcıya yetmiyordu). Önizleme listesinde de var;
  `_inst.v` şablonlarının derlenmeyeceği not edildi. `cmdseq.pk_name` / `pk_wrapper`.
- `examples/cmd_seq_rs485/`: SEQ_MAIN → SEQ_GPIO (GPIO) + SEQ_UART (iki UART PHY); RS-485'ten gelen
  bayta `OK: <bayt>` cevabı ve LED blink; alıcı / verici UART PC'den çalışırken seçiliyor. Proje,
  üç program, üretilmiş HDL, sistem simülasyonu (Studio'nun ürettiği paketli bloklarla; rol
  değiştirme dahil) ve testler.

## early-alpha 0.1.43 — Örnek: PCS ile 8 LED şovu
- `examples/cmd_seq_led_fade/led_show.s`: 8 LED'de 16 kademe parlaklık (bit-plane modülasyonu,
  `WAITT`), D-mem'de kare tamponu ve dalga tablosu (indeksli adresleme), alt program olarak dört
  efekt (kuyruklu yıldız, dalga, LFSR parıltı, nefes); PC'den çalışırken hız ve efekt seçimi (D[16],
  D[17]).
- `sim/run_show.py`: RTL'de her kare Python modeliyle karşılaştırılıyor (sırayla hepsi, MODE 2 ve 3).

## early-alpha 0.1.42 — HDL Designer `_pk` blokları parametresiz
- VHDL üst blok Verilog parametrelerini `integer` generic'e çeviriyor; interconnect `_pk`'sindeki
  32 bitlik adres / maskeler (ör. `32'hFFFF_F000`) taşıyordu. Artık hiçbir `_pk` bloğunda parametre
  yok; dosya ve modül adları aynı.
- Interconnect `_pk`: adres haritası ve OPT değerleri içerideki `<ad>` örneğine sayı olarak yazılır
  (`<ad>.v` Verilog kullanımı için generic'li kalır).
- IP `_pk` (Studio'nun ürettiği ve "Hazır IP için HDL Designer wrapper'ı"): parametre değerleri port
  genişliklerine (`[NOUT-1:0]` → `[29:0]`) ve çekirdeğin örneklenmesine sayı olarak yazılır; varsayılanlar
  ya da pencerede / `axilgen --pack ... --set AD=DEĞER` ile verilenler. `axilpack.evaluate`: Verilog
  sabit ifadeleri (`?:`, `$clog2`, boyutlu literaller).
- Hazır `_pk`'ler yeniden üretildi: `hdl/v2005/gpio/axilgpio_pk.v`, `uart_phy/axiluart_phy_pk.v`,
  `hexbus/hexbus_axil_top_pk.v`, `hdl/cmd_seq_pk.v`; eski hallerine (varsayılanlarla) Yosys
  eşdeğerlik kontrolüyle eşit. Golden dosyalar güncellendi, testler eklendi.

## early-alpha 0.1.41 — Interconnect localparam'sız, RTL tek yerde (hdl/v2005)
- Interconnect Configurator: üretilen sarmalayıcıda `localparam` yok (`AW`, `DW`, `SW` gövde
  parametresi; parametre listesi olan modülde yerel). Başlık ve "Generation complete" mesajı
  çekirdek dosyalar için `hdl/v2005/interconnect/` ve `hdl/v2005/common/` yollarını gösteriyor;
  önizlemedeki axilxbar.v oradan okunuyor. Golden dosyalar güncellendi.
- `hdl/v2005/` artık bu RTL'in tek kopyası. Kaldırılan eski kopyalar: `hdl/axilxbar.v`,
  `addrdecode.v`, `skidbuffer.v`, `axilgpio*.v` (4), `axiluart_phy_pk.v`, `hexbus_axil_top_pk.v`,
  `hdl/uart_phy/rtl/` (4), `hdl/hexbus/`. hexbus'ın ZipCPU üst modülleri (`hbaxil`, `hbbus`,
  `hbconsole`, `hbexec`, `console`) `hdl/v2005/hexbus/`'e taşındı. `hdl/uart_phy/` altında
  testbench'ler, yamalar (artık wbuart32'den `hdl/v2005` dosyalarını veriyor) ve belge kaldı.
- UART PHY'nin üç testbench'i (`tb_axiluart_phy`, `tb_formats_loopback`, `tb_tx_parity`) artık
  repodaki wbuart32 dosyalarıyla testlerde çalışıyor. Yeni test: üretilen interconnect'te
  `localparam` yok ve `-g2005` derleniyor.

## early-alpha 0.1.40 — hdl/v2005: localparam'sız dosya seti
- `hdl/v2005/`: UART'lı hexbus (`hexbus_axil_top`), wbuart32 (`rxuartlite`, `txuartlite`, `rxuart`,
  `ufifo`), UART PHY (güncel), axilxbar + addrdecode, axilgpio (+ a32 / axi4 / pk) ve skidbuffer;
  hiçbirinde `localparam` yok, hepsi Verilog-2001 / 2005. `rxuart.v`'de `reg` + `assign` olan
  `break_condition` `wire` yapıldı. Her modül orijinaliyle Yosys eşdeğerlik kontrolünden geçti.
- `example/`: hexbus → Studio'nun ürettiği 1×2 interconnect → GPIO + UART PHY örnek sistemi ve
  testbench'i; `no_localparam.py`: Studio çıktılarını ve başka dosyaları aynı şekilde çevirir.
- `tests/test_v2005.py`: localparam kalmadığı, düz Verilog derlemesi, sistem simülasyonu.
  Mevcut dosyalara dokunulmadı.

## early-alpha 0.1.39 — hexbus, Verilog-2001 / 2005
- `hdl/hexbus/`: ZipCPU dbgbus `hexbus/rtl` (commit a1043274, LGPL), tüm `localparam`'lar
  `parameter` yapılmış hâlde; HDL Designer'ın "syntax error near localparam" hatası için. Her üst
  modül (hbaxil, hbbus, hbconsole, console) Yosys eşdeğerlik kontrolüyle orijinaliyle aynı;
  Icarus `-g2001` / `-g2005` ile derleniyor. Mevcut dosyalara dokunulmadı.

## early-alpha 0.1.38 — Bus hatası mesajı adresi yazıyor
- Hexbus bağlantısında AXI bus hatası artık ham komut yerine erişimi ve adresi söylüyor:
  "AXI bus error (SLVERR / DECERR) on read of 0x00000040" (önceden "AXI bus error on 'A41R'";
  `A41` = 0x40 adresi, son bit "otomatik artırma yok" bayrağı). Test eklendi.

## early-alpha 0.1.37 — cmd_seq bellekleri LSRAM'e
- `cmd_seq.v`: I-mem ve D-mem'e `syn_ramstyle = "lsram"` (ve `ram_style = "block"`) eklendi;
  Libero / Synplify çok sayıda RAM64x12 (uSRAM) yerine RAM1K20 (LSRAM) kullanır. README'ye
  "Synthesis" bölümü.

## early-alpha 0.1.36 — cmd_seq D-mem blok RAM'e sığıyor
- `cmd_seq.v`: D-mem'in AXI tarafındaki portu yazmada ve okumada ayrı adres kullanıyordu; Libero /
  Synplify blok RAM çıkaramıyordu ("does not have addr shared with one of the write addresses").
  Port artık tek adresli (`b_addr = b_we ? b_waddr : b_raddr`); davranış aynı (port bir çevrimde
  ya yazar ya okur). Yönlendirilmiş, rastgele ve formal doğrulama geçiyor.

## early-alpha 0.1.35 — Tam AXI4 sarmalayıcılar (Libero)
- `hdl/cmd_seq/rtl/cmd_seq_axi4.v`: cmd_seq'in iki portu da tam AXI4 sinyal setiyle. Master tek
  beat gönderir (LEN = 0, SIZE = 4 bayt, INCR, WLAST = 1); slave isteğin ID'sini BID / RID ile geri
  verir, RLAST = 1. Libero'da AXI4-Lite tanımı olmadığı için master'ın hiçbir slave'e
  bağlanamaması sorununa çözüm.
- `hdl/axilgpio_axi4.v`: axilgpio için tam AXI4 slave, 32 bit adres; ID'ler için her yönde tek
  işlem.
- LED örneğinin simülasyonu `--axi4` ile bu sarmalayıcılarla da çalışıyor (tek beat ve ID
  kontrolleri dahil); test eklendi.

## early-alpha 0.1.34 — axilgpio.v Verilog-2001
- `hdl/axilgpio.v`: parametre listesindeki `localparam C_AXI_DATA_WIDTH` `parameter` yapıldı
  (SystemVerilog'a özgüydü); dosya artık Libero / Synplify'da Verilog-2001 modunda derlenir.
  Değişiklik dosyanın başında not edildi.

## early-alpha 0.1.33 — axilgpio 32 bit adresli sarmalayıcı
- `hdl/axilgpio_a32.v`: axilgpio'nun adres portları 32 bit (çekirdeğe `[4:0]` gider). Libero
  SmartDesign bus interface'i gibi eşit port genişliği isteyen araçlarda doğrudan bağlanır.
- LED örneğinin testbench'i artık bu sarmalayıcı üzerinden, tam 32 bit adresle çalışıyor.

## early-alpha 0.1.32 — Örnek: PCS ile iki LED'in yumuşak geçişi
- `examples/cmd_seq_led_fade/`: `led_fade.s`, cmd_seq'in axilgpio'daki iki LED'i yazılım PWM'i ile
  sürdüğü program (biri tam parlakken öteki kapalı, sonra yer değiştirerek yumuşak geçiş, döngü).
  Geçişler TOGGLE'a tek yazma, kenarlar `WAITT` ile; `axilgpio.axlib.json` (8 register),
  `led_fade.axproj.json` (SEQ0 + GPIO), `sim/run_sim.py` (gerçek RTL ile dalga şekli kontrolü).
- `hdl/axilgpio.v`: ZipCPU axilgpio çekirdeği (Apache-2.0); `axilgpio_pk.v` artık repo içinde derlenir.
- `tests/test_led_fade_example.py`: proje, kütüphane, Studio penceresiyle derleme, RTL simülasyonu.

## early-alpha 0.1.31 — Debug Bridge: komut sıralayıcı satırı
- Debug Bridge ağacında komut sıralayıcı subsystem'i tıklanamayan bir grup başlığı olarak
  çiziliyordu; kendi registerları ve arayüz düğmesi yoktu. Artık seçilebilir bir IP satırı:
  altında kendi registerları ve subsystem'in slave'leri var, çift tıklama ya da bir registerı
  seçince çıkan **Komut sıralayıcı** düğmesi arayüzü açar. Test eklendi.

## early-alpha 0.1.30 — cmd_seq: indeksli D-mem, DMEM_AW düzeltmesi

- **Indeksli D-mem:** `LDD Ra, D[n+Rb]`, `STD D[n+Rb], Ra`, `RD D[n+Rx], [Rb+imm]`. İndeks çalışma anında
  denetleniyor; D-mem dışına çıkarsa hata 7. Dizi doldurma ve kanal tarama artık döngüyle yazılabiliyor.
- **Düzeltme:** `DMEM_AW > 8` iken D indeksi 8 bitlik alanın dışındaki bitleri seçiyordu (simülasyonda X). Artık
  sıfırla genişletiliyor; 256'dan sonraki kelimelere indeksle ya da master'dan erişiliyor.
- `SEL_LSB` parametresi kaldırıldı: kendi pencere çözümü yalnızca 16 ile çalışıyordu. Kendi pencere 64 KB sabit.
- README notları:
  - SNAP_EN = 1 iken master'ın D-mem yazmaları yayın bankına gidiyor (parametreleri SNAP_EN = 0 iken yazın);
  - AW ve W kanalları birlikte kabul ediliyor;
  - yalnızca 32 bit yazma destekleniyor;
  - `CTRL = 0x51` açılımı.
- Testler: rastgele üreticide indeksli erişim, yönlendirilmiş testte `index.s`. Formal ispatlar yeniden geçti.

## early-alpha 0.1.28 — Komut sıralayıcı alt sistem türü

- **Alt sistem türü:** alt sistem eklerken / düzenlerken *Slave grubu* ya da *Komut sıralayıcı (cmd_seq)*
  seçilir; her alt sistem komut sıralayıcı değildir.
  - Komut sıralayıcıda pencerenin ilk 64 KB'ı cmd_seq registerlarıdır (kilitli kendi penceresi), geri kalanı
    içindekilere iletilir.
  - Ayarlar: I-mem / D-mem adres bitleri, zaman aşımları.
  - Kurallar: taban 64 KB hizalı, pencere ≤ 16 MB, `DMEM_AW` ≤ 13. cmd_seq slave olarak eklenirse hata verir.
- **Register haritası:** cmd_seq'in registerları alt sistemin adıyla Debug Bridge'de, C header'da ve servis
  isteklerinde görünür. Adres haritası ağacı, blok diyagramı ve şerit komut sıralayıcıyı ayrıca gösterir.
- **Interconnect Configurator:** her komut sıralayıcı için parametreleri doldurulmuş cmd_seq instance şablonu
  üretir (`<alt sistem>_cmd_seq_inst.v`). `hdl/cmd_seq_pk.v`: HDL Designer sarmalayıcısı.
- **Address Map Editor → Assembler include…:** adres haritasını assembler için `.equ` satırları olarak yazar.
  `seqasm.py` artık `.include` yönergesini destekliyor.
- **Servis:** yeni `address_map` isteği (SDK: `AxilClient.address_map()`) adres haritasının tüm girişlerini register
  haritalarıyla verir.
- **Komut sıralayıcı arayüzü** (`interfaces/cmd_seq/`):
  - program editörü ve derleme; projenin adresleri adıyla kullanılır, hatalı satır işaretlenir, listing gösterilir;
  - kilitli yükleme ve IMEM_CNT / IMEM_SUM doğrulaması;
  - çalıştır, durdur, adım, reset, satıra kadar çalıştır;
  - PC'nin kaynakta vurgulanması, bayraklar, hata açıklaması, R0–R15 ve D-mem.
- `examples/cmd_seq`: cmd_seq kütüphanesi ve örnek proje. Testler: `tests/test_cmd_seq_studio.py` (arayüz, cmd_seq
  davranışlı sahte kartla test ediliyor).
- Test paketi: oturum sonunda açık kalan Qt pencereleri QApplication kapanmadan siliniyor (`tests/conftest.py`).
  Önceden pytest testler geçse de çıkışta zaman zaman bellek hatasıyla kapanıyordu.

## early-alpha 0.1.27 — cmd_seq testleri

- `tests/test_cmd_seq.py` ve `run_formal.py` bitwuzla paketini test sürecine import etmiyor (yalnızca varlığına
  bakıyor; çözücü ayrı süreçte çalışıyor). Paket Qt ile aynı süreçte yüklenince çıkışta bellek hatası olabiliyordu.

## early-alpha 0.1.26 — cmd_seq: Verilog, düzeltmeler ve doğrulama ortamı

- Programlanabilir komut sıralayıcı `hdl/cmd_seq` olarak eklendi (ilk VHDL sürümünden Verilog'a çevrildi;
  `S_AXI_*` / `M_AXI_*` portları, PROT da aynen iletiliyor).
- Düzeltmeler:
  - LDD bir önceki D-mem erişiminin kelimesini okuyordu.
  - `BR LT` yalnızca N'ye bakıyordu; artık işaretli (N ≠ V). C / V bayrakları ve LO, HS, MI, PL koşulları
    eklendi; tanımsız koşul kodu geçersiz komut.
  - Terk edilen (RESET) transferin geç gelen cevabı sonraki isteğe gidebiliyordu.
  - Zaman aşımına uğrayan pass-through yazması sonradan gönderilebiliyordu; hiç cevap vermeyen alt slave üst
    yazma kanalını kilitliyordu.
  - Yığın taşması / boşalması ve PC'nin I-mem dışına çıkması algılanmıyordu (hata 4 ve 6).
  - KILL kodları 0x10'dan küçükse sistem hata kodlarıyla çakışıyordu.
  - IRQ_STAT'a aynı anda gelen W1C yeni olayı siliyordu.
  - Sıralayıcı transferinde zaman aşımı (hata 5). I-mem / D-mem yükleyicileri sonu geçen yazmayı ve
    duraklatılmış programa yüklemeyi reddediyor; kendi penceresine yazmada tam WSTRB isteniyor.
- `sw/seqasm.py`: yeni koşullar, KILL ve LOOP R0 denetimi, `.word64`; `sw/examples`: dört örnek program.
- Doğrulama:
  - Formal (Yosys + yosys-smtbmc; BMC, k-tümevarım ve cover): üst modül ve çekirdek ayrı ayrı ispatlanıyor.
  - Rastgele programlarla Python referans modeline karşı eş-simülasyon.
  - Yönlendirilmiş testbench (105 kontrol).
  - Hepsi `hdl/cmd_seq/verif/run.py` ile tek komutta çalışıyor; testler `tests/test_cmd_seq.py`'de.

## early-alpha 0.1.25 — axiluart_phy RTL düzeltmeleri

- `patches/axiluart_v2.patch` artık verici örneğini de değiştiriyor (`txuart` → `txuart_v2`); önceden bu satır
  bağlam olarak kaldığı için patch orijinal `axiluart.v`'ye uygulandığında parity düzeltmesi gelmiyordu. Patch,
  `axiluart_v2.v`'ye geri alınıp yeniden uygulanınca dosyanın aynısını veriyor (testli).
- `uart_phy_adapter.v`: PHY_CTRL'nin reset değeri donanıma göre sınırlanıyor (HAS_DE yoksa DE düşük, HAS_TX / HAS_RX
  yoksa TX_EN / RX_EN kapalı, ECHO yalnızca HALF ile, DE_MODE 3 hiç). Önceden HAS_DE=0 ve varsayılan DEF_CTRL=0xC2
  ile okunan değer DE_MODE=2 gösteriyor, geri yazılınca CFG_ERR kalkıyordu. Tam donanımlı varsayılan davranış aynı.
- Yeni testbench `tb/tb_adapter_defaults.v` (yalnızca adapter, ZipCPU dosyası gerekmez) ve test paketinde iki RTL testi.

## early-alpha 0.1.24 — C header adres haritasından, UART 4 telli çift

- **C header Address Map Editor'a taşındı.** Register haritasının adresi olmadığı için C header artık adres
  haritasından üretilir (*C header…*, `<proje>_map.h`): IP tanımı başına offset / shift / mask ve sürüm; örnek başına
  `_BASE`, `_SIZE` ve register adresleri; harici slave ve alt sistemler. Komut satırı:
  `python -m axil_studio.core.cheader`. Slave Interface Wrapper'dan C header önizlemesi ve `<ip>_regs.h` çıktısı
  kaldırıldı.
- **UART arayüzü: 4 telli çift.** Aynı projedeki iki axiluart_phy örneği eşleştirilir (çift iki IP'nin ayarlarına
  kaydedilir); biri TX, diğeri RX olur, TX'te DE sürekli açık ya da gönderirken açık seçilir. *Yönleri değiştir*
  rolleri güvenli sırayla takas eder. Format ve zamanlama iki IP'ye yazılır; durum ve terminal çifte göre çalışır.
- **Doğrulama çift modunda:** PC bağlantısı tek COM (4 telli adaptör), her bus'ta bir COM ya da PC'siz dış loopback;
  iki IP'nin register testleri, ardından hat testleri ve isteğe bağlı olarak ters yönde tekrar.
- Servis protokolüne `peers` isteği ve eş IP için `settings_get` / `settings_set` eklendi.
- Örnek proje `examples/uart_phy/uart_phy_demo.axproj.json` artık iki UART içerir (UART0, UART1).

## early-alpha 0.1.23 — IP arayüzleri ayrı uygulama

- **IP arayüzleri artık AXIL Studio'nun dışında çalışan ayrı uygulamalar.** Debug Bridge arayüzü bir süreç olarak
  başlatır; arayüz bilgisayar içindeki yerel bir servise (127.0.0.1, oturum anahtarlı, satır başına JSON) bağlanır ve
  Debug Bridge'in bağlantısını ve istek kuyruğunu kullanır: register okuma/yazma, toplu erişim, FIFO boşaltma,
  bağlantıyı tutma (kilit), Debug Bridge'de register gösterme, config listesine ekleme, projede ayar saklama; bağlantı,
  IP, tema ve kapanma olayları. Arayüz zaten açıksa penceresi öne gelir; Studio kapanınca arayüzler de kapanır.
- Arayüzler `axil-interface.json` tanıtım dosyalarıyla bulunur: önce *Debug → IP arayüzü klasörleri…* ayarındaki
  klasörler, sonra açık IP kütüphanelerinin klasörleri, en son `interfaces/`. Bulunamayan arayüz için Debug Bridge
  aranan kimliği yazar ve klasör ayarını açar. Register Map Editor'daki *IP arayüzü* alanı bulunan kimlikleri listeler,
  kurulu olmayan bir kimlik de yazılabilir.
- Python istemcisi `interfaces/sdk/axil_client.py` (tek dosya, standart kütüphane); Studio başlattığı Python
  arayüzlerinin yoluna ekler. Protokol: `interfaces/README.md`.
- **UART arayüzü** `interfaces/axiluart_phy/` altında ayrı bir uygulama oldu (kendi çevirileri ve AXIL Studio'dan
  aldığı temayla); yalnızca Debug Bridge üzerinden çalışır. `axil_studio/panels/` ve `axil_studio/core/uart_*.py`
  kaldırıldı; doğrulama testleri arayüzün klasörüne taşındı.
- Komut satırı doğrulama aracı (`scripts/uart_validate.py`) kaldırıldı: doğrulama UART arayüzünün Doğrulama
  sekmesinden çalışır.

## early-alpha 0.1.22 — IP arayüzleri, axiluart_phy ve UART arayüzü

- **IP arayüzü:** bir IP'nin register haritası artık kendi Python arayüzünü adlandırabilir (Register Map Editor → *IP
  arayüzü*; `IPBlock.panel` / regspec `"panel"`, projede ve IP kütüphanesinde IP ile birlikte saklanır). Debug Bridge'de
  böyle bir IP ağaçta simgeyle görünür; register panelindeki düğme, çift tık ya da sağ tık arayüzü açar. Arayüz Debug
  Bridge'in bağlantısını ve istek kuyruğunu paylaşır, okuduklarını Debug Bridge'in ekranlarına yazar ve *Debug Bridge'de
  göster* ile geri döner. IP Library ipuçları arayüzü olan IP'leri belirtir. Kayıt sistemi: `axil_studio/panels/`.
- **axiluart_phy (hdl/uart_phy):** RS-232 / RS-422 / RS-485 hat arayüzlü AXI4-Lite UART'ın RTL'i (`axiluart_phy.v`,
  `uart_phy_adapter.v`, ZipCPU tabanlı `axiluart_v2.v` ve `txuart_v2.v`), testbench'leri ve ZipCPU yamaları eklendi
  (ZipCPU dosyaları GPLv3). Register haritası alan türleri ve değer anlamlarıyla `examples/uart_phy/uart_phy.axlib.json`
  kütüphanesinde; örnek proje, hat ön ayarları ve doğrulama ayarları `examples/uart_phy/` altında.
- **UART arayüzü** (axiluart_phy için): *Hat ayarları* (baud / format → SETUP, hat tipi, DE modu, half duplex, echo,
  polarite, DE lead / tail → PHY_CTRL / PHY_TIMING, PHY_STATUS ve FIFO durumu, ön ayarlar), *Terminal* (eski UART
  konsolunun ASCII / HEX terminali) ve *Doğrulama* (eski `uart_validate` testlerinin grafik arayüzü: canlı sonuç tablosu,
  Durdur, JSON rapor; çalışırken Debug Bridge'in canlı izlemesi durur, sonunda register'lar geri yüklenir).
- Doğrulama testleri `axil_studio/core/uart_validate.py`'ye taşındı (iptal edilebilir, sonuçları geri çağırmayla
  bildirir); `scripts/uart_validate.py` artık onu çalıştıran ince bir başlatıcı. Simülasyon modu (`--simulate`,
  `uart_validate_sim.py`) kaldırıldı. Yeni hat tipi `rs485-2w-echo`.
- `examples/bench_rs485_4w.json` → `examples/uart_phy/bench_rs485_4w.json`.

## early-alpha 0.1.20 — Alt sistem (Subsystem), sadeleşen komutlar, yeni araç açıklamaları

- **Sub-bus Bridge → Alt sistem (Subsystem):** adres haritasında slave'leri tek bir pencerede toplayan kayıt artık
  *alt sistem* adını taşıyor (yeni adlar `SUB_0`, `SUB_1` …; proje dosyası biçimi değişmedi). **Crossbar yalnızca
  gerektiğinde üretilir:** birden fazla slave'i ya da ek master'ı olan alt sistemin kendi axilxbar'ı olur; tek
  slave'li alt sistemde crossbar üretilmez, üst bus'taki SLAVE portu doğrudan o slave'e bağlanır. Address Map Editor'da
  tür sütunu *Alt sistem · crossbar* / *Alt sistem · doğrudan* yazar; Interconnect Configurator'da tek slave'li alt
  sistemler listede *(doğrudan)* görünür, seçilince nedenini açıklar ve tüm sistem diyagramını gösterir; sistem
  diyagramı doğrudan bağlantıyı crossbar'sız çizer. Üretim, HDL spec'ler, `axilgen --xbar` ve modül adı
  çakışma denetimi yalnızca crossbar'ları kapsar.
- **Excel'e aktar** yalnızca Register Map Editor (tek IP) ve Address Map Editor'da (tüm harita). Slave Interface
  Wrapper'dan Excel düğmesi ve menüsü kaldırıldı, **Üret…** artık Excel yazmaz (komut satırı `axilgen` yazmaya devam
  eder).
- Register Map Editor'dan **Adres haritasına ekle** kaldırıldı; IP adres haritasına Address Map Editor'da yerleştirilir.
- Hub'dan **Örnek proje** düğmesi kaldırıldı.
- Sekme köşesindeki **Ayrı pencere** düğmesinin çerçevesi kaldırıldı.
- Hub kartlarındaki ve araç başlıklarındaki açıklamalar ile **İş akışı** adımları yeniden yazıldı: aracın ne
  sunduğunu anlatan kısa, ürün dili ("adres içermez" gibi olumsuz notlar yok).
- Testler: tek slave'li alt sistemin crossbar'sız kalması ve slave ya da master eklenince crossbar'a dönüşmesi;
  kademeli simülasyonda crossbar'sız alt sistemden geçen yazma/okumalar; Excel komutlarının yalnızca iki editörde
  olması.

## early-alpha 0.1.19 — İngilizce arayüz, çeviri altyapısı, geri al / yinele, simge

- **Tek sürüm:** araçların ayrı sürümleri kaldırıldı (hub kartları, araç başlıkları, Hakkında); yalnızca uygulama
  sürümü gösterilir.
- **Arayüz dili:** varsayılan İngilizce. Çeviri altyapısı (`axil_studio/i18n/`): koddaki metinler `tr()` ile çevrilir,
  diller JSON kataloglarıdır; Türkçe katalog (`tr.json`) mevcut Türkçe metinlerle eklendi. **View → Language** dili
  seçer (yeniden başlatmayı önerir); Qt'nin kendi pencereleri de dile uyar. `AXIL_STUDIO_LANG` ortam değişkeni
  seçimi geçersiz kılar. `scripts/i18n_check.py` eksik / kullanılmayan çevirileri ve yer tutucu uyuşmazlıklarını bulur.
  Üretilen Excel, C header ve doküman da arayüz dilini izler; Verilog'un içeriği dilden bağımsızdır.
- **Uygulama simgesi:** bir crossbar (master'lardan slave'lere) çizen yeni simge; pencere başlıklarında, görev
  çubuğunda ve hub'da. `assets/` altında SVG, PNG ve Windows için ICO.
- **Yardım metinleri:** panellerdeki uzun paragraflar kaldırıldı; başlıkların yanında **?** düğmesi açıklamayı
  gösterir. Notlar tek satıra indi (Address Map Editor, Interconnect Configurator, port içe aktarma, Sub-bus Bridge
  penceresi).
- **Düğmeler:** ikincil (yalnızca metinli) düğmelerin ince bir çerçevesi var, düz metinden ayırt ediliyor; devre dışı
  düğmeler kesikli çerçeveyle soluk. Debug Bridge'deki bağlantı durumu düğmeye benzemeyen bir durum etiketi oldu.
- **Geri al / yinele:** Düzen menüsü (Ctrl+Z, Ctrl+Y / Ctrl+Shift+Z). Projede her değişiklik geri alınır; Register
  Map Editor'da kaydedilmemiş register haritasının kendi geçmişi vardır. Kaydedilen noktaya dönülünce "kaydedilmemiş"
  işareti kalkar.
- **Hata yakalayıcı:** beklenmeyen hatalar (arayüz olayları ve arka plan işleri) pencerede gösterilir ve
  `logs/axil_studio.log`'a yazılır; **Yardım → Log klasörünü aç**.
- Testler: çeviri denetimi, iki dilde tüm pencerelerin açılması, geri al / yinele, hata yakalayıcı, simge.

## early-alpha 0.1.18 — HDL spec: Verilog'un tek girdisi

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.18 |
| Register Map Editor | early-alpha 0.5.5 |
| Slave Interface Wrapper | early-alpha 0.2.7 |
| Address Map Editor | early-alpha 0.3.5 |
| Interconnect Configurator | early-alpha 0.3.6 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.5 |
| IP Library | early-alpha 0.2.1 |

- **HDL spec** (`<modül>.hdlspec.json`, `core/hdlspec.py`): Verilog'u üreten koda giden verinin tamamı ve yalnızca koda
  etki eden kısmı. IP için modül adı, HDL Designer wrapper'ı, registerlar ve bit alanları (ad, offset, konum, genişlik,
  tür, reset, irq, sync, strobe'lar); interconnect için modül adı, master sayısı, slave adres ve maskeleri, HDL
  Designer wrapper'ı, axilxbar parametreleri. Açıklamalar, değer anlamları, sürüm, port adları ve adres içinde yok.
- Verilog dosyaları yalnızca HDL spec'ten üretilir (araçlarda, `axilgen`'de ve yeni `python -m axil_studio.core.hdlspec
  <dosya> -o out` komutunda aynı yol). Her üretim HDL spec'i de çıktı klasörüne yazar; interconnect çıktısındaki
  `.xbar.json` yerine `.hdlspec.json` gelir (ayarlar için Dışa aktar `.xbar.json` yazmaya devam eder).
- Spec sekmeleri / penceresi ve `--dump-spec` artık HDL spec'i gösterir (önceki sürümdeki "regspec + base" görünümünün
  yerine).
- Üretilen Verilog'un mantığı değişmedi. Yorum satırlarından HDL spec dışındaki bilgiler çıktı (IP sürümü ve açıklaması,
  alan açıklamaları, master / slave adları); IP testbench'i IP'nin adresine bağlı değil, sabit bir bus adresi
  (`0xA5A5A000`) kullanır. IP sürümü ve açıklamalar C header, doküman ve Excel'de kalır.
- Testler: Parça 1'in beklenen çıktısı `tests/data/hdl` altındaki HDL spec dosyaları; Parça 2 yalnızca bu dosyalardan
  başlar.

## early-alpha 0.1.17 — iki parçalı yapı: Spec görünümleri, testler

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.17 |
| Register Map Editor | early-alpha 0.5.4 |
| Slave Interface Wrapper | early-alpha 0.2.6 |
| Address Map Editor | early-alpha 0.3.5 |
| Interconnect Configurator | early-alpha 0.3.5 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.5 |
| IP Library | early-alpha 0.2.1 |

- Üretim iki ayrı parça: **girdi → spec** (araçlar, komut satırı) ve **spec → HDL** (üreticiler). Sınır
  `core/specs.py`'de: üretimin tam girdisi.
- **Spec** görünümleri (salt okunur): Slave Interface Wrapper'da ve Interconnect Configurator'da *Spec* sekmesi
  (seçili interconnect ya da hepsi), Register Map Editor'da üst bardaki *Spec* (ayrı pencere, düzenledikçe
  güncellenir). Kopyala ve Kaydet. Register spesifikasyonu adres içermez; IP'nin adresi ayrı bir üretim girdisi
  (`base`) olarak yanında gösterilir.
- Komut satırı: `axilgen --dump-spec <proje | .regspec.json | .xbar.json>` aynı girdiyi JSON olarak yazar, dosya
  üretmez.
- Üretici yalnızca spec'i görür: `generate_all()` artık adres haritası hesaplamaz ve çıktı klasörüne `.axproj.json`
  yazmaz; `base` verilmezse 0'dır (komut satırında `--base`, varsayılan 0). Üretilen HDL değişmedi.
- Testler (`tests/`, pytest): Parça 1 için adres haritası kuralları, projeden spec'lere, araç işlemlerinden spec'lere,
  araç ile komut satırının aynı spec'i ve aynı dosyaları vermesi; Parça 2 için altın dosyalar (`tests/golden`),
  üretilen testbench'lerin iverilog'da geçmesi, wrapper derlemesi ve üç seviyeli Sub-bus Bridge zincirinde adres
  yönlendirme simülasyonu.
- GitHub Actions: testler her push ve pull request'te çalışır (`.github/workflows/tests.yml`).

## early-alpha 0.1.16 — hata düzeltmeleri (kod incelemesi)

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.16 |
| Register Map Editor | early-alpha 0.5.3 |
| Slave Interface Wrapper | early-alpha 0.2.5 |
| Address Map Editor | early-alpha 0.3.5 |
| Interconnect Configurator | early-alpha 0.3.4 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.5 |
| IP Library | early-alpha 0.2.1 |

- Address Map Editor: sığmadığı için reddedilen bir taşıma artık her adresi ve kilidi olduğu gibi bırakır (önceden
  kilitli bir slave yeni, yanlış bir adreste kilitli kalabiliyordu).
- Address Map Editor: bir Sub-bus Bridge'e elle adres yazınca (tabloda ya da düzenleme penceresinde) ve boyutu
  değişip adresi hizalanınca içindekiler de onunla taşınır; kilitli çocuklar köprü penceresinin dışında kalmaz.
- Address Map Editor: düzenleme penceresinde ad ve boyut birlikte değişip sığmazsa ad değişikliği de geri alınır.
- Address Map Editor: adres/boyut kilidini açma, tüm kilitleri aç/kapat, yukarı/aşağı taşıma ve adrese göre
  sıralama da elle boyutlanmış bir Sub-bus Bridge'i taşıracaksa reddedilir (diğer düzenlemeler gibi).
- Address Map Editor: bir bridge'in son öğesi silinince seçim bridge'e geçer.
- Adres haritası: 32 bite sığmayan bir yeniden adresleme haritayı yarım güncellenmiş bırakmaz; boş bir Sub-bus
  Bridge ve boş adres haritası Address Map Editor'da da hata olarak gösterilir.
- Modül adı çakışmaları hata olarak gösterilir: aynı adı alan interconnect'ler, IP'ler ve `_pk` wrapper'ları;
  ZipCPU modül adları (`axilxbar`, `addrdecode`, `skidbuffer`, `easyaxil`) IP ya da interconnect adı olamaz.
- Komut satırı `axilgen --xbar <proje>` artık arayüzle aynı dosyaları üretir: her interconnect (Sub-bus Bridge'lerin
  arkasındakiler dahil), projedeki modül adları, master'lar ve port stiliyle; önce adres haritasını denetler.
- Proje, IP kütüphanesi, register spesifikasyonu ve .xbar.json dosyaları tek adımda yazılır (yarıda kalan bir yazma
  dosyayı bozmaz). Farklı kaydet başarısız olursa proje eski dosyasında kalır; kütüphaneye yazılamazsa kütüphane
  değişmez ve hata gösterilir (Register Map Editor).
- Slave Interface Wrapper: hazır IP için HDL Designer wrapper'ı yazılamazsa hata gösterilir.
- UART-to-AXI Debug Bridge: seri port koparsa (ör. USB çıkarıldı) bağlantı kapalı görünür ve canlı izleme durur;
  sonraki erişimler zaman aşımı yerine "bağlantı koptu" der.
- Port içe aktarma: genişlik ifadeleri `eval` olmadan hesaplanır; `2**64**64` gibi aşırı büyük ifadeler uygulamayı
  dondurmaz, çözülemedi olarak işaretlenir.

## early-alpha 0.1.15 — diyagram gösterim seviyeleri, kilit hizası

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.15 |
| Register Map Editor | early-alpha 0.5.2 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.3.4 |
| Interconnect Configurator | early-alpha 0.3.3 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.4 |
| IP Library | early-alpha 0.2.1 |

- Interconnect Configurator: *Tüm sinyalleri göster* kalktı; **Gösterim** seçimi dört seviyeli: *Master / slave*
  (tek ok, varsayılan; görünüm varsayılan olarak hiyerarşik *Tüm sistem*), *AXI Lite (Basitleştirilmiş Görünüm)*,
  *AXI Lite (Detaylı Görünüm)* (tüm pinler; tüm sistem görünümünde de) ve *HDL Designer (REQ / RSP)*. Her iki
  görünümde ve PDF / draw.io çıktısında geçerli.
- Address Map Editor: satırlardaki adres ve boyut kilitleri sağa, değerin hemen yanına yaslı, solda boşlukla;
  başlıktaki kilit ikonları onlarla aynı hizada.

## early-alpha 0.1.14 — kilitler başlıkta, başlangıç adresi 0

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.14 |
| Register Map Editor | early-alpha 0.5.2 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.3.3 |
| Interconnect Configurator | early-alpha 0.3.2 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.4 |
| IP Library | early-alpha 0.2.1 |

- Address Map Editor: alttaki *Tüm adresleri kilitle* / *Tüm boyutları kilitle* düğmeleri kalktı; yerlerine tablo
  başlığında *Adres* ve *Boyut* yazılarının önünde yalnızca ikon (üzerine gelince açıklama, tıklayınca hepsi).
  Boyut kilidi de boyutun önünde; kilitler dar sütunda, değerlerinin hemen yanında.
- Varsayılan başlangıç adresi `0x00000000` (adres haritasında başlangıç adresi kaydedilmiş projeler kendi
  değerini korur). Debug Bridge'de ham adres erişimi ve ek IP adresi de 0'dan başlar.

## early-alpha 0.1.13 — kilit düğmesi düzeltmesi

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.13 |
| Register Map Editor | early-alpha 0.5.2 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.3.2 |
| Interconnect Configurator | early-alpha 0.3.2 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.4 |
| IP Library | early-alpha 0.2.1 |

- Düzeltme: Address Map Editor'da kilit düğmeleri `'bool' object has no attribute 'window'` hatası veriyordu (Qt'nin
  `clicked(bool)` değeri örnek parametresine gidiyordu). Aynı hata sağ tık → Taşı menüsünde, son açılan projeler
  menüsünde, Araçlar menüsünde ve satır ikonlarında da önlendi.
- Address Map Editor: adres kilidi adresin önünde.

## early-alpha 0.1.12 — kilitler, pastel blok renkleri, diyagram dışa aktarma

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.12 |
| Register Map Editor | early-alpha 0.5.1 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.3.1 |
| Interconnect Configurator | early-alpha 0.3.1 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.4 |
| IP Library | early-alpha 0.2.1 |

- Pencere başlıkları *AXIL Studio <araç> <sürüm> | <proje>* biçiminde; araçların üst barındaki sürüm yazısı kalktı
  (sürüm başlıkta ve adın ipucunda).
- Listelerin zemini satırların açık tonuyla aynı.
- Address Map Editor: *Adresleme* sütunu yerine adresin ve boyutun yanında çalışan kilit düğmeleri; altta *Tüm
  adresleri kilitle / kilitlerini aç* ve *Tüm boyutları kilitle / kilitlerini aç*. Bellek şeridi blok diyagramının
  pastel renklerini kullanır.
- Interconnect Configurator: blok diyagramının zemini beyaz, bloklar türüne göre pastel renkli (master, interconnect,
  IP, harici slave, Sub-bus Bridge) ve renk açıklamalı. Bağlantılar *AXI4-Lite* (tüm sistemde AW / W / B / AR / R
  kanalları) ya da *HDL Designer* (REQ / RSP) olarak gösterilir. **PDF…** ve **draw.io…** gösterilen diyagramı o anki
  gösterimle kaydeder (açık renkler, seçim vurgusu olmadan).

## early-alpha 0.1.11 — Sub-bus Bridge: hiyerarşik adres haritası ve interconnect'ler

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.11 |
| Register Map Editor | early-alpha 0.5.1 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.3.0 |
| Interconnect Configurator | early-alpha 0.3.0 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.4 |
| IP Library | early-alpha 0.2.1 |

- **Sub-bus Bridge**: adres haritasında bir pencere kaplayan, isteğe bağlı kendi penceresi olan ve kalan adresleri
  değiştirmeden arkasındaki interconnect'e ileten blok (yer tutucu; HDL'i üretilmez). Altına IP, harici slave ve
  başka Sub-bus Bridge eklenir, derinlik sınırsız. Adresler globaldir; bridge'in içindekiler otomatik olarak onun
  penceresine yerleşir. Pencere otomatikse içerikle büyür ve sonraki adresler yeniden dizilir; elle seçilmişse
  sığmayan ekleme / taşıma / boyut değişikliği yapılmaz.
- Address Map Editor: tablo yerine ağaç; **+ Sub-bus Bridge ekle…**; satırlar sürükle-bırak ya da sağ tık → Taşı ile
  bus'lar arasında taşınır (başka bus'a taşınan sabit adres otomatiğe döner); bellek şeridi iç içe çizilir.
- Interconnect Configurator: interconnect hiyerarşisi listesi; her interconnect'in kendi modül adı ve master'ları
  (bridge arkasında MASTER0 bridge'in kendisi, ek master eklenebilir); **Tüm sistem** blok diyagramı; **Üret…** her
  interconnect için ayrı wrapper yazar. Kademeli iki axilxbar ile global adreslemenin çalıştığı iverilog
  simülasyonuyla doğrulandı (boş adresler DECERR döner).
- Debug Bridge: adres ağacında IP'ler Sub-bus Bridge'lerinin altında gösterilir.
- Proje dosyası: Sub-bus Bridge kaydı `"kind": "bridge"`, `self_window`, `xbar`, `children` alanlarıyla; eski projeler
  değişmeden açılır.

## early-alpha 0.1.10 — satır ikonları, beyaz paneller, başlık düzeltmeleri

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.10 |
| Register Map Editor | early-alpha 0.5.1 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.2.3 |
| Interconnect Configurator | early-alpha 0.2.5 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.3 |
| IP Library | early-alpha 0.2.1 |

- Düzeltme: Register Map Editor'da **Farklı kaydet…** (düğme ve menü) `x not in tuple` hatasıyla çöküyordu (Qt'nin
  `clicked(bool)` değeri seçim parametresine gidiyordu).
- Üst bar: sürüm düz, ince yazı (kalın etiket değil); **Kaydet** ve **Farklı kaydet…** ikonlu; bardaki ana düğme yine
  mavi. » menüsü yeniden yazıldı: pencere daraldıkça sığmayan komutlar sondan başlayarak menüye geçer, genişleyince
  geri gelir; menüdeki komutlar düğmenin kendisini çalıştırır.
- Kartlar, sekmeli panellerin sayfaları ve yerleştirilmemiş bit alanları kartı yeniden beyaz (turuncu kesik çerçeve
  kalktı). Tüm listeler (ağaçlar, tablolar, dosya listeleri) aynı iki satır rengini kullanır; listenin boş kısmı beyaz.
- Listelerde alttaki tek *Düzenle* / *Sil* düğmeleri yerine her satırın sonunda silik kalem ve çöp kutusu ikonu
  (üzerine gelince belirginleşir): Register Map Editor'da registerlar, bit alanları, değer açıklamaları,
  yerleştirilmemiş alanlar (artık düzenlenebilir); Address Map Editor'da slave'ler; Interconnect Configurator'da
  master'lar; değer açıklaması penceresi.
- Register Map Editor: açılmış değer açıklaması tablosunun altındaki boşluk kaldırıldı.

## early-alpha 0.1.9 — tek üst bar, evrensel kayıt, bit alanı panelleri

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.9 |
| Register Map Editor | early-alpha 0.5.0 |
| Slave Interface Wrapper | early-alpha 0.2.4 |
| Address Map Editor | early-alpha 0.2.2 |
| Interconnect Configurator | early-alpha 0.2.4 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.3 |
| IP Library | early-alpha 0.2.1 |

- Tüm araçlar: başlık + açıklama satırı yerine tek üst bar (ikon, ad, sürüm, komutlar; sığmayanlar » menüsünde; sağda
  durum ve ana düğme). Alt çubuktaki doğrulamanın beyaz zemini kaldırıldı. Listelerde iki satır rengi de beyaz değil;
  listenin sonundaki boşluk satırı ayrı bir gri satır gibi görünmez.
- Register Map Editor: **Kaydet** / **Farklı kaydet…** (proje / kütüphane / `.regspec.json`); yer hatırlanır, kütüphaneden
  açılan IP kütüphaneye kaydedilir. *Projeye / Kütüphaneye / Dosyaya kaydet* düğmeleri kalktı, dosya açma *İçe aktar…*.
- Register Map Editor: yerleştirilmemiş bit alanları ayrı, kesik çizgili kartta; bit alanı listesinden sürükle-bırak
  (bit haritası, başka register, yerleştirilmemişler); düğmeler sayıyı ve hedefi yazar; toplu yeni registera
  yerleştirmede taşanlar için yeni registerlar, tek alanlı register alan adını alır; Düzenle solda, Sil sağda.
- Interconnect: *İçe aktar / Dışa aktar (.xbar.json)*; Wrapper: *İçe aktar…*; Debug Bridge config: *Kaydet* (son
  dosyaya) ve *Farklı kaydet…*.

## early-alpha 0.1.8 — yerleşik örnek kaldırıldı

- `axilgen.example_spec()` ve komut satırındaki `--example` seçeneği kaldırıldı; komut satırı bir `.regspec.json`
  dosyası ister. (Hub'daki *Örnek proje* `examples/` altındaki hazır dosyayı açar, örnek oluşturmaz.)

## early-alpha 0.1.7 — doğrulama alt çubukta, kaydetme pencereleri, arama

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.7 |
| Register Map Editor | early-alpha 0.4.0 |
| Slave Interface Wrapper | early-alpha 0.2.3 |
| Address Map Editor | early-alpha 0.2.1 |
| Interconnect Configurator | early-alpha 0.2.3 |
| IP Library | early-alpha 0.2.0 |

- Tüm araçlarda doğrulama ayrı panel yerine pencerenin alt çubuğunda (üzerine gelince tüm hatalar, tıklayınca liste).
- Register Map Editor: *Örnek* düğmesi ve örnek yükleme kaldırıldı. Ayrı **IP** paneli (ad, sürüm, açıklama; açıklama
  ayrı pencerede düzenlenir; *IP açıklaması* sekmesi kalktı). Register arama kutusu (bit alanlarında da arar). Register,
  bit alanı ve yerleştirilmemiş listelerinin sonunda bırakma boşluğu; bit alanı listesine de bırakılabilir. Değer
  açıklamaları yalnızca kendi sütunundan açılır.
- **Kütüphaneye kaydet** her zaman kütüphane seçme penceresini açar (kütüphaneler, IP'ler, sürümler; sürüm düzenleme,
  yeni kütüphane). **Projeye kaydet** projedeki tüm IP'leri gösteren pencereyle. IP Library'nin kütüphaneye kaydetmesi
  de aynı pencereyi kullanır.
- Address Map Editor: slave ekleme düğmeleri tablonun altındaki Düzenle / Sil / sıralama satırında.
- Hub: IP Library araç kartı yerine Proje kartında **IP'leri yönet** düğmesi (Araçlar menüsünde de, Ctrl+6).

## early-alpha 0.1.6 — adres haritası ve register haritası düzenlemeleri

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.6 |
| Register Map Editor | early-alpha 0.3.0 |
| Address Map Editor | early-alpha 0.2.0 |

- Address Map Editor: **Varsayılan pencere** ayarı (başlangıç adresi gibi); elle seçilen boyut o slave'de kilitli
  kalır, *varsayılan* ile açılır. "Bir kez daha ekle" kaldırıldı. *+ IP Kütüphanesinden slave ekle* ve *+ Harici slave
  ekle* yan yana. Örnek adları `<IP>_0`, `<IP>_1` … (harici: `EXT_0` …); IP yeniden adlandırılınca izlerler.
- Register Map Editor: sol panelde yalnızca registerlar; yerleştirilmemiş bit alanları ve *Port içe aktar* Bit
  alanları sekmesinin altında (üst çubuktan kaldırıldı). Yerleşmiş alanlar bit haritasında sürüklenerek taşınır,
  yerleştirilmemiş listesine sürüklenince geri alınır.
- Hata: bir araç penceresi kapandıktan sonra tema değiştirince `hub.py` 122. satırda "already deleted" hatası.
- Koyu tema lacivert yerine siyah / grafit.
- Örnek proje: IP `GPIO`, adres haritasında `GPIO_0` (config örnekleri de).

## early-alpha 0.1.5 — hata düzeltmeleri ve temizlik

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.5 |
| Register Map Editor | early-alpha 0.2.1 |
| Slave Interface Wrapper | early-alpha 0.2.2 |
| Address Map Editor | early-alpha 0.1.1 |
| Interconnect Configurator | early-alpha 0.2.2 |
| IP Library | early-alpha 0.1.1 |

- Komut satırı `--xbar`: `--ns` kaldırıldı (slave'ler adres haritasından gelir); `--nm` artık gerçek master portları
  ekler. Önceden yedek portlar `0x0` adresinde çakışan ve yanıt vermeyen slave'ler üretiyordu.
- Proje başka klasöre kaydedilince kütüphane yolları yeni konuma göre yeniden hesaplanır (önceden kütüphane
  bulunamıyordu).
- `i_reset` / `o_irq` port adını üretecek register / alan adları doğrulamada reddedilir (HDL derlenmiyordu).
- Register Map Editor: başka araçtan gelen haritanın kaynağı yanlış yazılıyordu ("Slave", "Yeni"); kaynak artık
  kütüphane adı olarak ayrı taşınır.
- Port içe aktar: Verilog `function` / `task` bildirimlerinin girişleri port sayılmaz.
- `hdl/addrdecode.v`: tek satırlık, belgelenmiş uyumluluk yaması; tek slave'li interconnect iverilog'da derlenir.
- Register spesifikasyonundan `base` kaldırıldı; adres gerektiren çıktılar adresi parametre olarak alır, komut
  satırına `--base` eklendi. Eski dosyalardaki `base` yok sayılır.
- Temizlik: xbar modelinden EN (kapalı/yedek port) kalıntıları, blok diyagramındaki "kapalı port (EN=0)"
  açıklaması, kullanılmayan fonksiyonlar (`show_tool`, `remove_instance`, `library_of`, `get_address_ip`,
  `gpio_example_ip`, `uart_phy_example_ip`, `_sig`, `core_spec`, `_fhex`, `resize`, `sort_by_address`,
  `window_mask`).

## early-alpha 0.1.4 — port listesinden bit alanları

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.4 |
| Register Map Editor | early-alpha 0.2.0 |

- Register Map Editor: **Port içe aktar** — IP çekirdeğinin Verilog / SystemVerilog ya da VHDL port listesi
  yapıştırılır, seçilen portlar yerleştirilmemiş bit alanı olur (girişler RW, çıkışlar RO; 32 bitten geniş sinyaller
  32 bitlik parçalara bölünür). Parça parça, birden çok blok için tekrarlanabilir.
- Yerleştirilmemiş bit alanları paneli: bit haritasına (önizlemeli) ya da registerlara sürükle-bırak, yeni registera
  koyma, silme, yerleşmiş alanı geri alma. Register spesifikasyonunda `unplaced` olarak saklanır, HDL'e girmez.
- Yeni çekirdek modül `axil_studio/core/portparse.py`.

## early-alpha 0.1.3 — VHDL yok, önizlemede dosya seçimi

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.3 |
| Slave Interface Wrapper | early-alpha 0.2.1 |
| Interconnect Configurator | early-alpha 0.2.1 |

- VHDL component dosyaları (`<ip>_comp.vhd`, `<ip>_pk_comp.vhd`, hazır IP wrapper'ının `_comp.vhd`'si) artık üretilmiyor.
- Verilog önizlemede dosya seçilir. Slave: IP, HDL Designer wrapper'ı (`_pk.v`), örnekleme şablonları, testbench.
  Interconnect: `<ad>.v`, `<ad>_pk.v`, ZipCPU `axilxbar.v` (salt okunur).

## early-alpha 0.1.2 — ZipCPU yapısına sadık HDL

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.2 |
| Slave Interface Wrapper | early-alpha 0.2.0 |
| Interconnect Configurator | early-alpha 0.2.0 |

- Slave: üretilen IP artık ZipCPU wb2axip `easyaxil.v`'nin kendisi (`hdl/easyaxil.v` şablonundan); yalnızca modül
  adı, adres genişliği, IP portları ve *AXI-lite register logic* bölümü değişir. `OPT_SKIDBUFFER` / `OPT_LOWPOWER`
  geri geldi. PULSE, W1C, irq, sync ve strobe'lar register logic bölümünde easyaxil üslubuyla. `localparam
  C_AXI_DATA_WIDTH` → `parameter` (Verilog-2005), okuma `case`'ine `default`, formal r0..r3 kontrolleri çıkarıldı.
- Interconnect: `axilxbar.v` yalnızca parametrelerle yapılandırılır. `<ad>.v` her portu ayrı AXI sinyalleriyle
  verir; `<ad>_pk.v` onu saran HDL Designer (REQ/RSP) wrapper'ı. `MASTER/SLAVE<j>_EN` generic'leri, kendi DECERR
  modülü ve düz vektör (`flat`) stili kaldırıldı.
- `hdl/` altına wb2axip'in `easyaxil.v`, `addrdecode.v`, `skidbuffer.v` dosyaları eklendi (değiştirilmeden).

## early-alpha 0.1.1 — tek paket

- Çekirdek modüller (model, addrmap, library, axilgen, xbargen, axilpack, hexbus, numfmt, regmap_xlsx) depo kökünden
  `axil_studio/core/` paketine taşındı; `sys.path` eklemesi kalktı. Komut satırı: `python -m axil_studio.core.axilgen`.
- `uart_validate.py` / `uart_validate_sim.py` → `scripts/`.
- Her commit hub sürümünü 0.0.1 artırır (`.githooks/pre-commit`, `scripts/bump_version.py`).

## early-alpha 0.1.0 — araçlar ayrıldı, adres haritası örnekleri

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.1.0 |
| Register Map Editor (yeni) | early-alpha 0.1.0 |
| Slave Interface Wrapper | early-alpha 0.1.0 |
| Address Map Editor (yeni) | early-alpha 0.1.0 |
| Interconnect Configurator | early-alpha 0.1.0 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.2 |
| IP Library | early-alpha 0.1.0 |

- Eski Tkinter arayüzleri (`app.py`, `wrapgen_gui.py`, `terminal.py`, `widgets.py`) ve "Klasik arayüz" düğmeleri kaldırıldı.
- Slave Interface Wrapper ikiye ayrıldı: **Register Map Editor** register haritasını tasarlar (base adres yok),
  **Slave Interface Wrapper** yalnızca HDL / testbench / header / doküman / Excel üretir.
- Address Map & Interconnect Configurator ikiye ayrıldı: **Address Map Editor** (adresler, pencereler, sıra, harici
  slave'ler, Excel) ve **Interconnect Configurator** (modül adı, port stili, master'lar, blok diyagramı, üretim).
- Proje modeli: IP tanımları (`ips`, adres yok, `regspec` ile) ve adres haritası örnekleri (`instances`) ayrıldı;
  aynı IP adres haritasına birden çok kez eklenebilir. Proje dosyası biçim sürümü 2; sürüm 1 dosyaları açılırken çevrilir.
- Register haritası düzenlenen her yer Register Map Editor'u, adres düzenlenen her yer Address Map Editor'u,
  IP seçilen / eklenen her yer IP Library'yi (seçici diyalog) açar.
- IP Library: projedeki tüm IP'ler ve örnekleri; kütüphane IP'sini projeye alma (adres vermeden) ya da adres
  haritasına ekleme; aynı adlı IP için kullan / değiştir / yeni adla al.
- Debug Bridge: adres haritasındaki her örnek ayrı listelenir; register haritası düzenleme Register Map Editor'a taşındı.

## early-alpha 0.0.1 — ilk sürüm

| Bileşen | Sürüm |
|---|---|
| AXIL Studio (hub) | early-alpha 0.0.1 |
| Slave Interface Wrapper | early-alpha 0.0.1 |
| Address Map & Interconnect Configurator | early-alpha 0.0.1 |
| UART-to-AXI Debug Bridge | early-alpha 0.0.1 |
| IP Library | early-alpha 0.0.1 |

- Hub: başlatıcı, her araç kendi penceresinde; ortak proje (`.axproj.json`); kurumsal renk paleti, açık/koyu tema; Türkçe arayüz.
- Slave Interface Wrapper: register / bit alanı düzenleme, veri tipleri, değer açıklamaları, IP sürümü, HDL Designer `_pk` wrapper'ı, Excel (formüllü base adres), testbench, kütüphaneye kaydetme.
- Address Map & Interconnect Configurator: liste sırasına göre otomatik / sabit adres, sürükle-bırak, master/slave ekleme-silme, harici slave, blok diyagramı (zoom), Verilog önizleme.
- UART-to-AXI Debug Bridge: projeden adres haritası, ek IP ve ham adres erişimi, veri tipine göre yazma araçları, özel değer, register haritası düzenleme, canlı izleme ve geçmiş (CSV), config hazırlama / gönderme / karşılaştırma.
- IP Library: birden fazla `.axlib.json` kütüphanesi, IP sürümleri, projeye ekleme / projeden kaydetme, Wrapper ile bağlantı.
- Sekmeler ayrı pencereye alınabilir (çoklu monitör).
