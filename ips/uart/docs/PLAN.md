# uart IP — yol haritası

Bu dosya, konuşulup kararlaştırılan ama henüz yapılmamış işleri tutar. Bütün IP'lerin VHDL'e ve yeni
reset mimarisine geçişi `docs/ROADMAP_VHDL.md` içinde; bu dosya UART'a özgü kısmı tutar. Sırayla:
1. Verilog → VHDL-93 dönüşümü (önce bu yapılır)
2. Bloklu (çok kanallı / çok portlu) UART

early-alpha boyunca geriye dönük uyumluluk aranmaz: eski projeler ve eski register adresleri için
dönüşüm kodu yazılmaz.

## 1. Verilog → VHDL-93 — yapıldı (0.1.88)

Durum: bütün modüller `ips/uart/vhdl/` altında; ispat `vhdl/verif/equiv.py` ve `tests/test_uart_vhdl.py`.
Kalan: aşağıdaki **Sonra** maddesi.

**Hedef:** uart IP'sinin bütün Verilog dosyaları okunabilir VHDL-93'e çevrilir.

| Verilog | Kaynak |
|---|---|
| `ips/uart/hdl/axiluart_phy.v`, `ips/uart/hdl/uart_phy_adapter.v` | AXIL Studio |
| `ips/uart/hdl/axiluart_v2.v`, `ips/uart/hdl/txuart_v2.v` | ZipCPU wbuart32, yamalı |
| `hdl/v2005/wbuart32/rxuart.v`, `hdl/v2005/wbuart32/ufifo.v` | ZipCPU wbuart32 |
| `hdl/v2005/common/skidbuffer.v` | ZipCPU |

**Kurallar**
- Çalışma farkı olmaz: her saat çevriminde aynı çıkışlar.
- LUT ve FF tüketimi Verilog'unkiyle aynı kalır (aynı sentez aracında karşılaştırılır).
- VHDL-93: `process(all)`, çıkış portunu okumak, koşullu atama içinde process gibi 2008
  özellikleri yok.
- Okunabilir: kaynaktaki yorumlar ve yapı korunur; GPL-3.0 lisans başlıkları ve ZipCPU telif
  satırları aynen kalır (türev çalışma).
- ZipCPU dosyalarındaki `ifdef FORMAL` bölümleri (ZipCPU'nun kendi formal özellikleri) VHDL'e
  çevrilmez; Verilog asıllar referans olarak durur.

**Birebir aynı olduğunun kanıtı**
1. **Formal eşdeğerlik (asıl kanıt):** Yosys + GHDL eklentisi. Her modül için Verilog ve VHDL
   aynı parametrelerle sentezlenir, bir miter devresi kurulur ve "aynı girişler, aynı reset
   durumu → her çevrimde aynı çıkışlar" k-induction ile ispatlanır. Modül modül, sonra üst modül
   (`axiluart_phy`) bütün halinde.
2. **Parametre matrisi:** ispat birden çok parametre setiyle tekrarlanır (FIFO derinliği,
   HAS_TX / HAS_RX / HAS_DE / HAS_RE / HAS_FLOW, varsayılan SETUP / CTRL / TIMING).
3. **Simülasyon:** mevcut testbench'ler (40 format loopback, parity, PHY) VHDL ile de geçer
   (GHDL); aynı rastgele uyaran Verilog'a ve VHDL'e verilip çıkış izleri çevrim çevrim
   karşılaştırılır.
4. **Kaynak karşılaştırması:** Yosys `synth_xilinx` ile LUT / FF / CARRY / LUTRAM sayıları iki
   dil için yan yana; fark testte sınırlanır.
5. Hepsi `tests/` altında pytest olarak kalır: VHDL'e dokunan her değişiklik yeniden ispatlanır.

**Sonra:** IP'nin kütüphane kaynakları ve generator'ın yazdığı örnek sarmalayıcı (`_pk`) VHDL'e
geçer; arayüz, doğrulama, self-test ve sequencer örnekleri VHDL RTL ile de çalıştırılır.

## 2. Bloklu UART

**Fikir:** UART tek parça IP yerine bloklardan kurulur; tek AXI arayüzünün arkasına istenen
sayıda kanal ve port bağlanır, register haritası buna göre üretilir.

**Bloklar (sabit, bir kez doğrulanır)**

| Blok | İçerik |
|---|---|
| TX kanal | verici + TX FIFO |
| RX kanal | alıcı + RX FIFO + hata bayrakları |
| Hat (PHY) | DE / RE zamanlaması, half duplex, echo, polarite |
| Port seçici | kanalı N pin grubundan birine bağlar; seçili olmayan portta TX boşta, DE low, /RE high |

**HDL parametrik:** bloklar ve onları bağlayan üst modül `generate` ile parametrik
(`N_CH`, `N_PORT`, kanal başına TX / RX var mı, FIFO derinliği, isteğe bağlı ortak baud bölücü).
Generator kod yazmaz, bugünkü gibi parametre değerlerini hesaplar. Tek istisna AXI register
bloğu: kanal sayısına göre değişen haritayı AXIL Studio üretir.

**Düzenler**

| C (kanal) | P (port) | Anlamı |
|---|---|---|
| 1 | 1 | bugünkü UART |
| 1 | 4 | tek kanal, 4 port; aynı anda biri çalışır |
| 4 | 4 | 4 bağımsız kanal, hepsi aynı anda |
| 2 | 6 | 2 kanal, 6 porttan istenene yönlenir (kanal başına `PORT_SEL`) |

**Register haritası**
```
0x000  CAPS      kanal sayısı, port sayısı, FIFO derinliği (salt okunur)
0x020  kanal 0:  SETUP FIFO RXREG TXREG PHY_CTRL PHY_TIMING PHY_STATUS PORT_SEL
0x040  kanal 1:  aynı düzen (32 baytlık adımlar)
...
```
C header kanal adlarıyla üretilir (`UART1_CH2_SETUP`).

**Kaynak tahmini** (Yosys, Xilinx 7-serisi, FIFO 16): bugünkü IP ~640 LUT / ~490 FF; çıplak
alıcı ~46 LUT, çıplak verici ~29 LUT.

| Düzen | Tahmini LUT |
|---|---|
| 4 ayrı UART IP'si | ~2560 + interconnect'te 4 port |
| C = 4, P = 4 | ~350 ortak + 4 × ~150 ≈ ~950, interconnect'te tek port |
| C = 1, P = 4 | ~650 |

**Doğrulama**
1. Bloklar tek tek: mevcut testbench'ler TX, RX ve PHY bloklarına uygulanır.
2. Eşdeğerlik: C = 1, P = 1 düzeninin bugünkü IP ile aynı mantık olduğu Yosys ile ispatlanır
   (register adresleri hariç).
3. Konfigürasyon matrisi: 1×1, 1×4, 4×4, 2×6 RTL'de, portlar loopback'li testbench ile; her kanal
   her portta AXI üzerinden.
4. Formal: port seçicide aynı anda en fazla bir port sürer, seçili olmayan portta DE kalkmaz,
   geçiş bayt ortasında olmaz.
5. Kartta: self-test CAPS'i okuyup bütün kanal ve portları gezer.

**Sıra**
1. Mevcut IP'yi bloklara ayır; C = 1, P = 1 eşdeğerliğini ispatla.
2. Generator'a kanal / port ayarları, register haritası üretimi, simülasyon matrisi, formal kontrol.
3. Arayüzde kanal seçici, self-test'in çok kanallı hali. Generator penceresi ve arayüz
   değişiklikleri önce ekran görüntüsüyle onaya sunulur.
