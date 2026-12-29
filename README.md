# iyi-modbus

A Modbus client and device simulator for [iyi](https://iyi.dev). No dependencies beyond iyi's standard library.

[Türkçe](README.tr.md)

> **Experimental.** Tested against its own simulator and against pymodbus. **Not yet tried on a real device or a real serial line**, and on Windows only under Wine. iyi itself is young and changes; this was written for iyi 0.22.0.

## Try it without a device

```sh
iyi run modbus.iyi -- simulate --port 5020                 # one terminal
iyi run modbus.iyi -- read input 1 2 --port 5020           # another
```

It prints `1 235` and `2 480`: 23.5 °C and 48.0 % humidity, times ten. With `--web 8080` the simulator also has a page at http://127.0.0.1:8080 to watch requests, change values and make it misbehave.

## Use it

Once a version is tagged on GitHub: `iyi get github.com/cangnss/iyi-modbus`. Until then, point at a checkout in your `iyi.mod`:

```
module app
require github.com/cangnss/iyi-modbus v0.3.0
replace github.com/cangnss/iyi-modbus => "../iyi-modbus"
```

```crystal
module app

import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ModbusError}

client = ModbusClient.new("192.168.1.50", unit_id: 1)
case client.read_input_registers(1, 2)
in Array(UInt16) then puts "temperature: #{it[0].to_i32 / 10.0}"
in ModbusError   then puts it.message
in Cancelled     then puts "cancelled"
end
client.close
```

### Several devices on one connection

Behind a gateway or on one RS-485 line, name the device with each request:

```crystal
[1, 2, 17].each { |unit| puts client.read_input_registers(1, 2, unit: unit).is_a?(ModbusError) }
```

### Other ways to connect

```crystal
import github.com/cangnss/iyi-modbus/protocol::{Framing}
import github.com/cangnss/iyi-modbus/serial::{Parity, SerialDialer}
import github.com/cangnss/iyi-modbus/stream::{TcpDialer}
import github.com/cangnss/iyi-modbus/tls::{TlsDialer}
import github.com/cangnss/iyi-modbus/udp::{UdpDialer}

# Modbus RTU on a serial line; on Windows the name is like "COM3"
ModbusClient.new(SerialDialer.new("/dev/ttyUSB0", 9600, Parity::Even), Framing::Rtu)
# RTU messages over TCP, for converters that only pass bytes through
ModbusClient.new(TcpDialer.new("192.168.1.60", 4196), Framing::Rtu)
# Modbus over UDP; answers get lost, so let reads be asked again
ModbusClient.new(UdpDialer.new("192.168.1.50"), Framing::Udp, retries: 2)
# Modbus over TLS; the certificate is always checked. tls.iyi says how to
# trust your own issuer and present a client certificate
ModbusClient.new(TlsDialer.new("plc.example", 802))
```

## The command line

```sh
iyi run modbus.iyi -- read input 1 1 --type int16 --scale 0.1 --host 192.168.1.50
iyi run modbus.iyi -- read holding 0 2 --type float32 --order CDAB --host 192.168.1.50
iyi run modbus.iyi -- read input 1 2 --serial /dev/ttyUSB0 --baud 9600
iyi run modbus.iyi -- identify --host 192.168.1.50
```

`--help` lists the rest.

## What it does

- All 19 functions pymodbus has: coils and registers (1 to 6, 15, 16), changing single bits (22), writing and reading at once (23), files (20, 21), queues (24), diagnostics (7, 8, 11, 12) and asking a device what it is (17, 43/14). `request` sends any other.
- Modbus TCP, UDP and TLS, and RTU and ASCII on a serial line or over TCP. Serial lines on Linux, macOS and Windows.
- 16, 32 and 64-bit integers, 32 and 64-bit floats in all four word orders, text and single bits, read and written (`values.iyi`).
- Broadcast writes on serial lines, and adapters that echo what they send (`local_echo`).
- Errors are values that say what went wrong: a timeout, a lost connection, a nonsense answer, or the device's own refusal and its code.
- `client.trace`, or `--trace`, shows the bytes that go over the wire.
- After a failure the next request reconnects. Reads are asked again only if you set `retries`; writes never are.
- A simulator of one or many devices over all of the same transports, described in a JSON file if you like (`setup.iyi`), that can go silent, hang up, cut an answer short or answer nonsense.

It does not do several requests at once on one connection.

Which address holds what is the device maker's choice, and Modbus has no way to ask. You need the device's manual.

On a serial line messages carry no number, so an answer that comes after the timeout can be mistaken for the next one's. Give slow devices a long `timeout_ms`.

## Safety

**Writes are off** unless the client is made with `allow_writes: true`, and the command line cannot write at all. A write to the wrong address can move a machine or change its settings. Try writes on the simulator or on a device on your desk, never on a machine in production.

Plain Modbus has no passwords and no encryption. Do not expose it, or the simulator, to the internet. The simulator's page listens on this computer only.

## Tests

```sh
iyi test test/                                             # specification bytes, simulator, faults
pip install pymodbus==3.17.0 pyserial && python3 interop/check.py   # against pymodbus
```

## Load

`bench/load.iyi` has many clients write and read back numbers of their own, and counts errors and answers that went to the wrong client. Client and simulator together on a 2-core Linux machine, over loopback, ten registers a request:

| Clients | Requests a second | 99% within |
|---|---|---|
| 1 | 32 000 | 0.05 ms |
| 100 | 175 000 | 1.4 ms |
| 1000 | 175 000 | 8.4 ms |

200 clients asking every 20 ms for six minutes: 3.4 million requests, no errors. A real device answers far more slowly than this simulator, and is what will set the pace.

## Compared with other languages

Clients, all reading ten registers at a time from the same small C server:

| | Requests a second, one connection | Requests a second, 50 connections | 99% within, 50 connections | Processor per request, 50 connections asking every 100 ms |
|---|---|---|---|---|
| iyi-modbus | 33,394 | 148,432 | 0.584 ms | 56.2 µs |
| simonvetter/modbus (Go) | 27,139 | 140,204 | 0.771 ms | 147.1 µs |
| libmodbus (C) | 32,859 | 89,846 | 1.453 ms | 55.3 µs |
| pymodbus (Python) | 10,309 | 25,508 | 2.406 ms | 230.9 µs |

Servers, all asked by the same small C load generator:

| | Requests a second, one connection | Requests a second, 50 connections | 99% within, 50 connections | Memory |
|---|---|---|---|---|
| iyi-modbus | 34,692 | 190,430 | 0.413 ms | 9 MB |
| simonvetter/modbus (Go) | 29,254 | 159,158 | 0.720 ms | 12 MB |
| libmodbus (C) | 33,998 | 221,444 | 0.434 ms | 2 MB |
| pymodbus (Python) | 14,036 | 23,091 | 2.479 ms | 35 MB |

As a client this package is about level with C and Go; as a server of many connections it is between them, behind C. Both are several times faster than Python. Before choosing a library by these numbers:

- **Speed is rarely what matters.** A real device usually takes milliseconds to answer, far longer than any of these add. Asking 50 devices every 100 ms, all four kept up.
- The two sides had one processor core each. Go can use more cores on its own; this package's client, as measured, uses one.
- libmodbus waits in the calling thread, so 50 connections took 50 threads. A program built around it differently could do better.
- The others have been used on real devices for years, by many people. This package has not.

Measured with version 0.2.0 on 28 December 2026 on a 2-core 2.3 GHz Linux machine over loopback, the middle of five runs, every answer checked: iyi 0.22.0, Go 1.27.5 with simonvetter/modbus 1.6.4, libmodbus 3.1.10, Python 3.13 with pymodbus 3.17.0. `bench/compare/run.py` repeats it and prints more. Corrections from people who know the other libraries better are welcome.

## License

[Apache 2.0](LICENSE)
