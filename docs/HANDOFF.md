# Devir notu (AI oturumları arası)

Son güncelleme: 2026-12-18. Bu dosya, işi devralan asistanın kaldığı yerden devam etmesi için yazıldı.
Önce bu dosyayı, sonra `docs/ARCHITECTURE_UNIFIED_IP.md` (birleşik IP mimarisi ve 4 fazlı plan),
`docs/ROADMAP_VHDL.md` (0.1 proje kuralları, bölüm 2–3, Faz 3, bölüm 7),
`docs/RESET_STANDARD.md` ve `docs/VHDL_CODING_RULES.md` dosyalarını oku.

## Depo ve çalışma ağaçları

- Ana çalışma ağacı: `C:\Users\aliutkay\axil-wt\integ`, dal `feature/vhdl-integration` (uygulama, sürüm 0.1.137). `main` bu dala ileri sarıldı (2026-12-18).
- Her yol haritası adımının kendi worktree'si ve dalı var: `C:\Users\aliutkay\axil-wt\step-<adım>`
  (`feature/vhdl-step-...`). Bitmiş adımlar `feature/vhdl-integration`'a birleştirilir.
- Python: `C:\Users\aliutkay\AppData\Local\Programs\Python\Python314\python.exe`.
- Testler: `python -m pytest -q` (integ'de tamamı ~75 sn; son çalıştırma 913 passed, 0 failed; bir soket testi ara sıra kararsız, tekrar çalıştır).
  WSL'de GHDL / SymbiYosys gerektiren testler `tabbypy3 -m pytest ...` ile çalışır.
- Çeviri: `python scripts/i18n_check.py` 0 eksik vermeli; yeni ekran metinleri `axil_studio/i18n/tr.json`'a
  eklenir (json.dump, indent=1, ensure_ascii=False, LF).

## Sahibin kuralları (değişmez)

- **Git:** Her commit'ten sonra feature dalını pushla. `main`'e yalnızca sahip "maine gönder" deyince.
  PR açma. Hook'ları atlama.
- **Commit komutu:** `PATH=/c/Users/aliutkay/AppData/Local/Programs/Python/Python314:$PATH git commit ...`
  (pre-commit hook'u Python ister).
- **Sürüm:** `APP_VERSION`'ı sadece hook artırır (uygulama yolları değişince: `axil_studio/`, `hdl/`, `ips/` …).
  Sürüm artan her commit için `CHANGELOG.md`'ye Türkçe `## early-alpha <sürüm> — <başlık>` bölümü eklenir.
  Adım dallarında `## (dal <dal>) — <başlık>` biçimi kullanılır.
- **Hedefler:** Hedef FPGA'lar yalnızca Microchip ve Altera (Xilinx yok). Kodu Yosys sayılarına göre
  yeniden şekillendirme yok.
- **Kaynak eşitliği:** FF, CARRY ve RAM ref ile birebir aynı olmalı; LUT için yüzde toleransı yok, yalnız
  patlama koruması. Karar veren rapor Libero'dur.
- **Reset dönüşümleri** elle, kurallara göre yapılır. VHDL'yi betikle yeniden yazmak yok.
- **Doğrulama aşamalı:** önce hızlı, test edilmiş kod, sonra derin kanıt. Saatler süren doğrulamalar ertelenir.
- **Arayüz metinleri** kısa, profesyonel EDA etiketleridir; ekranda açıklama cümlesi yok. Onaylı prototipte
  olmayan yeni bir arayüz öğesi eklemeden önce sahibe sor.
- **Güvenlik:**
  - Giriş, lisans ve UAC işlemlerini sahip yapar; parola girilmez.
  - USB sürücüsü kurulmaz, kart testi yapılmaz.
  - İndirme için onay alınır.
- **Libero:** yalnızca ana oturum başlatır. Lisans hatası çıkarsa dur ve sahibe söyle.

## Son yapılanlar

- **0.1.132** (`8589b3d`): birleşik IP (block içe alma, mirror, Generate modu, top iskeleti).
- **0.1.133** (`29b593d`): IP editörü ekranları onaylı prototipe göre yeniden çizildi.
  - Yeni `axil_studio/tools/ip_widgets.py`: StepRail, ChoiceRow, StatTile, Chip, Segmented, ProblemList,
    TabStrip, Schematic.
  - `ip_editor.py`: Source / Interface (şema + rol paneli) / Review.
  - `regmap.py`: block başlık satırları, block paneli, Mirror → yerleşmemiş alanlar (`FieldSpec.mirror`).
  - Prototip, claude.ai artifact'i `4931eada-4e59-4900-9792-4411b7e89a3d` (dc-canvas). Ekran görüntüsü için:
    `QT_QPA_FONTDIR=C:/Windows/Fonts AXIL_SHOTS=<klasör> python -m pytest tests/test_ip_editor.py -k screens`.
  - Memory rolü görünür ama devre dışı (bu sürümde yok).
- **0.1.134** (`48c2c34`): 3.4b cmd_seq reset dönüşümü birleştirildi (Libero: RAM eşit, DFF farkı Synplify
  `pc` itmesi; ARI1 +1 / −3 ileride incelenecek).
- **0.1.135** (`41eedb7`): yalnız VHDL dışa aktarım (dal `feature/vhdl-export`). Dil seçimi yok; cmd_seq ve
  hexbus dışa aktarımda hâlâ Verilog (`axil_studio/core/sources.py` `CMD_SEQ_SOURCES`, `generators/hexbus_axil_top`).
- **0.1.136**: klasör düzeni 1. kısım (`verif/`, `reports/`).
- **0.1.137** (`38c89c1`): 3.5b hexbus reset dönüşümü birleştirildi (iki elle Libero düzeltmesi; ayrıntı CHANGELOG).
- **0.1.139** (dal `feature/vhdl-export-complete`): `cmd_seq` ve `hexbus` VHDL-93 dışa aktarımı tamamlandı,
  HDL Generator eski `iverilog` testbench kaldırıldı, örnekler `examples/cmd_seq_rs485/` tek örneğine sadeleştirildi.
- **0.1.140** (dal `feature/unified-ip-phase1`): Birleşik `IPDefinition` mimarisinin 1. fazı tamamlandı.
  Kütüphane (`IPLibrary`) ve proje (`.axil.json`) kayıt/açma yollarında parametrik/kompozit `IPDefinition` tanımlarının
  kayıpsız saklanması ve yolların göreceleştirilmesi (`sources.rebase_regspec`), kütüphane bağlı (`library`+`ip`) ve
  gömülü (`detached`/`def`) kompozit blokların (`ipwrap.load_block`, `block_from_entry`, çoklu `cores[]`) çözümü,
  System Builder'da instance başına elaborasyon (`Project.definition_of`, `axilgen.spec_from_ipblock`,
  `cheader.gen_system_header` ayrı ofset blokları), `filecheck` + `regmap.py`/`ip_library.py` köprüleri ve
  `docs/ARCHITECTURE_UNIFIED_IP.md` ile `tests/test_unified_ip.py` eklendi.
- **0.1.141** (dal `feature/unified-ip-phase2`): Birleşik IP Editörü arayüzü (**Faz 2**) mevcut AXIL Studio
  arayüzü üzerinde tamamlandı. `IpSteps` 4 adımlı akışı tüm IP'ler (0/1/N çekirdekli ve bloklu) için ortaklaştırıldı;
  menülerdeki çift yol (`New register map`, `Add a core…`, `Import ports…` / `PortImportDialog`) temizlendi;
  `AddBlockDialog` ile açık IP Kütüphanesinden bağlı veya gömülü kompozit blok ekleme ve parametre geçersiz kılma
  eklendi (`library.py` re-entrant yükleme koruması ile); `SourceStep` ve `InterfaceStep` çoklu çekirdeği (`cores[]`)
  destekleyecek şekilde güncellendi; `Registers` sekmesine canlı `ParamBar` önizleme şeridi ve
  `RegDialog`/`FieldDialog` içine formül/dizi (`offset`, `count`, `stride`, `if`, `width` ifadesi) düzenleme eklendi.
- **0.1.142** (dal `feature/unified-ip-phase2`): Register Map ve IP Editörü arayüzündeki tıklama/boyut kayması
  hataları düzeltildi (`SourceStep`, `Inspector`, `CheckStep.problems` kaydırılabilir, `reg_sub`/`FieldsTree`/
  `RegTree`/`place_btn` boyutları kilitlendi; `test_regmap_ui_geometry_stability` eklendi).

## Açık işler (öncelik sırasıyla)

-1. **Birleşik IP Mimarisi — Faz 3..4 (`docs/ARCHITECTURE_UNIFIED_IP.md`):**
   Faz 1 (`0.1.140`) ve Faz 2 (`0.1.141`) tamamlandı. Sıradaki iş **Faz 3 (System Builder & HDL Generator entegrasyonu)**:
   System Builder ve HDL Generator içinde bildirimsel `IPDefinition` IP'leri için ortak gömülü Instance Parametre Paneli
   eklenmesi (harici Python gerekmeden), tek kök klasör altında VHDL-93 dışa aktarım UX iyileştirmeleri ve
   `ips/axilgpio` bloğunun bildirimsel `IPDefinition` (`axilgpio_core.vhd` + `axilgpio_regs.regspec.json`) yapısına
   geçirilmesi (`uart`/`hexbus` eski üreteçleri yedek olarak korunacak); ardından **Faz 4** ile temizlik ve cila.

0. **cmd_seq ve hexbus dışa aktarımını VHDL'ye çevir: tamamlandı (0.1.139, dal `feature/vhdl-export-complete`).**
   `CMD_SEQ_SOURCES`, `cmdseq.py` (`_cmd_seq_pk.vhd`, `_inst.vhd`), `export.py` ve `generators/hexbus_axil_top`
   VHDL-93'e bağlandı; GHDL `--std=93 -Wall` analiz ve elaborasyon testleriyle doğrulandı.

1. **3.4b cmd_seq reset dönüşümü: birleştirildi (0.1.134).** Libero sonucu `hdl/vhdl/cmd_seq/reports/libero.log`.
2. **3.5b hexbus reset dönüşümü: birleştirildi (0.1.137).** Libero `hdl/vhdl/hexbus/libero.log`:
   hbidle (sayaç kendi artırması) ve hbauto (`period_src` / `period_dec` ortak azaltıcı) elle düzeltildi.
   `hexbus_axil_top`: RAM eşit, DFF 661→660, ARI1 219→222 (yalnız Synplify eşlemesi; ileride bakılabilir).
   V3: üst 4/4 kanıtlı, hbidle BOUNDED(512), hbauto 3/3 BOUNDED(32), 5/5 mutasyon. hexbus dışa aktarımı
   madde 0 ile birlikte VHDL-93'e bağlandı (`0.1.139`).
3. **IP editörü:** alt durum satırı pencerenin durum çubuğunda (Ready + doğrulama özeti) zaten var.
   Uygulamayı açıp ekranları prototiple bir kez de gözle karşılaştır.
3b. **İleride incelenecek — cmd_seq ARI1 (CARRY) farkı:** 3.4b Libero'da ARI1 `cmd_seq` 1520→1521,
   `cmd_seq_axi4` 1558→1555. Sahip şimdilik kabul etti ve dal birleştirildi (0.1.134). Nedeni bulunmalı:
   `.vm` netlistlerinde ARI1 zincirlerini ref / yeni karşılaştır (`par-scratch\ffdiff.py` benzeri; projeler
   `v8-libero-scratch\c34b_ref`, `c34b_new`). Gerçek bir tasarım farkıysa kurallara göre elle düzelt;
   Synplify eşleme farkıysa belgele.
4. **Klasör düzeni (sahip istedi), 1. kısım birleştirildi (0.1.136):** `ips/uart/vhdl`, `ips/axilgpio/{vhdl,core}`, `hdl/vhdl/{interconnect,cmd_seq}`
   klasörleri düzenlendi (`feature/tidy-folders`): kökte yalnız dağıtılan `.vhd` (ve `core/` altında uygulama
   dosyaları), 1:1 altın `ref/` yerinde, kanıt betikleri `verif/`, kayıtlar `reports/` altında;
   `ips/uart/vhdl/skidbuffer.vhd` kopyası kaldırıldı (`hdl/vhdl/common/skidbuffer.vhd` tek kopya).
   - Kalanlar (sıradaki iş): `hdl/vhdl/hexbus` düzenlemesi ve Verilog tarafı
     (`hdl/v2005` → `hdl/verilog`, `hdl/cmd_seq` → `hdl/verilog/cmd_seq`).
5. **İleride (sahip onayladı, şimdi değil) — tam (sınırsız) V3 kanıtı:** V3 şu an çoğu blokta sınırlı.
   Yöntem: k-indüksiyon için elle yazılan değişmezler (sayaç sınırları, FSM durumları, işaretçi
   ilişkileri), büyük RAM'lerin soyutlanması (cmd_seq imem / dmem, ufifo), bileşimsel kanıt (alt modül
   kanıtlanır, üstte kara kutu; hexbus üst modülünde zaten böyle) ve temsilî küçük parametreler.
   - Kaynak: kanıt başına birkaç dakika–1 saat, 1–4 GB bellek; bu laptop yeter (tahmin).
   - Asıl maliyet mühendislik süresi: değişmezlerin yazılması ve sınanması.
   - Ertelenenler: 16 UART LGFLEN=10 seti; cmd_seq `seq_min_tmo` ve `axi4_small_ids` (30 dk'da kesildi).
6. **Bekleyen yol haritası:** sıradaki adımlar için `docs/ROADMAP_VHDL.md` Faz 3 tablosuna bak.

## Yardımcılar

- Libero kıyas betikleri: 3.4b `par-scratch\libero34b_*.log`, 3.5b `par-scratch\libero35b.sh`. Libero'yu yalnız
  ana oturum çalıştırır, aynı anda tek iş; tek blok sentezinde "I/O modules exceeds" yerleşim hatası beklenir, sayılar geçerli.
- `C:\Users\aliutkay\axil-wt\par-scratch\`: alt ajan brifleri (`brief_*.txt`), loglar, `agy_wt.sh` /
  `agy_chain.sh`. `agy -p` (Antigravity CLI) uygulamalı işler için alt ajan olarak kullanılabilir;
  commit / push her zaman ana oturumda yapılır.
- Asistan hafızası (Claude): `C:\Users\aliutkay\.claude\projects\C--Users-aliutkay-OneDrive-Masa-st--Yeni-Proje\memory\`
  (kuralların ayrıntılı gerekçeleri).
