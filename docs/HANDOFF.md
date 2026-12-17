# Devir notu (AI oturumları arası)

Son güncelleme: 2026-12-17. Bu dosya, işi devralan asistanın kaldığı yerden devam etmesi için yazıldı.
Önce bu dosyayı, sonra `docs/ROADMAP_VHDL.md` (0.1 proje kuralları, bölüm 2–3, Faz 3, bölüm 7),
`docs/RESET_STANDARD.md` ve `docs/VHDL_CODING_RULES.md` dosyalarını oku.

## Depo ve çalışma ağaçları

- Ana çalışma ağacı: `C:\Users\aliutkay\axil-wt\integ`, dal `feature/vhdl-integration` (uygulama, sürüm 0.1.135).
- Her yol haritası adımının kendi worktree'si ve dalı var: `C:\Users\aliutkay\axil-wt\step-<adım>`
  (`feature/vhdl-step-...`). Bitmiş adımlar `feature/vhdl-integration`'a birleştirilir.
- Python: `C:\Users\aliutkay\AppData\Local\Programs\Python\Python314\python.exe`.
- Testler: `python -m pytest -q` (integ'de tamamı ~75 sn; son çalıştırma 901 passed, 0 failed; bir soket testi ara sıra kararsız, tekrar çalıştır).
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

## Açık işler (öncelik sırasıyla)

0. **Klasör düzeni, 1. kısım (sürüyor):** worktree `C:\Users\aliutkay\axil-wt\tidy-folders`, dal
   `feature/tidy-folders`.
   - VHDL blok klasörlerinde kanıt betikleri `verif/`, kayıtlar `reports/` altına taşınıyor.
   - Çift `ips/uart/vhdl/skidbuffer.vhd` kaldırılıyor.
   - hexbus, `hdl/v2005` ve `hdl/cmd_seq` bu kısma dahil değil.
   - Alt ajan brifi `par-scratch\brief_tidy.txt`, log `par-scratch\agy_tidy.log`.
   - Bitince testleri kendin çalıştır, CHANGELOG'u yaz, commit'le, pushla ve integ'e birleştir.
   - Libero kıyas betikleri: 3.4b için `par-scratch\libero34b_*.log`, 3.5b için `par-scratch\libero35b.sh`.
     Libero'yu yalnız ana oturum çalıştırır, aynı anda tek iş.
0b. **cmd_seq dışa aktarımını VHDL'ye çevir:** 3.4b birleşti ama `CMD_SEQ_SOURCES` hâlâ Verilog.
   cmd_seq sarmalayıcıları (`cmd_seq_pk`, Debug Bridge üreteci) VHDL entity'leriyle uyumlu hale
   getirilmeli ve testlerle doğrulanmalı.

1. **3.4b cmd_seq reset dönüşümü: birleştirildi (0.1.134).** Libero sonucu `hdl/vhdl/cmd_seq/libero.log`.
2. **3.5b hexbus reset dönüşümü:** worktree `step-3.5b`, dal `feature/vhdl-step-3.5b-hexbus-reset`,
   son commit `43211d1`. Sahibin birleştirme kararı bekleniyor.
   - 1:1 dosyalar `hdl/vhdl/hexbus/ref/` altında (V3 altını). Yeni stil `hdl/vhdl/hexbus/*.vhd`;
     V3 betiği `hexbus_reset_v3.py`. Windows hızlı testleri: 38 passed, 20 xfailed.
   - Libero V8 (`hdl/vhdl/hexbus/libero.log`):
     - hbauto, hbidle, rxuartlite tek başına: FF, ARI1 ve RAM eşit.
     - `hexbus_axil_top`: RAM eşit, DFF 661→660, ARI1 219→254, LUT 676→718.
   - ARI1 +35'in kaynağı: üst modülün içinde hbauto'da `period_cnt` için ayrı bir 32 bitlik çıkarıcı
     (`ctrl_proc.period_cnt_10`). Ref'te Synplify tek çıkarıcıyı (`un5`) paylaşıyor. Reset dönüşümü
     `period_val`'i ayrı bir süreç (`data_proc`) içine taşıdı; olası neden bu.
   - hbidle LUT 7→36 (patlama korumasını aşıyor): `idl_word_r` asenkron reset ile IDLE_WORD'e kuruluyor.
     `i_busy='0'` iken IDLE_WORD'e yeniden yükleme artık SLE'nin senkron girişlerine değil, LUT'lara gidiyor.
   - İnceleme için Libero projeleri: `v8-libero-scratch\c35b_{ref,new}_<top>`; modül başına sayım betiği
     `par-scratchrigrp.py`.
3. **IP editörü:** alt durum satırı pencerenin durum çubuğunda (Ready + doğrulama özeti) zaten var.
   Uygulamayı açıp ekranları prototiple bir kez de gözle karşılaştır.
3b. **İleride incelenecek — cmd_seq ARI1 (CARRY) farkı:** 3.4b Libero'da ARI1 `cmd_seq` 1520→1521,
   `cmd_seq_axi4` 1558→1555. Sahip şimdilik kabul etti ve dal birleştirildi (0.1.134). Nedeni bulunmalı:
   `.vm` netlistlerinde ARI1 zincirlerini ref / yeni karşılaştır (`par-scratch\ffdiff.py` benzeri; projeler
   `v8-libero-scratch\c34b_ref`, `c34b_new`). Gerçek bir tasarım farkıysa kurallara göre elle düzelt;
   Synplify eşleme farkıysa belgele.
4. **Klasör düzeni, 2. kısım:** 3.5b kararından sonra yapılacak
   (önce yapılırsa o dallarla çakışır). Plan:
   - Her VHDL blok klasöründe (`ips/uart/vhdl`, `ips/axilgpio/vhdl`, `hdl/vhdl/{interconnect,cmd_seq,hexbus}`)
     kökte yalnız dağıtılan `.vhd` kalsın. `ref/` (1:1 altın) yerinde kalır. Kanıt betikleri (`equiv*.py`,
     `*_reset_v3.py`, `pk_equiv.py`, `v5_*.py`) `verif/` altına, kayıtlar (`sweep*.log`, `libero*.log`,
     `v3_run.log`) `reports/` altına taşınır.
   - `ips/uart/vhdl/skidbuffer.vhd`, `hdl/vhdl/common/skidbuffer.vhd` ile birebir aynı; tek kopya
     (`hdl/vhdl/common`) kalır.
   - Verilog tarafı: `hdl/v2005` → `hdl/verilog`, `hdl/cmd_seq` → `hdl/verilog/cmd_seq`.
   - Bütün yol başvuruları (testler, `axil-ip.json` / `*.axlib.json`, üreteçler, `xbargen` başlık yorumları)
     güncellenir. Tam test paketi ve WSL GHDL kanıt testleri geçmeli.
5. **Bekleyen yol haritası:** sıradaki adımlar için `docs/ROADMAP_VHDL.md` Faz 3 tablosuna bak.

## Yardımcılar

- `C:\Users\aliutkay\axil-wt\par-scratch\`: alt ajan brifleri (`brief_*.txt`), loglar, `agy_wt.sh` /
  `agy_chain.sh`. `agy -p` (Antigravity CLI) uygulamalı işler için alt ajan olarak kullanılabilir;
  commit / push her zaman ana oturumda yapılır.
- Asistan hafızası (Claude): `C:\Users\aliutkay\.claude\projects\C--Users-aliutkay-OneDrive-Masa-st--Yeni-Proje\memory\`
  (kuralların ayrıntılı gerekçeleri).
