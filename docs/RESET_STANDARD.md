# AXIL Studio — Reset Mimarisi ve RTL Kodlama Standardı

> **Hedef Profil:** Tek ve sade bir kod stili (`generate` ile reset tipi seçimi **yok**); Verilog tarafında saf **Verilog-2001 / Verilog-2005** (`localparam` **yok**), doğrudan VHDL yazılan kütüphane bloklarında **VHDL-93 / VHDL-2008**.  
> **Birincil Hedef Silikonlar:** **Microchip (eski Microsemi)** (PolarFire, PolarFire SoC, SmartFusion2, IGLOO2, RTG4, ProASIC3) + **Intel / Altera** (Cyclone IV/V/10, Arria 10, MAX 10, MAX II/V CPLD) + genel CPLD'ler.  
> **İkincil Uyumluluk:** **Intel Hyperflex** (Stratix 10, Agilex) ve **AMD / Xilinx** (7-Series, UltraScale/UltraScale+, Versal) üzerinde ek ceza doğurmadan temiz sentez.

Bu belge hem tasarım ekibi hem de bu repoda RTL (`.v` / `.vhd`) ve kod üretici (generator) değişikliği yapacak yapay zeka ajanları için **bağlayıcı (normatif) referans** niteliğindedir.

---

## 1. Karar Özeti (Zorunlu Kurallar)

Bu repodaki tüm sentezlenebilir RTL dosyaları (`.v` ve `.vhd`) ile HDL üreten Python modülleri aşağıdaki **8 temel kurala** uyar:

1. **Tek Reset Polaritesi — Active-Low:** Tüm donanım reset portları ve iç reset ağları **active-low**'dur (`S_AXI_ARESETN`, `ARESETN`, iç alt modüllerde `i_reset_n`). İçeride `wire i_reset = !S_AXI_ARESETN;` (veya VHDL'de `i_reset <= not S_AXI_ARESETN;`) şeklinde terslenmiş active-high reset ağı **üretilmez**.
2. **Tek Donanım Reset Mimarisi — Asenkron Assertion, Senkron Deassertion:**
   * Sistem / clock domain girişinde harici reset, `POWER_ON_RESET_N` / `DEVICE_INIT_DONE` ve `pll_locked` sinyalleri bir **`reset_bridge`** (en az 2–3 FF'li synchronizer) üzerinden geçirilir.
   * Tüm resetlenebilir kontrol flip-flopları **asenkron active-low** kodlanır:
     ```verilog
     always @(posedge clk or negedge i_reset_n) begin
         if (!i_reset_n) begin
             ...
         end else begin
             ...
         end
     end
     ```
     *(VHDL karşılığı: `process(clk, i_reset_n)` içinde `if i_reset_n = '0' then ... elsif rising_edge(clk) then ...` — bkz. Bölüm 4.)*
3. **Hard Reset ile Soft Reset Kesin Ayrımı (Glitch Yasağı):**
   * Yazılımsal veya protokol kaynaklı resetler (`dec_reset` / hexbus `'T'`, `rx_uart_reset`, `tx_uart_reset`, `rx_break`, `cmd_reset` vb.) **ASLA** `S_AXI_ARESETN` / `i_reset_n` ile kombinasyonel kapıda (`&&`, `||`, `&`, `|`, `and`, `or`) birleştirilip asenkron reset portuna **sürülemez**.
   * Hard reset (`i_reset_n`) asenkron `if (!i_reset_n)` / `if i_reset_n = '0'` dalında, soft reset (`i_soft_reset`) ise `else if (i_soft_reset)` / `elsif rising_edge(clk) then if i_soft_reset = '1'` dalında **senkron** işlenir.
4. **Control Path Resetli, Data Path ve Bellek Dizileri Resetsiz:**
   * FSM durumları, handshake bayrakları (`*VALID`, `*READY`), sayaçlar, FIFO işaretçileri (`wr_addr`, `rd_addr`, `r_fill`), kesme/durum bayrakları (`W1C`, `PULSE`), dışa giden kontrol/konfigürasyon register'ları (`RW`, `o_gpio`) **mutlaka asenkron active-low resetlenir**.
   * Saf veri yolu pipeline register'ları ve **RAM / FIFO bellek dizileri** (`reg [W-1:0] mem [0:D-1]` / VHDL `array`) **resetlenmez** ve mutlaka **ayrı bir `always @(posedge clk)` / `process(clk)` bloğunda** yazılır.
5. **Kısmi Reset (Partial Reset) Yasağı:**
   * Aynı asenkron reset bloğu (`always @(posedge clk or negedge i_reset_n)` veya `process(clk, i_reset_n)`) içinde bazı register'lara reset atayıp bazılarına atamamak **yasaktır** (sentezci resetsiz register'ın `CE`/`EN` pinine ekstra mantık ekler). Resetsiz register'lar her zaman ayrı `always @(posedge clk)` / `process(clk)` bloğuna alınır.
6. **`if (!i_reset_n)` / `if i_reset_n = '0'` Koşulunda Ek Şart Yasağı (`OPT_LOWPOWER` Kuralı):**
   * Asenkron reset dalında **asla** `if (OPT_LOWPOWER && !S_AXI_ARESETN)` gibi birleşik ifade yazılmaz. Asenkron dal sadece `if (!S_AXI_ARESETN)` / `if i_reset_n = '0'` olabilir.
7. **`initial` ve VHDL Sinyal İlk Değerlerine (`:=`) Güvenme Yasağı:**
   * Microchip Flash FPGA'lerde fabric flip-flopları güç açılışında **belirsiz (indeterminate)** durumdadır; sentez araçları Verilog `initial` bloklarını ve VHDL `signal r : ... := '0';` başlangıç değerlerini yok sayar. Sentezlenebilir RTL'nin doğru çalışması hiçbir zaman bu başlangıç değerlerine dayanmaz (`initial` yalnızca `` `ifdef FORMAL `` koruması altında kalabilir).
8. **Dil Standardı ve `generate` Yasağı:**
   * Verilog dosyalarında `always_ff`, `logic`, `bit` gibi SystemVerilog yapıları ve `localparam` **kullanılmaz** (`hdl/v2005/no_localparam.py --check` ve `tests/test_v2005.py` geçmelidir).
   * VHDL kütüphane bloklarında **VHDL-93 uyumlu açık hassasiyet listesi** (`process(clk, i_reset_n)`) ve `ieee.numeric_std` kullanılır.
   * `_pk` (HDL Designer) sarmalayıcıları **parametresiz** kalır.
   * Reset tipini seçmek için `generate` (`if (ASYNC_RESET)` / `if ASYNC_RESET generate`) **eklenmez**; tüm repoda tek stil kullanılır.

---

## 2. Teknik Gerekçeler (Resmi Üretici Dokümanlarına Dayalı Analiz)

### 2.1. Microchip (eski Microsemi / Actel) — PolarFire, SmartFusion2, IGLOO2, RTG4, ProASIC3
* **Doğal Active-Low Silikon (`ALn` / `SLn`):** *PolarFire Family Fabric User Guide (UG0680, Bölüm 1.1)* ve *Macro Library User Guides* dokümanlarına göre fabric içindeki Sequential Logic Element (**SLE**) flip-flopları doğal **active-low** asenkron yükleme/reset (`ALn`) ve senkron yükleme/reset (`SLn`) pinlerine sahiptir (`ADn`/`SD` statik konfigürasyonu ile `0` veya `1` değerine resetlenir). LSRAM pipeline register'larında da reset pinleri (`ARST_N`, `SRST_N`) doğal **active-low**'dur.
* **Güç Açılışında Belirsiz Durum (Indeterminate Power-Up):** *PolarFire Family Power-Up and Resets User Guide (Bölüm 4.3)* açıkça belirtir:
  > *"The Fabric flip-flops power-up in an indeterminate state. A reset pulse is required to force the initial state of flip-flops to a known value."*
  
  SRAM FPGA'lerdeki (Xilinx/Intel) konfigürasyon sonrası `INIT`/GSR varsayımı Flash tabanlı Microchip FPGA'lerde **geçersizdir**. ZipCPU kökenli `initial r = 0;` satırları Microchip silikonunda işlevsizdir; kontrol register'larının tamamında gerçek bir reset darbesi zorunludur.
* **Resmi Reset Şeması (`CORERESET_PF`):** Aynı dokümanın 4.3. bölümü resmi olarak **asenkron assertion + senkron deassertion** ve **active-low** (`FABRIC_RESET_N`) mimarisini önerir. Ayrıca PLL kilitlenene kadar clock üretmiyorsa **saf senkron resetin çalışmayacağı** (clock kenarı olmadığı için FF'lerin resetlenemeyeceği) uyarısını yapar.
* **Öncelik Sırası:** SLE içinde donanım önceliği **`ALn` (Async) > `EN` (Clock Enable) > `SLn` (Sync)** şeklindedir (*AC463*). Asenkron reset kullanıldığında `EN` ile hiçbir öncelik çakışması oluşmaz.

### 2.2. Intel / Altera — Cyclone, Arria 10, MAX 10, MAX II / MAX V CPLD (+ Hyperflex)
* **Doğal Active-Low Silikon (`clrn`):** Geleneksel Intel/Altera FPGA'lerde (Cyclone, Arria, MAX 10) ve CPLD'lerde (MAX II/V, MAX 3000A/7000 `GCLRn`) flip-flop çekirdeğindeki asenkron clear pini **`clrn` (active-low)**'dur.
* **Resmi Öneri:** *Quartus Prime Pro/Standard Edition User Guide: Design Recommendations (Bölüm 3.3.1.3 / 1.4.1.3 — Use Synchronized Asynchronous Reset)* saf senkron ve saf asenkron resetlerin dezavantajlarını aşmak için **active-low `reset_n` ile asenkron assertion, senkron deassertion** yapısını önerir.
* **Kritik Donanım Önceliği (*Bölüm 2.5.2 — Secondary Register Control Signals*):** Tüm Altera ailelerinde öncelik sırası sabittir:
  **`clrn` (Async Clear) > `ena` (Clock Enable) > `sclr` (Sync Clear) > `sload` > `data`**.
  * Senkron reset (`sclr`), `ena`'nın **üstüne** yazılırsa Quartus `ena`'yı LUT/datapath içine emüle eder (ek alan ve timing kaybı).
  * Asenkron reset (`clrn`) ise **en yüksek önceliğe** sahip olduğundan `if (!i_reset_n) ... else if (en) ...` kalıbı sıfır ek mantıkla doğrudan donanıma oturur.
* **Hyperflex (Stratix 10 / Agilex) Etkisi:** *Hyperflex Architecture High-Performance Design Handbook (Bölüm 3.2)* uyarınca Hyper-Register'larda reset pini yoktur. Bu standartta **datapath ve pipeline register'ları zaten resetsiz** bırakıldığı için Hyper-Retiming'in önü açık kalır; yalnızca dar kontrol yolunda asenkron reset bulunur.

### 2.3. AMD / Xilinx — 7-Series, UltraScale/UltraScale+, Versal
* **Neden Bu Standart Xilinx'te de Temiz Çalışır?**
  1. *UG949 (Reset and Clock Enable Precedence)* uyarınca AMD/Xilinx FF'lerinde öncelik **`Set/Reset > Clock Enable (CE)`** şeklindedir. Senkron resette Intel/Microchip (`ena/EN > sclr/SLn`) ile Xilinx (`R > CE`) **ters** iken, **asenkron resette her üç üretici de aynı önceliğe (`Async Reset > Enable`) sahiptir.**
  2. *UG949 (Synchronous Reset vs. Asynchronous Reset)* asenkron resetin en büyük sakıncaları olarak **DSP48/BRAM/SRL paketlemesini bozması** ve **senkronize edilmemiş deassertion'ın metastability yaratması** konularını sıralar. Bu standartta:
     * RAM/FIFO/datapath register'ları **resetsiz** olduğu için BRAM/SRL/DSP çıkarımı bozulmaz.
     * `reset_bridge` ile deassertion **senkronize** edildiği için recovery/removal timing ihlali engellenir.
  3. UltraScale/UltraScale+ ve Versal CLB'lerinde yerel kontrol inverter'ı olduğu için active-low cezası yoktur; 7-Series'te ise tasarımda karışık polarite kullanılmadığı (tek `S_AXI_ARESETN` ağı) için control-set patlaması oluşmaz.

### 2.4. Özet Karşılaştırma

| Kriter | Microchip (PolarFire / SF2 / IGLOO2 / RTG4) | Intel Geleneksel + CPLD (Cyclone / Arria 10 / MAX 10 / MAX V) | Intel Hyperflex (Stratix 10 / Agilex) | AMD / Xilinx (7-Series / US+ / Versal) |
| :--- | :--- | :--- | :--- | :--- |
| **Doğal FF Polaritesi** | Active-Low (`ALn`, `SLn`) | Active-Low (`clrn`) | ALM `clrn`, Hyper-Reg yok | Active-High *(US+/Versal lokal inv.)* |
| **Power-Up FF Durumu** | **Belirsiz (Reset şart)** | Bilinen | Retiming için reset sekansı önerilir | Bilinen (GSR) |
| **Async Reset vs. Enable** | **`ALn` > `EN`** | **`clrn` > `ena`** | ALM: `clrn` > `ena` | **`CLR` > `CE`** |
| **Sync Reset vs. Enable** | `EN` > `SLn` | `ena` > `sclr` | — | `R` > `CE` *(çelişkili)* |
| **Bu Standarda Uyum** | **%100 Doğal (Optimal)** | **%100 Doğal (Optimal)** | Yüksek *(datapath resetsiz)* | Yüksek *(RAM/DSP resetsiz + öncelik uyumlu)* |

**Sonuç:** Intel + Microchip + CPLD önceliğinde tek bir kod stili seçildiğinde **Active-Low, Asenkron Assert / Senkron Deassert + Resetsiz Datapath** hem silikon eşleşmesi, hem Flash power-up güvenliği, hem de üreticiler arası öncelik uyumu bakımından tartışmasız en güçlü ortak standarttır.

---

## 3. Normatif Verilog-2005 Kod Şablonları

Aşağıdaki tüm örnekler `iverilog -g2001`, `iverilog -g2005`, `no_localparam.py --check`, Libero/Synplify Pro, Quartus Prime ve Vivado ile doğrudan uyumludur.

### 3.1. Şablon 1 — `reset_bridge` (Her Clock Domain Girişinde 1 Adet)

Harici buton, `POWER_ON_RESET_N` / `DEVICE_INIT_DONE` ve `pll_locked` sinyalleri tek bir active-low kaynakta birleştirilip (`arst_in_n = ext_rst_n & pll_locked & init_done`) clock domain'ine bu köprü üzerinden sokulur:

```verilog
`default_nettype none

module reset_bridge #(
    parameter integer SYNC_STAGES = 3  // >= 2; yuksek MTBF ve c-cycle guvenligi icin 3
) (
    input  wire i_clk,
    input  wire i_arst_n,     // Asenkron active-low kaynak reset
    output wire o_rst_sync_n  // Senkron deassert edilmis active-low cikis
);
    // Vivado (ASYNC_REG), Synplify/Libero (syn_preserve), Quartus (altera_attribute)
    (* ASYNC_REG = "TRUE",
       syn_preserve = 1,
       altera_attribute = "-name SYNCHRONIZER_IDENTIFICATION FORCED_IF_ASYNCHRONOUS; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON" *)
    reg [SYNC_STAGES-1:0] r_sync;

    always @(posedge i_clk or negedge i_arst_n) begin
        if (!i_arst_n)
            r_sync <= {SYNC_STAGES{1'b0}};
        else
            r_sync <= {r_sync[SYNC_STAGES-2:0], 1'b1};
    end

    assign o_rst_sync_n = r_sync[SYNC_STAGES-1];
endmodule
```

**SDC / XDC Kuralı:** Sadece `reset_bridge`'in harici asenkron giriş pini (`i_arst_n` -> `r_sync`'in async clear pini) false-path yapılır; **`o_rst_sync_n` ağına ASLA `set_false_path` verilmez** (STA aracı downstream FF'lerde recovery/removal kontrolünü yapmalıdır):
```tcl
# Ornek (arac pin adina gore uyarlanir: Libero ALn / Quartus clrn / Vivado CLR)
set_false_path -from [get_ports {ext_rst_n}] -to [get_pins -hier *u_rst_bridge/r_sync*/CLR*]
```

> **Microchip PolarFire / SmartFusion2 Notu:** Üst seviyede Microchip `CORERESET_PF` IP'si kullanılıyorsa, `CORERESET_PF` zaten asenkron assert / senkron deassert active-low (`FABRIC_RESET_N`) ürettiği için aynı clock domain'inde ikinci bir `reset_bridge` gerekmez; `FABRIC_RESET_N` doğrudan `S_AXI_ARESETN` portuna bağlanabilir.

---

### 3.2. Şablon 2 — Kontrol Yolu ve Veri Yolu Ayrımı

**DOĞRU:** Kontrol ve veri register'ları ayrı `always` bloklarında:

```verilog
    // 1) CONTROL PATH: Asenkron active-low reset (her zaman ilk dal)
    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            r_valid <= 1'b0;
            r_state <= ST_IDLE;
            r_ctrl  <= DEFAULT_CTRL;
        end else if (i_en) begin
            r_valid <= i_valid;
            r_state <= next_state;
            r_ctrl  <= next_ctrl;
        end
    end

    // 2) DATA PATH: Reset YOK (ayri always blogu)
    always @(posedge S_AXI_ACLK) begin
        if (i_en)
            r_data <= i_data;
    end
```

**YANLIŞ (Kısmi Reset — YASAK):**
```verilog
    // YANLIS! r_data resetlenmedigi halde async reset blogunda:
    // Sentezci r_data'nin EN/CE pinine ekstra mantik ekler ve DRC uyarisi uretir.
    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            r_valid <= 1'b0;
        end else begin
            r_valid <= i_valid;
            r_data  <= i_data; // <-- YANLIS YERDE!
        end
    end
```

---

### 3.3. Şablon 3 — Hard Reset (Asenkron) + Soft Reset (Senkron) Birlikte Kullanımı

Bu kural özellikle `hexbus_axil_top.v` (`dec_reset`), `axiluart_v2.v` (`rx_uart_reset`, `tx_uart_reset`, `rx_break`) ve `cmd_seq_core.v` (`cmd_reset`) için **kritiktir**.

**DOĞRU:** Hard reset asenkron, soft reset senkron:
```verilog
    // Alt modul portlari ayri olmalidir:
    //   input wire i_reset_n,    // Hard reset (active-low, asenkron)
    //   input wire i_soft_reset  // Soft reset (active-high, senkron)

    always @(posedge i_clk or negedge i_reset_n) begin
        if (!i_reset_n) begin
            r_ptr   <= 0;
            r_valid <= 1'b0;
        end else if (i_soft_reset) begin
            r_ptr   <= 0;
            r_valid <= 1'b0;
        end else begin
            // Normal senkron islem
            ...
        end
    end
```

**YANLIŞ (Kombinasyonel Asenkron Reset — YASAK):**
```verilog
    // YANLIS! dec_reset kombinasyonel/senkron bir sinyaldir;
    // async reset agina baglamak glitch uretir ve STA/DRC bozar!
    wire w_reset_n = S_AXI_ARESETN && !dec_reset;
    always @(posedge i_clk or negedge w_reset_n) ... // <-- YASAK!
```

---

### 3.4. Şablon 4 — `OPT_LOWPOWER` Dönüşüm Kuralı

Mevcut ZipCPU kökenli dosyalarda (`easyaxil.v`, `axilgen.py`, `axilgpio.v`, `skidbuffer.v`, `addrdecode.v`) şu kalıp bulunur:
```verilog
    // ESKI (Senkron):
    always @(posedge S_AXI_ACLK)
    if (OPT_LOWPOWER && !S_AXI_ARESETN)
        axil_read_data <= 0;
    else if (!S_AXI_RVALID || S_AXI_RREADY)
        ...
```

Bu kalıp doğrudan `always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)` içine **taşınamaz** (asenkron `if` dalında `&&` yasaktır). İki geçerli dönüşüm vardır:

* **Seçenek A — Saf Datapath / Çıkış Veri Register'ı (Önerilen, ör. `skidbuffer.r_data`, `addrdecode.o_addr/o_data`):**
  `r_valid` / `S_AXI_RVALID` zaten asenkron sıfırlandığı için geçersizken okunmaz; veri register'ı resetsiz datapath olarak kalır ve `OPT_LOWPOWER` yalnızca normal saat kenarında (`!o_valid || i_ready`) sıfırlama yapar:
  ```verilog
  always @(posedge i_clk) begin
      if (OPT_LOWPOWER && (!o_valid || i_ready))
          r_data <= 0;
      else if ((!OPT_LOWPOWER || !OPT_OUTREG || i_valid) && o_ready)
          r_data <= i_data;
  end
  ```
* **Seçenek B — Çıkış Veri Bus'ı Reset Anında 0 Olması Gerekiyorsa (ör. `axil_read_data`):**
  Parametre koşulu kaldırılır, register her zaman temiz şekilde asenkron sıfırlanır (AXI-Lite 32-bit okuma çıkışı küçük alan maliyetlidir ve deterministiktir):
  ```verilog
  always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
      if (!S_AXI_ARESETN) begin
          axil_read_data <= 0;
      end else if (!S_AXI_RVALID || S_AXI_RREADY) begin
          ...
          if (OPT_LOWPOWER && !axil_read_ready)
              axil_read_data <= 0;
      end
  end
  ```

---

### 3.5. Şablon 5 — RAM / FIFO Bellek Dizileri (`ufifo.v`, `cmd_seq` IMEM)

* Bellek dizisi (`reg [BW-1:0] mem [0:DEPTH-1]`) **ASLA resetlenmez** (aksi hâlde Microchip LSRAM / Intel M20K / Xilinx BRAM çıkarımı bozulur ve binlerce FF harcanır).
* Sadece `wr_addr`, `rd_addr`, `r_fill`, `will_overflow`, `will_underflow`, `osrc` gibi kontrol/işaretçi register'ları asenkron active-low resetlenir (ve varsa FIFO temizleme `i_soft_reset` senkron `else if` dalında yapılır).

```verilog
    // Bellek yazma — RESET YOK (LSRAM / M20K / BRAM cikarimi korunur)
    always @(posedge i_clk) begin
        if (w_write)
            fifo[wr_addr] <= i_data;
    end

    // Isaretciler — Hard reset asenkron active-low, soft reset senkron
    always @(posedge i_clk or negedge i_reset_n) begin
        if (!i_reset_n) begin
            wr_addr <= 0;
        end else if (i_soft_reset) begin
            wr_addr <= 0;
        end else if (w_write) begin
            wr_addr <= wr_addr + 1'b1;
        end
    end
```

---

### 3.6. Şablon 6 — 2-FF CDC / RO Giriş Synchronizer'ları (`axilgen.py`, `axilgpio.v`)

* Asenkron girişi örnekleyen 2-FF zincirine (`s1_*`, `s2_*`, `q_gpio`, `qq_gpio`) sentez koruması attribute'u ve asenkron active-low reset eklenir (özellikle kenar/değişim algılayan `axilgpio.v`'de power-up sonrası sahte kesme oluşmaması için `last_gpio`, `toggled`, `r_int` mutlaka resetlenir):
```verilog
    (* ASYNC_REG = "TRUE",
       syn_preserve = 1,
       altera_attribute = "-name SYNCHRONIZER_IDENTIFICATION FORCED_IF_ASYNCHRONOUS; -name PRESERVE_REGISTER ON" *)
    reg [W-1:0] s1_sig, s2_sig;

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            s1_sig <= {W{1'b0}};
            s2_sig <= {W{1'b0}};
        end else begin
            s1_sig <= i_sig;
            s2_sig <= s1_sig;
        end
    end
```

---

### 3.7. Şablon 7 — Sıfırdan Farklı Reset Değerleri (`DEFAULT_OUTPUT`, `INITIAL_SETUP`, RW `reset_value`)

Microchip SLE (`ADn` statik konfigürasyonu), Intel ALM (not-gate pushback / preset) ve Xilinx (`FDPE`) sabit asenkron `1` reset değerlerini doğal destekler. Reset değeri **derleme zamanında sabit (compile-time constant / parameter)** olmalıdır; dinamik sinyal asla asenkron reset değeri olarak atanamaz:

```verilog
    // DOGRU: Parametre / sabit deger
    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN)
            r_gpio <= DEFAULT_OUTPUT;
        else if (axil_write_ready)
            ...
    end

    // YANLIS: Dinamik sinyal ile asenkron yukleme (Microchip/Intel/Xilinx'te yasak)
    // if (!S_AXI_ARESETN) r_gpio <= i_init_val;  // <-- YASAK!
```

---

## 4. Normatif VHDL Şablonları (Doğrudan `.vhd` Kütüphane Blokları İçin)

Repoda doğrudan VHDL (`.vhd`) olarak yazılan veya tutulacak kütüphane blokları (ve ilerideki Verilog → VHDL çevirileri), Bölüm 1–3'teki Verilog kurallarıyla **%100 aynı donanım mimarisini** uygular.

### VHDL'e Özel Zorunlu Ek Kurallar
* **Kütüphaneler:** Yalnızca `ieee.std_logic_1164.all` ve `ieee.numeric_std.all` kullanılır (`std_logic_arith` / `std_logic_unsigned` kullanılmaz).
* **Hassasiyet Listesi:** HDL Designer, Libero/Synplify Pro, Quartus ve GHDL (VHDL-93/2008) tam uyumluluğu için `process(all)` yerine **açık hassasiyet listesi** (`process(i_clk, i_reset_n)` ve `process(i_clk)`) yazılır.
* **Başlangıç Değeri (`:=`) Yasağı:** `signal r_valid : std_logic := '0';` ifadesi Microchip Flash FPGA sentezinde yok sayılır; sentezlenebilir kontrol sinyallerinde ilk değere güvenilmez, her zaman `if i_reset_n = '0'` dalında atanır.
* **32-bit Generic Kuralı (HDL Designer / VHDL):** VHDL `integer` 32-bit işaretli (`-2^31 .. 2^31-1`) olduğu için 32-bit adres/maske/varsayılan reset değeri generic'leri `std_logic_vector` olarak tanımlanır (ve `_pk` üst bloklar parametresiz kalır).

---

### 4.1. VHDL Şablon 1 — `reset_bridge` (`.vhd`)

```vhdl
library ieee;
use ieee.std_logic_1164.all;

entity reset_bridge is
    generic (
        SYNC_STAGES : integer := 3  -- >= 2; yuksek MTBF ve c-cycle guvenligi icin 3
    );
    port (
        i_clk        : in  std_logic;
        i_arst_n     : in  std_logic; -- Asenkron active-low kaynak reset
        o_rst_sync_n : out std_logic  -- Senkron deassert edilmis active-low cikis
    );
end entity reset_bridge;

architecture rtl of reset_bridge is
    signal r_sync : std_logic_vector(SYNC_STAGES - 1 downto 0);

    -- Vivado (ASYNC_REG), Synplify/Libero (syn_preserve), Quartus (altera_attribute)
    attribute ASYNC_REG        : string;
    attribute syn_preserve     : boolean;
    attribute altera_attribute : string;

    attribute ASYNC_REG of r_sync        : signal is "TRUE";
    attribute syn_preserve of r_sync     : signal is true;
    attribute altera_attribute of r_sync : signal is
        "-name SYNCHRONIZER_IDENTIFICATION FORCED_IF_ASYNCHRONOUS; " &
        "-name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";
begin
    p_sync : process(i_clk, i_arst_n)
    begin
        if i_arst_n = '0' then
            r_sync <= (others => '0');
        elsif rising_edge(i_clk) then
            r_sync <= r_sync(SYNC_STAGES - 2 downto 0) & '1';
        end if;
    end process p_sync;

    o_rst_sync_n <= r_sync(SYNC_STAGES - 1);
end architecture rtl;
```

---

### 4.2. VHDL Şablon 2 — Kontrol Yolu ve Veri Yolu Ayrımı (Ayrı `process` Blokları)

```vhdl
    -- 1) CONTROL PATH: Asenkron active-low reset (her zaman ilk if dali)
    p_ctrl : process(S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            r_valid <= '0';
            r_state <= ST_IDLE;
            r_ctrl  <= DEFAULT_CTRL; -- generic / constant (dinamik sinyal YASAK)
        elsif rising_edge(S_AXI_ACLK) then
            if i_en = '1' then
                r_valid <= i_valid;
                r_state <= next_state;
                r_ctrl  <= next_ctrl;
            end if;
        end if;
    end process p_ctrl;

    -- 2) DATA PATH: Reset YOK (ayri process — kismi reset YASAK)
    p_data : process(S_AXI_ACLK)
    begin
        if rising_edge(S_AXI_ACLK) then
            if i_en = '1' then
                r_data <= i_data;
            end if;
        end if;
    end process p_data;
```

---

### 4.3. VHDL Şablon 3 — Hard Reset (Asenkron) + Soft Reset (Senkron)

```vhdl
    -- DOGRU: Hard reset asenkron active-low, soft reset senkron active-high
    p_fsm : process(i_clk, i_reset_n)
    begin
        if i_reset_n = '0' then
            r_ptr   <= (others => '0');
            r_valid <= '0';
        elsif rising_edge(i_clk) then
            if i_soft_reset = '1' then
                r_ptr   <= (others => '0');
                r_valid <= '0';
            else
                -- Normal senkron islem
            end if;
        end if;
    end process p_fsm;

    -- YANLIS (YASAK):
    --   w_reset_n <= i_reset_n and (not i_soft_reset);
    --   process(i_clk, w_reset_n) ...  -- Glitch uretir!
```

---

### 4.4. VHDL Şablon 4 — RAM / FIFO Dizileri ve 2-FF Giriş Synchronizer'ı

```vhdl
    -- RAM / FIFO bellek dizisi: RESET YOK (LSRAM / M20K / BRAM cikarimi korunur)
    p_ram : process(i_clk)
    begin
        if rising_edge(i_clk) then
            if w_write = '1' then
                ram_mem(to_integer(wr_addr)) <= i_data;
            end if;
            r_rdata <= ram_mem(to_integer(rd_addr));
        end if;
    end process p_ram;

    -- 2-FF CDC / RO Synchronizer: koruma attribute'u + asenkron active-low reset
    -- (signal s1_sig, s2_sig uzerine ASYNC_REG, syn_preserve, altera_attribute eklenir)
    p_cdc : process(S_AXI_ACLK, S_AXI_ARESETN)
    begin
        if S_AXI_ARESETN = '0' then
            s1_sig <= (others => '0');
            s2_sig <= (others => '0');
        elsif rising_edge(S_AXI_ACLK) then
            s1_sig <= i_sig;
            s2_sig <= s1_sig;
        end if;
    end process p_cdc;
```

---

## 5. `axil-studio` Deposu İçin Refaktör Haritası (AI Ajanı Uygulama Rehberi)

Bu standardı repoya uygularken değişiklikler aşağıdaki sırayla ve katmanlı biçimde yapılmalıdır:

### Faz 1 — Temel Çekirdek ve Reset Köprüsü (`hdl/v2005/common/`, `hdl/v2005/interconnect/`)
1. **Yeni Modül:** `hdl/v2005/common/reset_bridge.v` (ve VHDL kütüphane blokları için gerekiyorsa `reset_bridge.vhd`) eklenir (Şablon 3.1 / 4.1; `localparam` yok).
2. **`hdl/v2005/common/skidbuffer.v`:**
   * Port: `i_reset` (active-high) → `i_reset_n` (active-low).
   * `r_valid`, `r_out_valid` → `always @(posedge i_clk or negedge i_reset_n)` + `if (!i_reset_n)`.
   * `r_data`, `o_data` → `OPT_LOWPOWER` Şablon 3.4'e göre düzeltilir (asenkron `if` içinde `&&` kalmaz).
   * `OPT_INITIAL` / `initial` blokları `` `ifdef FORMAL `` dışındaki sentez yolundan arındırılır.
3. **`hdl/v2005/interconnect/addrdecode.v` & `axilxbar.v`:**
   * `addrdecode`: `i_reset` → `i_reset_n`; `o_valid`, `o_decode` asenkron active-low reset; `o_addr`/`o_data` Şablon 3.4.
   * `axilxbar`: `S_AXI_ARESETN` doğrudan `skidbuffer` ve `addrdecode`'un `.i_reset_n(S_AXI_ARESETN)` portuna bağlanır (`.i_reset(!S_AXI_ARESETN)` kaldırılır); dahili kontrol register'ları `always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)` yapılır.

### Faz 2 — UART, Hexbus ve Yerleşik IP'ler (`hdl/v2005/wbuart32/`, `hdl/v2005/hexbus/`, `ips/`)
4. **`hdl/v2005/wbuart32/` (`rxuartlite.v`, `txuartlite.v`, `rxuart.v`, `ufifo.v`):**
   * Hard reset portu: `i_reset_n` (active-low, asenkron).
   * `rxuart.v` ve `ufifo.v` için ayrıca senkron `i_soft_reset` (active-high) portu eklenir (veya `axiluart_v2` içindeki `rx_uart_reset`/`rx_break` senkron olarak geçirilir).
   * `ufifo.v` bellek dizisi **resetsiz** kalır; yalnızca işaretçi/doluluk register'ları asenkron active-low resetlenir.
5. **`hdl/v2005/hexbus/` (`hexbus_axil_top.v`, `hbdechex.v`, `hbpack.v`, `hbauto.v`, `hbexecaxi.v`, `hbints.v`, `hbidle.v`, `hbdeword.v`, `hbgenhex.v`, `hbnewline.v`, `hbaxil.v`, ...):**
   * `hexbus_axil_top.v` içindeki **`wire w_reset = dec_reset || ext_reset;` KALDIRILIR!**
   * `S_AXI_ARESETN` tüm alt blokların `i_reset_n` (hard async active-low) portuna doğrudan verilir.
   * `dec_reset` (hexbus `'T'` komutu) yalnızca ilgili protokol bloklarının **`i_soft_reset`** (senkron active-high) portuna bağlanır.
   * `hbdechex.v` (şu an reset portu yok!) için de `i_reset_n` eklenerek Microchip Flash FPGA power-up'ta belirsiz durum riski ortadan kaldırılır.
6. **`ips/axiluart_phy/hdl/` (`axiluart_v2.v`, `txuart_v2.v`, `uart_phy_adapter.v`, `axiluart_phy.v`, `axiluart_phy_pk.v`):**
   * `wire i_reset = !S_AXI_ARESETN;` kaldırılır; `S_AXI_ARESETN` doğrudan kullanılır.
   * `rxuart`, `txuart_v2`, `rxfifo`, `txfifo` bağlantılarındaki `(!S_AXI_ARESETN) || rx_uart_reset` gibi birleşik ifadeler ayrılır: `.i_reset_n(S_AXI_ARESETN)` + `.i_soft_reset(rx_uart_reset | rx_break)`.
   * Tüm kontrol/durum register'ları (`uart_setup`, `pend_perr`, `pend_ferr`, `r_rx_ovfl`, `rx_uart_reset`, `tx_uart_reset`, `r_tx_break`, `r_preread`, AXI handshake) `always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)` ile resetlenir.
7. **`ips/axilgpio/hdl/` (`axilgpio.v`, `axilgpio_a32.v`, `axilgpio_axi4.v`, `axilgpio_pk.v`):**
   * `wire i_reset = !S_AXI_ARESETN;` kaldırılır.
   * `r_gpio` (`DEFAULT_OUTPUT`), `r_int`, `r_mask`, `toggled`, `q_gpio`, `qq_gpio`, `last_gpio` ve AXI handshake register'ları `always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)` yapılır.
   * `axil_read_data` Şablon 3.4'e göre düzenlenir.

### Faz 3 — Komut Sıralayıcı (`hdl/cmd_seq/rtl/`)
8. **`cmd_seq.v`, `cmd_seq_core.v`, `cmd_seq_axi4.v`, `hdl/cmd_seq_pk.v`:**
   * `cmd_seq.v`: `wire rst = !S_AXI_ARESETN;` yerine `S_AXI_ARESETN` doğrudan kullanılır.
   * `cmd_seq_core.v`: `rst` (active-high) → `rst_n` (active-low asenkron); tek-cycle komut darbesi olan `reset` (`cmd_reset`) **senkron** `else if (reset)` dalında kalır!
   * IMEM / veri bellek dizileri **resetsiz** kalır; yalnızca PC, FSM, `busy`, `done`, `tmo`, `cnt`, `sum` vb. kontrol/durum register'ları asenkron active-low resetlenir.

### Faz 4 — Şablonlar ve Python HDL Üreticileri (`hdl/easyaxil.v`, `axil_studio/core/`, `generators/`)
9. **`hdl/easyaxil.v`:**
   * `wire i_reset = !S_AXI_ARESETN;` kaldırılır.
   * Tüm kontrol/register blokları `always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)` + `if (!S_AXI_ARESETN)` olur.
   * `skidbuffer` çağrıları `.i_reset_n(S_AXI_ARESETN)` olur.
   * `OPT_LOWPOWER && !S_AXI_ARESETN` Şablon 3.4'e göre düzeltilir.
10. **`axil_studio/core/axilgen.py`:**
    * Üretilen `RW`, `PULSE`, `W1C`, `RO (sync)`, `wr/rd strobe` ve `axil_read_data` blokları Şablon 3.2, 3.4, 3.6'ya uygun olarak `always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)` ile üretilir; sentez yolundaki `initial` satırları kaldırılır.
11. **`axil_studio/core/xbargen.py` ve `generators/`:**
    * `ARESETN` / `S_AXI_ARESETN` bağlantıları doğrulanır (zaten active-low); gerekirse top-level şablonlarına `reset_bridge` opsiyonu/notu eklenir.
12. **`_pk` Sarmalayıcıları, Örnekler ve Golden/Testler:**
    * `hdl/v2005/example/system_top.v`, `tb_system.v`, `examples/*/sim/*`, `ips/*/tests/tb/*`, `hdl/cmd_seq/verif/*`: Simülasyon başlangıcında `initial` bloklarına güvenmeden geçerli bir active-low reset darbesi (`S_AXI_ARESETN = 0` → en az 2–4 clock → `S_AXI_ARESETN = 1`) uygulandığı doğrulanır.
    * `tests/golden/*` dosyaları `axilgen.py` çıktısına göre yeniden üretilir ve `pytest` ile doğrulanır.

---

## 6. AI Ajanları İçin Zorunlu Doğrulama Kontrol Listesi

Refaktör tamamlandığında aşağıdaki **tüm** kontrollerin sıfır hata ile geçmesi gerekir:

```bash
# 1) localparam kalmadigini dogrula (Verilog)
python3 hdl/v2005/no_localparam.py --check \
  $(find hdl/v2005 ips/axilgpio/hdl ips/axiluart_phy/hdl -name '*.v' ! -name 'tb_*')

# 2) Saf Verilog-2001 ve Verilog-2005 derleme + simülasyon testleri
pytest -q

# 3) Yasakli desen taramalari (sentezlenebilir RTL dosyalarinda 0 eslesme olmali):
# 3a) Verilog: Asenkron reset listesinde posedge (active-high) kalmamali
rg -n "always\s*@\s*\([^)]*posedge\s+.*(rst|reset)" hdl/ ips/

# 3b) Verilog: Asenkron reset blogunda '&&' veya '||' ile bilesik kosul kalmamali
rg -n -A1 "negedge\s+\w+" hdl/ ips/ | rg "(&&|\|\|)"

# 3c) Verilog: Kombinasyonel soft+hard reset birlestirmesi kalmamali
rg -n "w_reset\s*=|ext_reset|i_reset\s*=\s*!S_AXI_ARESETN" hdl/v2005/ ips/ hdl/easyaxil.v hdl/cmd_seq/rtl/

# 3d) Verilog: SystemVerilog anahtar kelimeleri sizmamali
rg -n "\b(always_ff|always_comb|logic)\b" hdl/ ips/

# 3e) VHDL (.vhd dosyalari varsa): Asenkron reset active-high ('1') veya bilesik kosul olmamali
rg -n -i "if\s+\w*(rst|reset)\w*\s*=\s*'1'\s+then" --glob '*.vhd' hdl/ ips/
```

Ek manuel / inceleme kontrolleri:
* [ ] Formal bloklar (`` `ifdef FORMAL ``) kırılmadı; simülasyon ve formal `initial` ayrımı temiz.
* [ ] Hiçbir RAM/FIFO dizisine (`mem[...]`, `fifo[...]`, VHDL RAM `array`) reset eklenmedi.
* [ ] Hiçbir asenkron reset bloğunda (`always @(posedge clk or negedge ...)` / `process(clk, ...)`) kısmi (partial) reset bırakılmadı.
* [ ] VHDL kütüphane blokları açık hassasiyet listesi (`process(clk, i_reset_n)`), `ieee.numeric_std` kullanıyor ve `signal ... :=` ilk değerine dayanmıyor.
* [ ] Tüm `_pk` dosyaları parametresiz kalmaya devam ediyor (`test_hdl_designer_blocks_have_no_generics`).
* [ ] Tüm testbench'lerde reset sinyali başlangıçta `'0'`/`1'b0` (asserted) başlayıp clock kenarıyla senkron `'1'`/`1'b1`'e bırakılıyor ve `X`/`U` sızıntısı olmuyor.

---

## 7. Resmi Referanslar

1. **Microchip Technology:** *PolarFire Family Power-Up and Resets User Guide* — Section 4.3 *User Reset Generation Scheme* (`CORERESET_PF`, fabric FF belirsiz power-up durumu, PLL lock uyarısı).
2. **Microchip Technology:** *PolarFire Family Fabric User Guide (UG0680)* — Section 1.1 *Logic Element* (`SLE` `ALn`/`SLn` active-low), Section 2.1 *LSRAM* (`ARST_N`/`SRST_N`).
3. **Microchip Technology:** *PolarFire / SmartFusion2 / IGLOO2 / RTG4 Macro Library User Guides* & *AC463: RTG4 Radiation Mitigated Clock and Reset Network Usage* (`ALn > EN > SLn` önceliği).
4. **Intel / Altera:** *Quartus Prime Pro Edition User Guide: Design Recommendations (v25.1)* — Section 2.5.2 *Secondary Register Control Signals* (`clrn > ena > sclr > sload > data`), Section 3.3.1.3 *Use Synchronized Asynchronous Reset*.
5. **Intel / Altera:** *Hyperflex Architecture High-Performance Design Handbook (v25.1.1)* — Section 3.2 *Hyper-Retiming*, 3.2.1 *Reset Strategies*, 3.2.7 *Initial Conditions and Hyper-Registers*.
6. **Intel / Altera:** *MAX 10 FPGA Device Architecture* & *MAX V Device Handbook* — LAB-wide `aclr`/`CLRN` ve `sclr` kontrol sinyalleri.
7. **AMD / Xilinx:** *UltraFast Design Methodology Guide for FPGAs and SoCs (UG949, v2026.2)* — *Control Signals and Control Sets*, *When and Where to Use a Reset*, *Synchronous Reset vs. Asynchronous Reset*, *Reset and Clock Enable Precedence* (`Set/Reset > CE`).
8. **AMD / Xilinx:** *WP272: Get Smart About Reset: Think Local, Not Global* & *WP275: Get your Priorities Right*.
