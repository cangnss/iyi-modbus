# iyi-modbus

A Modbus client and device simulator for [iyi](https://iyi.dev): read sensors, meters, drives and PLCs, and try it all without having one. No dependencies beyond iyi's standard library.

[Türkçe](README.tr.md)

> **Experimental.** Tested against its own simulator and against pymodbus. **Not yet tried on a real device or a real serial line**, and on Windows only under Wine. iyi itself is young and changes; this was written for iyi 0.22.0.

**Contents:** [First steps](#first-steps) · [From the manual to the code](#from-the-manual-to-the-code) · [Values](#values) · [Reading again and again](#reading-again-and-again) · [Errors](#errors) · [Writing](#writing) · [Several devices, several tasks](#several-devices-several-tasks) · [Ways to connect](#ways-to-connect) · [The simulator](#the-simulator) · [The command line](#the-command-line) · [When it does not work](#when-it-does-not-work) · [What it does](#what-it-does) · [Safety](#safety)

## First steps

Start a simulated device, a thermometer:

```sh
git clone https://github.com/cangnss/iyi-modbus && cd iyi-modbus
iyi run modbus.iyi -- simulate --port 5020 --web 8080
```

In your own project's folder, the one with `iyi.mod` in it (`iyi init` makes one):

```sh
iyi get github.com/cangnss/iyi-modbus
```

Then in `app.iyi`, run with `iyi run app.iyi`:

```crystal
module app

import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ModbusError}

client = ModbusClient.new("127.0.0.1", 5020)
case client.read_input_registers(1, 2)
in Array(UInt16) then puts "temperature: #{it[0].to_i32 / 10.0} °C, humidity: #{it[1].to_i32 / 10.0} %"
in ModbusError   then puts it.message
in Cancelled     then puts "cancelled"
end
client.close
```

It prints `temperature: 23.5 °C, humidity: 48.0 %`. For a real device, put its address in place of `127.0.0.1`, and leave out `5020`: the usual port is 502. The page at http://127.0.0.1:8080 shows every request the simulator gets, and there you can change values and make it misbehave.

## From the manual to the code

Which address holds what is the device maker's choice, and Modbus has no way to ask. The device's manual has a table, with a line such as:

| Register | Name | Type | Unit | Access |
|---|---|---|---|---|
| 30002 | Temperature | INT16 | 0.1 °C | read |

**The first digit is the table**, and decides the method:

| Manual says | Also called | Method |
|---|---|---|
| 0xxxx, function 01 | coil, digital output | `read_coils`, `write_coil` |
| 1xxxx, function 02 | discrete input, digital input | `read_discrete_inputs` |
| 3xxxx, function 04 | input register | `read_input_registers` |
| 4xxxx, function 03 | holding register, parameter | `read_holding_registers`, `write_register` |

**The rest is the address, counted from 1.** The wire counts from 0, and so does this library: 30002 is `read_input_registers(1, 1)`, 40001 is `read_holding_registers(0, 1)`. Manuals that give addresses like `0x0001` mostly count from 0 already. If the values look shifted by one, this is why.

**The type and the unit** say what to do with the number: here `to_int16`, then divide by ten.

## Values

A register is 16 bits. Anything wider is spread over several, and makers do not agree on the order:

```crystal
import github.com/cangnss/iyi-modbus/values::{WordOrder, to_bits, to_float32, to_int16, to_text, to_uint32}

def read_values(client : ModbusClient) : Nil | ModbusError | Cancelled
  registers = client.read_holding_registers(0, 20)!
  puts registers[0]                              # 0 .. 65535
  puts to_int16(registers, 1)!                   # -32768 .. 32767
  puts to_uint32(registers, 2)!                  # two registers
  puts to_float32(registers, 4)!                 # two registers, IEEE 754
  puts to_float32(registers, 6, WordOrder::CDAB)!
  puts to_text(registers, 8, 4)!                 # four registers, two characters in each
  puts to_bits([registers[12]])[3]               # bit 3 of a status word
  nil
end
```

`ABCD` is the usual order. If a float comes out absurd, try `CDAB`, then `BADC` and `DCBA`, and compare with the device's own display. There are `to_int32`, `to_int64`, `to_uint64` and `to_float64` too, and for writing the same ones with `from_`.

One request reads up to 125 registers or 2000 coils. Asking for neighbouring values together is much faster than one by one.

## Reading again and again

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
    # The address is not there: asking again will not help.
    break if it.kind == ErrorKind::Device && it.exception_code == 2
  end
  STDOUT.flush
  break if sleep(1000).is_a?(Cancelled)
end
client.close
```

The connection is made by the first request and kept. After a failure the next request makes a new one, so a device that was switched off is read again once it is back; nothing has to be restarted. `retries` asks a failed read again at once.

`timeout_ms` bounds each whole request. Over radio or through a slow gateway, use 3000 or more.

## Errors

Nothing here raises when a device or the network misbehaves. Every method answers its value or a `ModbusError`:

| `kind` | What happened | What to do |
|---|---|---|
| `Connection` | no connection, or it was lost | check the address, port and cable; try again later |
| `Timeout` | no answer in time | check the unit id; try a longer `timeout_ms` |
| `Device` | the device refused; `exception_code` says why | 1: it has no such function. 2: no such address. 3: too many, or a bad value. 6: busy, ask later. 10, 11: the gateway does not reach the device |
| `Protocol` | the answer made no sense | wrong framing or serial settings, or it is not Modbus |
| `InvalidRequest` | the request cannot be, such as 200 registers; nothing was sent | mend the program |
| `WritesDisabled` | a write without `allow_writes: true`; nothing was sent | see below |

Inside a method that answers `ModbusError | Cancelled` itself, `!` after a call passes a failure on, as in the example above. `Cancelled` comes when the task the request runs in was cancelled.

## Writing

Writes are refused unless the client was made for them:

```crystal
import github.com/cangnss/iyi-modbus/values::{from_float32}

def set_target(client : ModbusClient, degrees : Float32) : Nil | ModbusError | Cancelled
  client.write_registers(10, from_float32(degrees))!   # one request: never half a value
  client.write_register(12, 1_u16)!                    # one register
  client.write_coil(3, true)!                          # one coil
  client.mask_write_register(12, 0xFFF7_u16, 0x0008_u16)! # sets bit 3, leaves the others
  nil
end

writer = ModbusClient.new("127.0.0.1", 5020, allow_writes: true)
problem = set_target(writer, 21.5_f32)
puts problem.message if problem.is_a?(ModbusError)
writer.close
```

**Read back after a write that timed out.** Its answer may have been lost after the device did it, and a slow device may even do it later, after a newer write. That is why writes are never repeated by themselves.

## Several devices, several tasks

Behind a gateway, or on one RS-485 line, name the device with each request:

```crystal
[1, 2, 17].each do |unit|
  values = client.read_input_registers(1, 1, unit: unit)
  puts "#{unit}: #{values.is_a?(Array(UInt16)) ? values[0] : "no answer"}"
end
```

Tasks may share a client. Their requests take turns; over TCP, TLS and UDP `max_in_flight` lets several go at once, which helps where the way is long:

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

Many devices take only one request at a time and drop the rest, so the default is 1. Raise it if the manual says how many the device takes.

On a serial line a write to unit 0 goes to every device. None answers, so nothing says whether it worked.

## Ways to connect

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
# A computer on several networks: which of its addresses to connect from.
# Not on Windows, except over UDP
ModbusClient.new("192.168.1.50", from: "192.168.1.10")
```

Speed, parity and stop bits have to be the device's own. For an adapter that hears what it sends, add `local_echo: true`.

To see the bytes on the wire:

```crystal
import github.com/cangnss/iyi-modbus/client::{Direction}
import std/slice::{Bytes}

client.trace = ->(way : Direction, bytes : Bytes) { STDERR.puts "#{way} #{bytes.hexstring}" }
```

## The simulator

In a test of your own program, `test/pump_test.iyi`, run with `iyi test test/`:

```crystal
module test/pump_test

import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ErrorKind, ModbusError}
import github.com/cangnss/iyi-modbus/simulator::{Fault, ModbusSimulator}

test "reads the pump, and notices when it is gone" do
  pump = ModbusSimulator.new                     # a free port on this computer
  pump.input_registers[1] = 235_u16
  client = ModbusClient.new("127.0.0.1", pump.port, timeout_ms: 200)
  group do |g|
    g.spawn(unit: :same) do
      pump.serve
      0
    end
    assert_eq [235_u16], client.read_input_registers(1, 1).or_panic
    pump.fault = Fault::Silent                   # from now on it does not answer
    assert_eq ErrorKind::Timeout, assert_error(ModbusError) { client.read_input_registers(1, 1) }.kind
    client.close
    pump.close
    0
  end
end
```

`fault` can also be `Disconnect`, `Truncate`, `Fragment`, `WrongUnit`, `Garbage`, `Busy` and more; `delay_ms` makes it slow. `add(17)` gives it a device of its own for unit 17.

From the command line it can be described in a file, and answer over every transport:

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

`setup.iyi` lists everything the file can hold.

## The command line

```sh
iyi run modbus.iyi -- read input 1 1 --type int16 --scale 0.1 --host 192.168.1.50
iyi run modbus.iyi -- read holding 0 2 --type float32 --order CDAB --host 192.168.1.50
iyi run modbus.iyi -- read coils 0 8 --unit 17 --every 1000 --host 192.168.1.50
iyi run modbus.iyi -- read input 1 2 --serial /dev/ttyUSB0 --baud 9600 --parity even
iyi run modbus.iyi -- read input 1 2 --host 192.168.1.50 --from 192.168.1.10 --trace
iyi run modbus.iyi -- identify --host 192.168.1.50
```

It cannot write. `--help` lists the rest.

## When it does not work

| What you see | Most often |
|---|---|
| `connection refused` | another port, or Modbus TCP is switched off in the device |
| no answer, over TCP | wrong unit id: try 1, 0 and 255. Or the device talks to only so many clients, and another program has the place |
| no answer, on a serial line | A and B swapped, wrong speed or parity, or wrong unit id |
| no answer, through a cheap converter | it passes bytes through: use `Framing::Rtu` with `TcpDialer` |
| exception 2 | the address is off by one, or the table is another one |
| exception 3 | too many registers in one request; some devices take far fewer than 125 |
| 6553.5 instead of -0.1 | signed: use `to_int16` |
| an absurd float | another `WordOrder` |

`--trace` shows whether anything comes back at all.

## What it does

- All 19 functions pymodbus has: coils and registers (1 to 6, 15, 16), changing single bits (22), writing and reading at once (23), files (20, 21), queues (24), diagnostics (7, 8, 11, 12) and asking a device what it is (17, 43/14). `request` sends any other.
- Modbus TCP, UDP and TLS, and RTU and ASCII on a serial line or over TCP. Serial lines on Linux, macOS and Windows.
- 16, 32 and 64-bit integers, 32 and 64-bit floats in all four word orders, text and single bits, read and written.
- Several tasks on one client, and several requests at once on one connection.
- A simulator of one or many devices over all of the same transports.

What the methods do exactly is written above each of them: `iyi doc client`.

On a serial line messages carry no number, so an answer that comes after the timeout can be mistaken for the next one's. Give slow devices a long `timeout_ms`.

## Safety

**Writes are off** unless the client is made with `allow_writes: true`, and the command line cannot write at all. A write to the wrong address can move a machine or change its settings. Try writes on the simulator or on a device on your desk, never on a machine in production.

Plain Modbus has no passwords and no encryption. Do not expose it, or the simulator, to the internet. The simulator's page listens on this computer only.

## Tests

```sh
iyi test test/                                             # specification bytes, simulator, faults
pip install pymodbus==3.17.0 pyserial && python3 interop/check.py   # against pymodbus
python3 interop/readme.py                                  # the examples above, compiled and run
iyi build --release -o soak bench/soak.iyi && ./soak 3600  # an hour of faults, every value checked
```

It ran for 13 minutes on 29 December 2026: 5.4 million values read back through devices that failed all the time, 2.8 million requests that failed as they should, no wrong value, and memory stayed at 11 MB.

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
