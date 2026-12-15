# axiluart_phy otonom loopback self-test (cmd_seq, PC gerekmez)

`uart_selftest.s`, komut sıralayıcının (cmd_seq) kendi bus'ındaki bir ya da iki axiluart_phy'yi
bilgisayardan bağımsız test eder. Sonuç sıralayıcının D-mem'inde kalır; PC yalnızca sonradan okur
(ya da hiç bağlanmaz). Program 512 komutluk I-mem'e sığar.

## Bağlantı
Programın başındaki `.equ` satırları:

| Ayar | Anlamı |
|---|---|
| `UA`, `UB` | Gönderen ve alan UART'ın adresi (sıralayıcının gördüğü). Tek UART için `UB = UA` |
| `CTRL_A`, `CTRL_B` | PHY_CTRL: `0xC0` TTL / RS-232, `0xC1` RS-422, `0xC2` RS-485 4 telli, `0xCE` 2 telli echo. Tek UART'ta ikisi aynı |
| `TIMING` | PHY_TIMING (DE lead / tail, ACLK çevrimi) |
| `CLK_HZ` | ACLK; bölücüler programda hesaplanır |
| `BAUD1..BAUD5` | Test edilecek baud hızları (0 = kullanılmaz) |
| `NBYTES` | Format başına bayt |
| `PASSES` | Tur sayısı; 0 = sonsuz (soak testi) |
| `SWAP` | 1: testler bitince roller değişir (B gönderir, A alır) ve hepsi ters yönde tekrarlanır |

- **Tek UART:** TX'i RX'e bir kabloyla bağla (RS-422/485 4 telli transceiver'da A–Y, B–Z). 2 telli
  RS-485 transceiver'da `CTRL = 0xCE` (echo) ile kablo bile gerekmez: transceiver kendi bus'ını duyar.
- **İki UART:** A'nın TX'i B'nin RX'ine (ortak 2 telli bus ya da 4 telli hattın bir çifti). Bu
  bağlantıda parity ve frame hatası enjeksiyonu da çalışır (iki uçta farklı format).
- **4 tel, 2 telli + 2 telli loopback:** her UART'ın kendi 2 telli RS-485 transceiver'ı var, iki
  transceiver aynı bus'a bağlı (A–A, B–B). `CTRL_A = 0x41`, `CTRL_B = 0x80`, `SWAP = 1`:
  gönderen tarafta DE sürekli high, TX açık, RX kapalı (/RE high); alan tarafta DE low, TX kapalı, RX
  açık. Önce A gönderir, B alır; sonra roller değişir ve aynı testler B → A yönünde tekrarlanır.
  Program önce alıcının PHY_CTRL'ini yazar, sonra göndericininkini: iki sürücü bus'ta hiç çakışmaz.
  `0xC6` (otomatik DE, half duplex) da kullanılabilir, ancak POLAR testi kalır: sürücü boşta bus'ı
  bırakır, fail-safe hat ters çevrilmediği için alıcı RX_INV ile sürekli low (break) görür.

## Testler (her baud hızında)
| id | Test | Ne kontrol ediliyor |
|---|---|---|
| 1 | CAPS | A'da HAS_TX, B'de HAS_RX; FIFO derinlikleri (bir kez) |
| 2 | REG | SETUP / PHY_TIMING yaz-oku, geçersiz PHY_CTRL'nin CFG_ERR ile reddi, CFG_ERR W1C (her UART, bir kez) |
| 3 | DATA | **40 formatın hepsi** (5–8 veri biti × N/E/O/M/S parity × 1/2 stop), sözde rastgele baytlar, bayt başına parity/frame bayrakları, sonra sticky bayraklar |
| 4 | TXHOLD | TX_EN = 0 iken kuyruktaki baytlar hatta çıkmaz, TX FIFO dolu görünür |
| 5 | BURST | Dolu TX FIFO (derinlik − 1 bayt) boşluksuz gönderilir, hepsi doğru alınır |
| 6 | TXRST | TXREG bit 12 TX FIFO'yu gönderilmeden boşaltır |
| 7 | BREAK | TXREG bit 9 hattı low tutar: alıcı BREAK görür, bırakılınca toparlanır |
| 8 | OVFL | RX FIFO'dan fazla bayt: sticky OVFL; RX reset FIFO'yu ve bayrağı temizler |
| 9 | RXEN | RX_EN = 0 hattı yok sayar, RX_EN = 1 yeniden alır |
| 10 | POLAR | TX_INV + RX_INV birlikte: veri doğru |
| 11 | HALF | (tek UART) half duplex: kendi baytı bastırılır; ECHO ile alınır |
| 12 | DRIVE | Gönderirken PHY_STATUS.DRIVING, boşta tekrar low |
| 13 | DEPIN | (HAS_DE) DE_MODE high / low PHY_STATUS.DE'yi sürer |
| 14 | PERR | (iki UART) A 8E1 gönderir, B 8O1 bekler: her bayt işaretli, sticky PERR, W1C |
| 15 | FERR | (iki UART) A 8N1 0x00 gönderir, B 5N1 bekler: frame hatası, sticky FERR |

Test bitince iki UART'ın SETUP / PHY_CTRL / PHY_TIMING'i eski değerlerine döner.

## Sonuç (D-mem; Debug Bridge → sıralayıcı → D-mem penceresi)
| Adres | Anlamı |
|---|---|
| D[0] | 0 çalışıyor, **1 GEÇTİ**, **2 KALDI** |
| D[1] / D[2] / D[3] | geçen / kalan / atlanan kontrol sayısı |
| D[4..7] | ilk hata: test id, o anki SETUP, beklenen, okunan |
| D[8] | şu an çalışan test |
| D[11] | çalışan yön: 0 A → B, 1 B → A |
| D[32] | ilk hatanın yönü: 0 A → B, 1 B → A |
| D[9] | tamamlanan tur |
| D[16 + id] | her testin hata sayısı |

Program `END` ile biter (STATUS.DONE) ve `IRQ` verir.

## Yükleme
Debug Bridge → sıralayıcıya çift tık → Program sekmesine `uart_selftest.s` → `.equ`'ları ayarla →
*Assemble* → *Load* → *Run*. Sıralayıcının altındaki UART'ı arayüzden aynı anda kullanma.

## Simülasyon
`sim/run_selftest.py` programı gerçek RTL'de (cmd_seq + iki axiluart_phy) altı bağlantıyla çalıştırır:
tek UART loopback, iki UART ve ortak bus'ta iki 2 telli transceiver (geçmeli); kopuk hat, ters hat ve
B'nin transceiver'ı bus'ı süremiyor (kalmalı; sonuncusunda ilk hata B → A yönünde DATA olmalı). Bus
modelinde transceiver yalnızca DE high iken sürer, /RE low iken okur; sürülmeyen bus 1 okunur.
Simülasyonda iki hızlı baud (50 MHz'de bölücü 16 ve 23) ve format başına 4 bayt kullanılır; tek
UART'ta 479, iki UART'ta 488, 2 telli + 2 telli bus'ta iki yönde 976 kontrol geçer.

## RTL simülasyonundan öğrenilenler
- TX FIFO'nun bir yeri hiç dolmaz: `LGFLEN = 4` ile 15 bayt tutar, boşken FIFO register'ı 15 boş
  yer gösterir. Dolu FIFO testi bu yüzden derinlik − 1 bayt yazar.
