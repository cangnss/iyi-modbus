# iyi-modbus

[iyi](https://iyi.dev) dili için Modbus istemcisi ve cihaz simülatörü: sensör, sayaç, sürücü ve PLC okur, elinde cihaz olmadan da denenir. iyi'nin standart kütüphanesinden başka bağımlılığı yok.

[English](README.md)

> **Deneysel.** Kendi simülatörüne ve pymodbus'a karşı test edildi. **Henüz gerçek bir cihazla veya gerçek bir seri hatla denenmedi**, Windows'ta da yalnızca Wine altında denendi. iyi genç bir dil ve değişiyor; bu paket iyi 0.22.0 için yazıldı.

**İçindekiler:** [İlk adımlar](#ilk-adımlar) · [Kılavuzdan koda](#kılavuzdan-koda) · [Değerler](#değerler) · [Sürekli okuma](#sürekli-okuma) · [Hatalar](#hatalar) · [Yazma](#yazma) · [Birden çok cihaz ve görev](#birden-çok-cihaz-ve-görev) · [Bağlantı türleri](#bağlantı-türleri) · [Simülatör](#simülatör) · [Komut satırı](#komut-satırı) · [Çalışmıyorsa](#çalışmıyorsa) · [Neler yapar](#neler-yapar) · [Güvenlik](#güvenlik)

## İlk adımlar

Simüle bir cihaz başlat, bir termometre:

```sh
git clone https://github.com/cangnss/iyi-modbus && cd iyi-modbus
iyi run modbus.iyi -- simulate --port 5020 --web 8080
```

Kendi projenin klasöründe, yani `iyi.mod` dosyasının olduğu yerde (`iyi init` oluşturur):

```sh
iyi get github.com/cangnss/iyi-modbus
```

Sonra `app.iyi` dosyasına yaz, `iyi run app.iyi` ile çalıştır:

```crystal
module app

import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ModbusError}

client = ModbusClient.new("127.0.0.1", 5020)
case client.read_input_registers(1, 2)
in Array(UInt16) then puts "sıcaklık: #{it[0].to_i32 / 10.0} °C, nem: #{it[1].to_i32 / 10.0} %"
in ModbusError   then puts it.message
in Cancelled     then puts "cancelled"
end
client.close
```

Ekrana `sıcaklık: 23.5 °C, nem: 48.0 %` yazar. Gerçek bir cihaz için `127.0.0.1` yerine cihazın adresini yaz ve `5020`'yi sil: alışılmış port 502'dir. http://127.0.0.1:8080 sayfası simülatöre gelen her isteği gösterir; değerleri oradan değiştirebilir, cihazı oradan bozabilirsin.

## Kılavuzdan koda

Hangi adreste ne olduğunu üretici belirler ve Modbus'ta bunu sormanın yolu yoktur. Cihazın kılavuzunda şöyle satırları olan bir tablo bulunur:

| Register | Ad | Tür | Birim | Erişim |
|---|---|---|---|---|
| 30002 | Temperature | INT16 | 0.1 °C | read |

**İlk rakam tabloyu gösterir**, hangi metodu kullanacağını o söyler:

| Kılavuzda | Diğer adları | Metot |
|---|---|---|
| 0xxxx, function 01 | coil, dijital çıkış | `read_coils`, `write_coil` |
| 1xxxx, function 02 | discrete input, dijital giriş | `read_discrete_inputs` |
| 3xxxx, function 04 | input register | `read_input_registers` |
| 4xxxx, function 03 | holding register, parametre | `read_holding_registers`, `write_register` |

**Kalanı adrestir ve 1'den sayılır.** Hatta ise sayım 0'dan başlar, bu kütüphanede de öyle: 30002 için `read_input_registers(1, 1)`, 40001 için `read_holding_registers(0, 1)`. Adresleri `0x0001` gibi veren kılavuzlar çoğunlukla zaten 0'dan sayar. Değerler bir kaymış görünüyorsa sebep budur.

**Tür ve birim** sayıyla ne yapacağını söyler: burada `to_int16`, sonra ona böl.

## Değerler

Bir register 16 bittir. Daha büyük değerler birkaç register'a yayılır ve üreticiler sıralamada anlaşamaz:

```crystal
import github.com/cangnss/iyi-modbus/values::{WordOrder, to_bits, to_float32, to_int16, to_text, to_uint32}

def read_values(client : ModbusClient) : Nil | ModbusError | Cancelled
  registers = client.read_holding_registers(0, 20)!
  puts registers[0]                              # 0 .. 65535
  puts to_int16(registers, 1)!                   # -32768 .. 32767
  puts to_uint32(registers, 2)!                  # iki register
  puts to_float32(registers, 4)!                 # iki register, IEEE 754
  puts to_float32(registers, 6, WordOrder::CDAB)!
  puts to_text(registers, 8, 4)!                 # dört register, her birinde iki harf
  puts to_bits([registers[12]])[3]               # durum kelimesinin 3. biti
  nil
end
```

Alışılmış sıra `ABCD`'dir. Ondalıklı sayı anlamsız çıkarsa sırayla `CDAB`, `BADC` ve `DCBA` dene, cihazın kendi ekranıyla karşılaştır. `to_int32`, `to_int64`, `to_uint64` ve `to_float64` de var; yazmak için aynıları `from_` ile başlar.

Tek istek en çok 125 register veya 2000 bobin okur. Yan yana değerleri birlikte istemek, tek tek istemekten çok daha hızlıdır.

## Sürekli okuma

```crystal
module app

import std/time::{Time}
import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ErrorKind, ModbusError}

client = ModbusClient.new("127.0.0.1", 5020, timeout_ms: 1000, retries: 1)
loop do
  case client.read_input_registers(1, 1)
  in Array(UInt16) then puts "#{Time.utc.to_rfc3339} #{it[0].to_i32 / 10.0}"
  in Cancelled     then break
  in ModbusError
    puts it.message
    # Böyle bir adres yok, yeniden sormak işe yaramaz.
    break if it.kind == ErrorKind::Device && it.exception_code == 2
  end
  STDOUT.flush
  break if sleep(1000).is_a?(Cancelled)
end
client.close
```

Bağlantıyı ilk istek kurar ve bağlantı açık kalır. Bir hatadan sonraki istek yeniden bağlanır; yani kapatılan bir cihaz geri geldiğinde kendiliğinden okunur, programı yeniden başlatman gerekmez. `retries`, başarısız bir okumayı hemen yeniden sorar.

`timeout_ms` her isteğin tamamını sınırlar. Kablosuz hatta veya yavaş bir ağ geçidinde 3000 veya daha fazlasını kullan.

## Hatalar

Cihaz veya ağ bozulduğunda program durmaz. Her metot ya değeri ya da bir `ModbusError` döndürür:

| `kind` | Ne oldu? | Ne yapmalı? |
|---|---|---|
| `Connection` | bağlantı kurulamadı veya koptu | adresi, portu ve kabloyu kontrol et; sonra yeniden dene |
| `Timeout` | zamanında cevap gelmedi | cihaz numarasını (unit id) kontrol et; daha uzun `timeout_ms` dene |
| `Device` | cihaz reddetti, nedeni `exception_code` | 1: bu işlev yok. 2: bu adres yok. 3: çok fazla veya hatalı değer. 6: meşgul, sonra sor. 10, 11: ağ geçidi cihaza ulaşamıyor |
| `Protocol` | gelen cevap anlamsız | yanlış çerçeve veya seri hat ayarı, ya da karşıdaki Modbus değil |
| `InvalidRequest` | böyle bir istek olamaz, örneğin 200 register; hiçbir şey gönderilmedi | programı düzelt |
| `WritesDisabled` | `allow_writes: true` olmadan yazma; hiçbir şey gönderilmedi | aşağıya bak |

Kendisi de `ModbusError | Cancelled` döndüren bir metodun içinde, çağrının sonundaki `!` hatayı yukarı iletir; üstteki örnekte olduğu gibi. `Cancelled`, isteğin çalıştığı görev iptal edildiğinde gelir.

## Yazma

İstemci bunun için açılmadıysa yazma reddedilir:

```crystal
import github.com/cangnss/iyi-modbus/values::{from_float32}

def set_target(client : ModbusClient, degrees : Float32) : Nil | ModbusError | Cancelled
  client.write_registers(10, from_float32(degrees))!   # tek istek: değer yarım kalmaz
  client.write_register(12, 1_u16)!                    # tek register
  client.write_coil(3, true)!                          # tek bobin
  client.mask_write_register(12, 0xFFF7_u16, 0x0008_u16)! # 3. biti açar, diğerlerine dokunmaz
  nil
end

writer = ModbusClient.new("127.0.0.1", 5020, allow_writes: true)
problem = set_target(writer, 21.5_f32)
puts problem.message if problem.is_a?(ModbusError)
writer.close
```

**Zaman aşımına uğrayan bir yazmadan sonra değeri geri oku.** Cihaz işi yapmış ama cevabı kaybolmuş olabilir. Yavaş bir cihaz onu daha sonra, hatta daha yeni bir yazmadan sonra bile yapabilir. Yazmalar bu yüzden kendiliğinden tekrarlanmaz.

## Birden çok cihaz ve görev

Ağ geçidinin arkasında veya tek RS-485 hattında, cihazı her istekte belirt:

```crystal
[1, 2, 17].each do |unit|
  values = client.read_input_registers(1, 1, unit: unit)
  puts "#{unit}: #{values.is_a?(Array(UInt16)) ? values[0] : "cevap yok"}"
end
```

Görevler bir istemciyi paylaşabilir. İstekler sırayla gider; TCP, TLS ve UDP üzerinden `max_in_flight` birkaçını aynı anda yollar, bu da uzak bağlantılarda işe yarar:

```crystal
shared = ModbusClient.new("127.0.0.1", 5020, max_in_flight: 4)
group do |g|
  4.times do |i|
    g.spawn(unit: :same) do
      values = shared.read_holding_registers(i * 10, 10)
      puts "#{i}: #{values.size}" if values.is_a?(Array(UInt16))
      0
    end
  end
  0
end
shared.close
```

Birçok cihaz aynı anda tek istek alır ve diğerlerini atar, bu yüzden varsayılan 1'dir. Kılavuz cihazın kaç istek aldığını söylüyorsa artır.

Seri hatta 0 numaraya yazılan değer bütün cihazlara gider. Hiçbiri cevap vermez, yani işe yarayıp yaramadığını kimse söylemez.

## Bağlantı türleri

```crystal
import github.com/cangnss/iyi-modbus/protocol::{Framing}
import github.com/cangnss/iyi-modbus/serial::{Parity, SerialDialer}
import github.com/cangnss/iyi-modbus/stream::{TcpDialer}
import github.com/cangnss/iyi-modbus/tls::{TlsDialer}
import github.com/cangnss/iyi-modbus/udp::{UdpDialer}

# Seri hatta Modbus RTU; Windows'ta ad "COM3" gibidir
ModbusClient.new(SerialDialer.new("/dev/ttyUSB0", 9600, Parity::Even), Framing::Rtu)
# TCP üzerinden RTU, yalnızca bayt aktaran dönüştürücüler için
ModbusClient.new(TcpDialer.new("192.168.1.60", 4196), Framing::Rtu)
# UDP üzerinden Modbus; cevaplar kaybolabilir, okumalar yeniden sorulsun
ModbusClient.new(UdpDialer.new("192.168.1.50"), Framing::Udp, retries: 2)
# TLS üzerinden Modbus; sertifika her zaman denetlenir. Kendi sertifikanı
# nasıl kullanacağını tls.iyi anlatır
ModbusClient.new(TlsDialer.new("plc.example", 802))
# Birden çok ağa bağlı bilgisayar: hangi adresinden bağlanılacağı.
# Windows'ta yalnızca UDP ile
ModbusClient.new("192.168.1.50", from: "192.168.1.10")
```

Hız, parity ve stop bit cihazınkiyle aynı olmalı. Gönderdiğini geri duyan adaptörler için `local_echo: true` ekle.

Hattan geçen baytları görmek için:

```crystal
import github.com/cangnss/iyi-modbus/client::{Direction}
import std/slice::{Bytes}

client.trace = ->(way : Direction, bytes : Bytes) { STDERR.puts "#{way} #{bytes.hexstring}" }
```

## Simülatör

Kendi programının testinde, `test/pump_test.iyi` dosyasında; `iyi test test/` ile çalışır:

```crystal
module test/pump_test

import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ErrorKind, ModbusError}
import github.com/cangnss/iyi-modbus/simulator::{Fault, ModbusSimulator}

test "reads the pump, and notices when it is gone" do
  pump = ModbusSimulator.new                     # bu bilgisayarda boş bir port
  pump.input_registers[1] = 235_u16
  client = ModbusClient.new("127.0.0.1", pump.port, timeout_ms: 200)
  group do |g|
    g.spawn(unit: :same) do
      pump.serve
      0
    end
    assert_eq [235_u16], client.read_input_registers(1, 1).or_panic
    pump.fault = Fault::Silent                   # bundan sonra cevap vermez
    assert_eq ErrorKind::Timeout, assert_error(ModbusError) { client.read_input_registers(1, 1) }.kind
    client.close
    pump.close
    0
  end
end
```

`fault` için `Disconnect`, `Truncate`, `Fragment`, `WrongUnit`, `Garbage`, `Busy` ve başkaları da var; `delay_ms` cihazı yavaşlatır. `add(17)` 17 numara için ayrı bir cihaz ekler.

Komut satırında cihazlar bir dosyada tarif edilebilir ve her bağlantı türünden cevap verir:

```json
{
  "devices": [
    {
      "unit": 1,
      "identity": ["ACME", "PLC-1", "v3"],
      "input": [{"address": 1, "value": 235}],
      "holding": [
        {"address": 0, "type": "float32", "order": "CDAB", "value": 25.5},
        {"address": 10, "type": "text", "registers": 8, "value": "SN-42"}
      ]
    },
    {"unit": 2, "coils": [{"address": 3, "value": true}]}
  ]
}
```

```sh
iyi run modbus.iyi -- simulate --setup plant.json --port 5020 --web 8080
iyi run modbus.iyi -- simulate --serial /dev/ttyUSB0 --baud 9600
```

Dosyaya yazılabilecek her şey `setup.iyi` içinde.

## Komut satırı

```sh
iyi run modbus.iyi -- read input 1 1 --type int16 --scale 0.1 --host 192.168.1.50
iyi run modbus.iyi -- read holding 0 2 --type float32 --order CDAB --host 192.168.1.50
iyi run modbus.iyi -- read coils 0 8 --unit 17 --every 1000 --host 192.168.1.50
iyi run modbus.iyi -- read input 1 2 --serial /dev/ttyUSB0 --baud 9600 --parity even
iyi run modbus.iyi -- read input 1 2 --host 192.168.1.50 --from 192.168.1.10 --trace
iyi run modbus.iyi -- identify --host 192.168.1.50
```

Yazma yapamaz. Kalan seçenekler `--help` ile.

## Çalışmıyorsa

| Gördüğün | Çoğunlukla nedeni |
|---|---|
| `connection refused` | port farklı veya cihazda Modbus TCP kapalı |
| TCP'de cevap yok | cihaz numarası yanlış: 1, 0 ve 255'i dene. Ya da cihaz az sayıda bağlantı kabul ediyor ve yeri başka bir program tutuyor |
| seri hatta cevap yok | A ve B uçları ters, hız veya parity yanlış, ya da cihaz numarası yanlış |
| ucuz bir dönüştürücüde cevap yok | yalnızca bayt aktarıyordur: `TcpDialer` ile `Framing::Rtu` kullan |
| exception 2 | adres bir kaymış veya tablo yanlış |
| exception 3 | tek istekte çok register; bazı cihazlar 125'ten çok daha azını kabul eder |
| -0.1 yerine 6553.5 | işaretli sayı: `to_int16` kullan |
| anlamsız ondalıklı sayı | başka bir `WordOrder` |

`--trace` geriye bir şey gelip gelmediğini gösterir.

## Neler yapar

- pymodbus'taki 19 işlevin tamamı: bobin ve register okuma, yazma (1–6, 15, 16), tek bit değiştirme (22), aynı anda yazıp okuma (23), dosyalar (20, 21), kuyruklar (24), tanılama (7, 8, 11, 12) ve cihazı tanıma (17, 43/14). Başka işlevler için `request`.
- TCP, UDP ve TLS üzerinden Modbus; seri hatta veya TCP üzerinden RTU ve ASCII. Seri hat Linux, macOS ve Windows'ta.
- 16, 32 ve 64 bitlik tam sayılar, 32 ve 64 bitlik ondalıklı sayılar (dört sıralamada da), metin ve tek tek bitler; hem okuma hem yazma.
- Bir istemciyi birden çok görev kullanabilir, tek bağlantıdan aynı anda birden çok istek gidebilir.
- Aynı bağlantı türlerinin hepsinde bir veya çok cihazı taklit eden simülatör.

Metotların tam açıklaması kodda her birinin üstünde yazar: `iyi doc client`.

Seri hatta mesajların numarası yoktur; zaman aşımından sonra gelen bir cevap, sonraki sorunun cevabı sanılabilir. Yavaş cihazlara uzun bir `timeout_ms` ver.

## Güvenlik

**Yazma kapalıdır**; yalnızca istemci `allow_writes: true` ile oluşturulursa açılır. Komut satırı aracı hiç yazamaz. Yanlış adrese yazmak bir makineyi hareket ettirebilir veya ayarını bozabilir. Yazmayı simülatörde ya da masandaki bir cihazda dene, üretimdeki makinede asla.

Düz Modbus'ta parola ve şifreleme yoktur. Cihazı da simülatörü de internete açma.

## Testler

```sh
iyi test test/                                             # belge örnekleri, simülatör, hatalar
pip install pymodbus==3.17.0 pyserial && python3 interop/check.py   # pymodbus ile karşılaştırma
python3 interop/readme.py                                  # yukarıdaki örnekler, çalıştırılarak
iyi build --release -o soak bench/soak.iyi && ./soak 3600  # bir saat arıza, her değer denetlenir
```

29 Aralık 2026'da 13 dakika çalıştı: sürekli bozulan cihazlardan 5,4 milyon okuma, beklendiği gibi başarısız olan 2,8 milyon istek, sıfır yanlış değer; bellek 11 MB'ta kaldı.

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
