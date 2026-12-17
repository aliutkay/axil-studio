# Devir notu (AI oturumları arası)

Son güncelleme: 2026-12-17. Bu dosya, işi devralan asistanın kaldığı yerden devam etmesi için yazıldı.
Önce bu dosyayı, sonra `docs/ROADMAP_VHDL.md` (0.1 proje kuralları, bölüm 2–3, Faz 3, bölüm 7),
`docs/RESET_STANDARD.md` ve `docs/VHDL_CODING_RULES.md` dosyalarını oku.

## Depo ve çalışma ağaçları

- Ana çalışma ağacı: `C:\Users\aliutkay\axil-wt\integ`, dal `feature/vhdl-integration` (uygulama, sürüm 0.1.133).
- Her yol haritası adımının kendi worktree'si ve dalı var: `C:\Users\aliutkay\axil-wt\step-<adım>`
  (`feature/vhdl-step-...`). Bitmiş adımlar `feature/vhdl-integration`'a birleştirilir.
- Python: `C:\Users\aliutkay\AppData\Local\Programs\Python\Python314\python.exe`.
- Testler: `python -m pytest -q` (integ'de tamamı ~75 sn; son çalıştırma 863 passed, 0 failed).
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

## Açık işler (öncelik sırasıyla)

0. **Yalnız VHDL dışa aktarım (sürüyor):** worktree `C:\Users\aliutkay\axil-wt\vhdl-export`, dal `feature/vhdl-export`.
   - Uygulama araçların son VHDL sürümlerini kullanacak; dil seçimi kalkıyor. cmd_seq ve hexbus,
     reset adımları bitene kadar Verilog olarak gidiyor.
   - Alt ajan brifi `par-scratch\brief_export.txt`, log `par-scratch\agy_export.log`.
   - Bitince sonucu doğrula, CHANGELOG'u yaz, commit'le, pushla ve integ'e birleştir.
   - Libero kıyasları: 3.4b sonuçları `par-scratch\libero34b_*.log`; 3.5b için betik `par-scratch\libero35b.sh`
     (çıktılar `libero35b_*.log`). Libero'yu yalnız ana oturum çalıştırır, aynı anda tek iş.

1. **(Birleştirildi, 0.1.134) 3.4b cmd_seq reset dönüşümü:** worktree `step-3.4b`, dal `feature/vhdl-step-3.4b-cmdseq-reset`,
   son commit `31937e0` (WIP).
   - V3 betiği ve mutasyonlar güncel; tüm mutasyonlar yakalanıyor.
   - Kalan: Libero'da FF / RAM'in ref ile eşit olduğunu doğrula, sonra WIP'i bitir ve integ'e birleştir.
2. **3.5b hexbus reset dönüşümü:** worktree `step-3.5b`, dal `feature/vhdl-step-3.5b-hexbus-reset`,
   son commit `ea34dbe` (WIP).
   - 1:1 dosyalar `hdl/vhdl/hexbus/ref/` altında (V3 altını). Yeni stil `hdl/vhdl/hexbus/*.vhd`;
     V3 betiği `hexbus_reset_v3.py`.
   - Windows hızlı testleri: 38 passed, 20 xfailed. Alt ajanın raporuna göre WSL'de 159 passed.
   - Yosys farkları:
     - `hbauto` CARRY: PF 160→162, CV 198→170.
     - `rxuartlite` CV CARRY: 36→35.
     - `hbidle` LUT: 8→70 PF. Nedeni, async reset eklenince `idl_word_r` için senkron reset FF eşlemesinin
       kaybolması.
   - CARRY'nin ref'e eşit olması kuralı gereği Libero'da kontrol edilmeli. Eşit değilse kod Yosys'e göre
     değil, kurallara göre elle düzeltilir.
   - Rapordaki "21 önceden var olan hata" (`tests/part2/test_hdl.py` CRLF altın farkı vb.) o worktree'ye
     özgü olabilir; integ'de tam paket temiz geçiyor. Birleştirmeden önce kontrol et.
3. **IP editörü:** alt durum satırı pencerenin durum çubuğunda (Ready + doğrulama özeti) zaten var.
   Uygulamayı açıp ekranları prototiple bir kez de gözle karşılaştır.
3b. **İleride incelenecek — cmd_seq ARI1 (CARRY) farkı:** 3.4b Libero'da ARI1 `cmd_seq` 1520→1521,
   `cmd_seq_axi4` 1558→1555. Sahip şimdilik kabul etti ve dal birleştirildi (0.1.134). Nedeni bulunmalı:
   `.vm` netlistlerinde ARI1 zincirlerini ref / yeni karşılaştır (`par-scratch\ffdiff.py` benzeri; projeler
   `v8-libero-scratch\c34b_ref`, `c34b_new`). Gerçek bir tasarım farkıysa kurallara göre elle düzelt;
   Synplify eşleme farkıysa belgele.
4. **Klasör düzeni (sahip istedi):** dışa aktarım ile 3.4b / 3.5b birleştirildikten sonra yapılacak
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
