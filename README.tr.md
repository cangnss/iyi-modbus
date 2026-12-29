# iyi-modbus

[iyi](https://iyi.dev) dili için Modbus istemcisi ve cihaz simülatörü. iyi'nin standart kütüphanesi dışında bağımlılığı yok.

[English](README.md)

> **Deneysel.** Kendi simülatörüyle ve pymodbus ile test edildi. **Gerçek bir cihazda ve gerçek bir seri hatta henüz denenmedi**, Windows'ta yalnızca Wine altında denendi. iyi dili de genç ve değişiyor; bu paket iyi 0.22.0 için yazıldı.

## Cihaz olmadan dene

```sh
iyi run modbus.iyi -- simulate --port 5020                 # birinci terminal
iyi run modbus.iyi -- read input 1 2 --port 5020           # ikinci terminal
```

`1 235` ve `2 480` yazar: 23,5 °C sıcaklık ve %48,0 nem, on katı olarak.

## Komut satırı

```sh
iyi run modbus.iyi -- read input 1 1 --type int16 --scale 0.1 --host 192.168.1.50
iyi run modbus.iyi -- read input 1 2 --serial /dev/ttyUSB0 --baud 9600
iyi run modbus.iyi -- identify --host 192.168.1.50
```

Geri kalan seçenekler `--help` ile listelenir.

## Ne yapar?

- pymodbus'taki 19 işlevin tamamı: bobin ve register okuma, yazma (1–6, 15, 16), tek bit değiştirme (22), aynı anda yazıp okuma (23), dosyalar (20, 21), kuyruklar (24), tanılama (7, 8, 11, 12) ve cihazı tanıma (17, 43/14). Başka işlevler için `request`.
- Tek bağlantıdan birden çok cihaz: her istekte `unit: 17` gibi.
- TCP, UDP ve TLS üzerinden Modbus; seri hatta veya TCP üzerinden RTU ve ASCII. Seri hat Linux, macOS ve Windows'ta.
- 16, 32 ve 64 bitlik tam sayılar, 32 ve 64 bitlik ondalıklı sayılar (dört sıralamada da), metin ve tek tek bitler; hem okuma hem yazma (`values.iyi`).
- Seri hatta yayın (broadcast) yazması ve gönderdiğini duyan adaptörler (`local_echo`).
- Hatalar ne olduğunu söyler: zaman aşımı, kopan bağlantı, anlamsız cevap veya cihazın kendi ret kodu.
- `client.trace` veya `--trace` hattan geçen baytları gösterir.
- Hatadan sonraki istek yeniden bağlanır. Okumalar yalnızca `retries` verirsen tekrarlanır, yazmalar hiç tekrarlanmaz.
- Aynı bağlantı türlerinin hepsinde bir veya çok cihazı taklit eden simülatör: cihazlar JSON dosyasında tarif edilebilir (`setup.iyi`), `--web 8080` ile tarayıcıdan izlenir; susabilir, bağlantıyı kesebilir, yarım veya anlamsız cevap verebilir.

Tek bağlantıda aynı anda birden çok istek desteklenmez.

Hangi adreste ne olduğunu üretici belirler ve Modbus'ta bunu sormanın yolu yoktur. Cihazın kılavuzu gerekir.

Seri hatta mesajların numarası yoktur; zaman aşımından sonra gelen bir cevap, sonraki sorunun cevabı sanılabilir. Yavaş cihazlara uzun bir `timeout_ms` ver.

Kod içinde kullanım örneği [İngilizce README](README.md#use-it) dosyasında.

## Güvenlik

**Yazma kapalıdır**; yalnızca istemci `allow_writes: true` ile oluşturulursa açılır. Komut satırı aracı hiç yazamaz. Yanlış adrese yazmak bir makineyi hareket ettirebilir veya ayarını bozabilir. Yazmayı simülatörde ya da masandaki bir cihazda dene, üretimdeki makinede asla.

Düz Modbus'ta parola ve şifreleme yoktur. Cihazı da simülatörü de internete açma.

## Testler

```sh
iyi test test/                                             # belge örnekleri, simülatör, hatalar
pip install pymodbus==3.17.0 pyserial && python3 interop/check.py   # pymodbus ile karşılaştırma
```

## Yük

`bench/load.iyi` çok sayıda istemciye kendi sayılarını yazdırıp okutur; hataları ve yanlış istemciye giden cevapları sayar. 2 çekirdekli bir Linux makinede, istemci ve simülatör bir aradayken 100 istemciyle saniyede 175.000 istek (%99'u 1,4 ms içinde), hatasız. Gerçek cihazlar bu simülatörden çok daha yavaştır; hızı onlar belirler.

## Diğer dillerle karşılaştırma

İstemciler (hepsi aynı küçük C sunucusundan, her seferinde on register okuyor):

| | Saniyede istek, 1 bağlantı | Saniyede istek, 50 bağlantı | %99'u şu sürede, 50 bağlantı |
|---|---|---|---|
| iyi-modbus | 33.394 | 148.432 | 0,584 ms |
| simonvetter/modbus (Go) | 27.139 | 140.204 | 0,771 ms |
| libmodbus (C) | 32.859 | 89.846 | 1,453 ms |
| pymodbus (Python) | 10.309 | 25.508 | 2,406 ms |

Sunucular (hepsine aynı küçük C yük üreteci soruyor):

| | Saniyede istek, 1 bağlantı | Saniyede istek, 50 bağlantı | %99'u şu sürede, 50 bağlantı | Bellek |
|---|---|---|---|---|
| iyi-modbus | 34.692 | 190.430 | 0,413 ms | 9 MB |
| simonvetter/modbus (Go) | 29.254 | 159.158 | 0,720 ms | 12 MB |
| libmodbus (C) | 33.998 | 221.444 | 0,434 ms | 2 MB |
| pymodbus (Python) | 14.036 | 23.091 | 2,479 ms | 35 MB |

İstemci olarak kabaca C ve Go düzeyinde; çok bağlantılı sunucu olarak ikisinin arasında, C'nin gerisinde. İkisinde de Python'dan birkaç kat hızlı. Ama:

- **Hız nadiren belirleyicidir.** Gerçek bir cihazın cevabı genellikle milisaniyeler sürer; bu, hiçbirinin eklediği süreyle kıyaslanmaz. 50 cihaza 100 ms'de bir sorulduğunda dördü de yetişti.
- Her tarafa bir işlemci çekirdeği verildi. Go kendiliğinden daha fazlasını kullanabilir.
- libmodbus çağıran iş parçacığını beklettiği için 50 bağlantı 50 iş parçacığıyla ölçüldü; farklı kurulan bir program daha iyi sonuç alabilir.
- Diğerleri yıllardır gerçek cihazlarda kullanılıyor. Bu paket henüz kullanılmadı.

Ölçüm 0.2.0 sürümüyle yapıldı. Koşullar ve sürümler [İngilizce README](README.md#compared-with-other-languages) dosyasında; `bench/compare/run.py` ölçümü tekrarlar.

## Lisans

[Apache 2.0](LICENSE)
