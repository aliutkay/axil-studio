# IP arayüzleri

Bir **IP arayüzü**, tek bir IP türü için yazılmış ayrı bir uygulamadır (ör. axiluart_phy için hat ayarları,
terminal ve donanım doğrulaması). AXIL Studio'nun içinde çalışmaz: UART-to-AXI Debug Bridge onu ayrı bir süreç
olarak başlatır, arayüz de Debug Bridge'e bilgisayarın içindeki yerel bir servis üzerinden bağlanır. Kart erişimi
her zaman Debug Bridge'in bağlantısından ve istek kuyruğundan geçer; arayüz seri portu kendisi açmaz ve
AXIL Studio olmadan çalışmaz.

| Klasör | İçerik |
|---|---|
| `sdk/axil_client.py` | Python istemcisi (tek dosya, yalnızca standart kütüphane) |
| `../ips/axiluart_phy/interface/` | axiluart_phy'nin UART arayüzü (AXIL Studio ile gelen IP paketinde; `ips/` de aranır) |
| `cmd_seq/` | Komut sıralayıcı alt sistemlerin arayüzü: blok (Scratch tarzı) editörü, program editörü ve assembler, yükleme, çalıştırma, D-mem |

## Bir IP'yi arayüzüne bağlamak

IP'nin register haritası arayüzün **kimliğini** taşır: Register Map Editor → IP paneli → *IP arayüzü*
(`IPBlock.panel`, regspec'te `"panel"`). Kimlik projede ve IP kütüphanesinde IP ile birlikte saklanır; arayüzün
dosya yolu hiçbir yerde yazmaz.

## Arayüzün tanıtım dosyası (`axil-interface.json`)

Arayüz uygulamasının klasöründe bulunur:

```json
{
  "format": "axil-interface",
  "protocol": 1,
  "id": "axiluart_phy",
  "version": "1.0.0",
  "title": {"en": "UART interface", "tr": "UART arayüzü"},
  "desc": {"en": "...", "tr": "..."},
  "command": ["{python}", "uart_ui.py"]
}
```

- `command`: başlatılacak program ve argümanları; manifest'in klasöründe çalıştırılır. `{python}` AXIL Studio'yu
  çalıştıran Python'dur (başka bir Python ya da derlenmiş bir program da olabilir); `{folder}` manifest'in klasörü.
  Klasörde bulunan göreli dosya adları tam yola çevrilir.
- `title` / `desc`: düz metin ya da dil kodlarına göre sözlük.
- `protocol`: arayüzün konuştuğu servis protokolü; AXIL Studio farklı bir sürümü açmaz.

## Arayüz nerede aranır

Aynı kimlik birden çok yerde bulunursa ilk bulunan kullanılır:

1. **IP arayüzü klasörleri** (Debug Bridge → *Debug* menüsü → *IP arayüzü klasörleri…*): kullanıcının eklediği
   klasörler; geliştirilen bir sürüm böylece öne geçer.
2. Açık **IP kütüphanelerinin klasörleri**: kütüphane ile arayüzü aynı klasörde dağıtılırsa ayar gerekmez.
3. AXIL Studio'nun `interfaces/` klasörü.

Her klasör iki alt seviyeye kadar taranır. Bulunamayan bir arayüz için Debug Bridge aranan kimliği yazar ve klasör
ayarlarını açmayı önerir.

## Başlatma

Debug Bridge'de arayüzü olan IP seçilince register panelinde arayüzün düğmesi çıkar (IP'ye çift tık ya da sağ tık
da açar). Arayüz zaten çalışıyorsa yenisi başlatılmaz, penceresi öne getirilir (`raise` olayı). AXIL Studio
başlatırken ortam değişkenlerini verir:

| Değişken | Anlamı |
|---|---|
| `AXIL_STUDIO_PORT` | Servisin TCP portu (yalnızca 127.0.0.1) |
| `AXIL_STUDIO_TOKEN` | Bu arayüz oturumunun anahtarı (hangi IP için açıldığını belirler) |
| `AXIL_STUDIO_LANG` | Arayüz dili (`en`, `tr`) |
| `PYTHONPATH` | Başına `interfaces/sdk` eklenir: `import axil_client` doğrudan çalışır |

Arayüzün standart hata çıktısı toplanır; sıfırdan farklı bir çıkış kodunda son satırları Debug Bridge'in trafik
günlüğüne yazılır. AXIL Studio kapanırken `closing` olayı gönderilir; kapanmayan arayüz sonlandırılır.

## Protokol (sürüm 1)

TCP üzerinden satır başına bir JSON nesnesi (UTF-8). Arayüz istek gönderir, AXIL Studio istekleri geliş sırasıyla
yanıtlar ve olayları her an gönderebilir:

```
→ {"id": 1, "op": "hello", "token": "...", "protocol": 1, "client": "..."}
← {"id": 1, "ok": true, "result": {"protocol": 1, "studio": "0.1.23", "ip": {...}, "connected": true,
                                   "port": "COM5", "lang": "tr", "theme": {"dark": false, "tokens": {...}},
                                   "settings": {...}}}
→ {"id": 2, "op": "read", "offset": 8}
← {"id": 2, "ok": true, "result": 256}
← {"event": "connection", "connected": false, "port": ""}
→ {"id": 3, "op": "write", "offset": 16, "value": 198}
← {"id": 3, "ok": false, "error": {"code": "not_connected", "message": "..."}}
```

`ip`: IP'nin adı, taban adresi (`base`, sayı), açıklaması, sürümü, `panel` kimliği ve register haritası
(`registers`: ad, offset, erişim, reset, bit alanları, değer anlamları).

| İstek | Alanlar | Sonuç |
|---|---|---|
| `hello` | `token`, `protocol` | Yukarıdaki bilgiler (ilk istek olmalı); ayrıca `features` (`scoped_lock`, `guard`, `wait`, `lock_events`) ve o anki `locks` |
| `read` | `offset` (IP tabanından) ya da `addr` (mutlak); `quiet` | Okunan 32 bit |
| `write` | `offset` / `addr`, `value`; `quiet` | — |
| `batch` | `ops`: `[{"op": "read"\|"write", "offset"\|"addr", "value"}]`; `quiet` | Okunanlar listesi (yazmalar için `null`) |
| `read_until` | `offset` / `addr`, `mask`, `value`, `max` (≤ 4096) | `(kelime & mask) == value` olan ilk kelimeye kadar okunanlar (FIFO boşaltma) |
| `read_burst` | `offset` / `addr`, `count` (≤ 0xFFFFFF), `inc` (varsayılan `true`), `quiet` (varsayılan `true`) | Tek hexbus burst'üyle (`A<adres>R<adet>`) okunan `count` kelime: ardışık adresler (`inc`) ya da aynı adres (FIFO) |
| `periodic_start` | `addrs` (1–16 mutlak adres ya da `{"offset"}`), `period` (FPGA saat çevrimi, ≥ 2) | FPGA (hbauto) adresleri kendiliğinden her `period` çevrimde okur; değerler `periodic` olayıyla gelir. Önce kapsamsız `lock` (tüm hat) gerekir. Başka herhangi bir erişim taramayı durdurur (`periodic_stopped` olayı) |
| `periodic_stop` | — | Periyodik taramayı durdurur (`unlock` ve bağlantının kopması da durdurur) |
| `lock` | `scope` (yoksa tüm hat), `mode` (`exclusive` varsayılan / `guard`), `label`, `wait` | Kilit alır; sonuç `{"lock": id, "mode", "label", "names", "ranges"}`. Aşağıdaki "Hattı paylaşmak" bölümüne bakın |
| `unlock` | `lock` (id; yoksa bu oturumun tüm kilitleri) | Kilidi bırakır |
| `locks` | — | Şu anki tüm kilitler (`mine`: bu oturumun mu) |
| `ip` | — | Güncel IP bilgisi |
| `settings_get` / `settings_set` | `values` (JSON nesnesi; `null` anahtarı siler), isteğe bağlı `ip` | Bu IP örneği (ya da `ip` ile aynı arayüzü kullanan bir eşi) için projede saklanan değerler (ör. ACLK, 4 telli çift) |
| `peers` | — | Projede aynı arayüzü kullanan diğer IP örnekleri: ad, `base`, register haritası, kayıtlı ayarları. Register'larına mutlak adresle (`addr`) erişilir |
| `address_map` | — | Adres haritasının tüm girişleri: ad, tür (`ip`, `external`, `subsystem`, `cmd_seq`), `base`, pencere, üst alt sistem, register haritası (ör. assembler'da sembolik adresler). AXIL Studio 0.1.28 ve sonrası |
| `show_register` | `register` | Debug Bridge'de register'ı seçer ve öne getirir |
| `add_config` | `rows`: `[{"register", "value"}]` | Debug Bridge config listesine satır ekler |
| `status` / `log` | `text` | Durum çubuğuna / trafik günlüğüne yazar |

Erişim istekleri (`read`, `write`, `batch`, `read_until`, `read_burst`, `lock`) `wait` alanı alır: başkasının
kilidine takılan istek hemen `busy` almaz, kilit kalkana kadar en çok `wait` ms (varsayılan 3000, en çok 600000)
sırada bekler; `wait: 0` hemen `busy` döner. Aynı oturumun istekleri sıralarını korur.

`quiet`: erişim Debug Bridge'in trafik günlüğüne yazılmaz ve okunan değer ekranlarına işlenmez (periyodik okuma
için). `read_until` varsayılan olarak sessizdir.

Hata kodları: `not_connected` (Debug Bridge karta bağlı değil), `busy` (hattı ya da bu register penceresini başka
arayüz tutuyor ve `wait` süresinde bırakmadı), `bus`
(erişim başarısız: zaman aşımı, AXI hatası), `ip_removed` (IP adres haritasından çıkarıldı), `bad_request`,
`unknown_op`, `bad_token`, `no_session`.

Olaylar: `connection` (`connected`, `port`), `ip` (IP'nin adresi ya da haritası değişti), `ip_removed`, `theme`
(AXIL Studio'nun renkleri; arayüz kendini buna göre boyayabilir), `raise` (pencereyi öne getir), `closing`,
`periodic` (`samples`: `[[adres, değer], ...]`, periyodik taramanın değerleri), `periodic_stopped` (tarama başka bir
erişimle durdu), `periodic_error` (taramada AXI hatası; tarama durdu), `locks` (kilitler değişti; `locks`: tüm liste),
`guard_warning` (bu oturum başkasının `guard` penceresine yazdı; yazma yine de yapıldı), `guard_write` (başkası bu
oturumun `guard` penceresine yazdı: `lock`, `by`, `addrs`), `locks_lost` (`locks`: id'ler; `reason`: `disconnected`
kart bağlantısı koptu, `forced` kullanıcı Debug Bridge'in kilit rozetinden kilidi zorla bıraktı — arayüz yaptığı işi
durdurmalı ya da kilidi yeniden almalı).
Guard'a dokunan yazmanın yanıtında ayrıca `"warning": {"code": "guarded", "message", "locks"}` bulunur.

### Hattı paylaşmak (kilitler)

Tek UART hattını Debug Bridge ve tüm arayüzler paylaşır. Üç kilit türü vardır:

| Tür | Nasıl | Başkaları | Ne için |
|---|---|---|---|
| `link` | `lock` (kapsamsız) | Hiçbir erişim geçmez; Debug Bridge'in Bağlan / Oku / Yaz / config düğmeleri kilitlenir, canlı izleme **duraklar** ve kilit kalkınca kendiliğinden sürer | Hat yakalama, `periodic_start`, en yüksek veri akışı gereken işler |
| `exclusive` | `lock` + `scope` | Yalnızca kapsamdaki adreslere erişemez (bekler / `busy`); kartın geri kalanı serbest | Program yükleme (cmd_seq), FREEZE'li okuma gibi kesintisiz olması gereken diziler |
| `guard` | `lock` + `scope` + `mode: "guard"` | Kimse engellenmez; kapsama yazan olursa her iki taraf uyarılır, trafik günlüğüne WARN düşer, Debug Bridge yazmadan önce sorar | Otonom test: başkası yanlışlıkla bozmasın ama okumalar sürsün |

`scope`: IP / alt sistem adı (dize), `{"name": ..., "tree": true}` (alt sistem içindekilerle), `{"offset"|"addr",
"size"}` ya da bunların listesi. Bir sequencer'ın adı yalnızca kendi register penceresini (`self_window`) kapsar.
`link` kilidi başka herhangi bir kilitle, `exclusive` kilit örtüşen `exclusive` kilitle çakışır; `guard` hiçbir şeyle
çakışmaz. Kilitler oturumun soketi kapanınca, arayüz süreci bitince ve kart bağlantısı kopunca kalkar.

## Python istemcisi

```python
from axil_client import AxilClient, AxilError, Link

client = AxilClient.from_env("benim arayüzüm")
print(client.ip["name"], hex(client.ip["base"]))
client.on_event = lambda ev: print(ev)          # okuyucu iş parçacığında çağrılır
value = client.read(0x08)
client.write(0x0C, 0x41)
client.batch([("write", 0x14, 0x00FA0032), ("write", 0x10, 0xC2), ("read", 0x18)])
with client.locked(scope=client.ip["name"]):    # yalnızca bu IP'nin registerları kilitli
    ...                                          # kesintisiz olması gereken dizi
g = client.lock(scope=client.ip["name"], mode="guard", label="otonom test")
...                                              # uzun test; okumalar ve başkaları serbest
client.unlock(g)
client.wait_ms = 0                               # kilide takılınca beklemeden "busy"
words = client.read_burst(addr=0x41000400, count=256)        # tek burst: 256 ardışık kelime
client.lock()
client.periodic_start([0x41000110, 0x4100003C], period=500_000,
                      on_sample=lambda addr, value: print(hex(addr), hex(value)))
...
client.periodic_stop()
client.unlock()
```

`periodic` olayları `on_event`'e gitmez: `periodic_start(..., on_sample=...)` geri çağrısına (okuyucu iş parçacığında)
ya da `client.periodic_q` kuyruğuna gelir.

Çağrılar yanıt gelene kadar bekler ve birden çok iş parçacığından kullanılabilir. Arayüz penceresi açılmadan gelen
olaylar `on_event` atanınca teslim edilir. `Link(client)` mutlak adreslerle `read(addr)` / `write(addr, value)`
bekleyen kodlar içindir. Python dışında bir dille yazılan arayüz aynı protokolü doğrudan konuşur.
