"""Checks this package against pymodbus, an implementation it shares no code with.

    pip install pymodbus==3.17.0 pyserial
    python3 interop/check.py

Our client talks to pymodbus servers over TCP, UDP, TLS, RTU and ASCII over TCP, and
both on a serial line (a pair of pseudo-terminals), then pymodbus clients to our
simulator over all of the same. Needs
openssl for the certificates, which are made fresh and thrown away.
"""
import asyncio, os, pathlib, pty, select, socket, ssl, subprocess, sys, tempfile, threading, time, tty

from pymodbus.client import ModbusSerialClient, ModbusTcpClient, ModbusTlsClient, ModbusUdpClient
from pymodbus.datastore import ModbusDeviceContext, ModbusSequentialDataBlock, ModbusServerContext
from pymodbus import FramerType, ModbusDeviceIdentification
from pymodbus.pdu.other_message import FileRecord
from pymodbus.server import StartAsyncSerialServer, StartAsyncTcpServer, StartAsyncTlsServer, StartAsyncUdpServer

ROOT = pathlib.Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(port, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            return
        except OSError:
            time.sleep(0.05)
    sys.exit(f"nothing listens on port {port}")


def build(source, out):
    subprocess.run(["iyi", "build", "-o", out, source], cwd=ROOT, check=True)
    return out


def table(size, values):
    """pymodbus counts these blocks from 1: item 0 on the wire is block address 1."""
    items = [0] * size
    for address, value in values.items():
        items[address] = value
    return ModbusSequentialDataBlock(1, items)


def device():
    coils = [1, 0, 1, 1, 0, 0, 1, 1, 1, 0]
    holding = {107: 555, 109: 100, 120: 0x41C8, 130: 65535, 131: 65535, 132: 65535, 133: 65534,
               136: 0xA800, 137: 0xC05D, 140: 0x534E, 141: 0x2D34, 142: 0x3200}
    return ModbusServerContext(single=True, devices=ModbusDeviceContext(
        co=table(200, {19 + i: v for i, v in enumerate(coils)}),
        di=table(200, {31: 1, 32: 1}),
        hr=table(200, holding),
        ir=table(200, {8: 10, 9: 65535}),
    ))


# What every pymodbus connection starts from; its servers take no other.
ModbusDeviceIdentification.stat_data.update({
    0: "ACME", 1: "PLC-1", 2: "v3", 3: "http://acme.example", 4: "Big PLC", 5: "Mark 1", 6: "press"})


def serve(start, **options):
    run = lambda: asyncio.run(start(device(), **options))
    threading.Thread(target=run, daemon=True).start()


def certificates(folder):
    def openssl(*words):
        subprocess.run(["openssl", *words], cwd=folder, check=True, capture_output=True)

    def signed(name, usage, issuer):
        pathlib.Path(folder, f"{name}.ext").write_text(
            f"basicConstraints=CA:FALSE\nkeyUsage=digitalSignature\nextendedKeyUsage={usage}\nsubjectAltName=DNS:localhost\n")
        openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", f"{name}.key")
        openssl("req", "-new", "-key", f"{name}.key", "-subj", f"/CN={name}", "-out", f"{name}.csr")
        openssl("x509", "-req", "-in", f"{name}.csr", "-CA", f"{issuer}.pem", "-CAkey", f"{issuer}.key",
                "-set_serial", str(time.time_ns()), "-days", "2", "-sha256", "-extfile", f"{name}.ext", "-out", f"{name}.pem")

    pathlib.Path(folder, "ca.cnf").write_text(
        "[req]\ndistinguished_name=dn\nx509_extensions=v3\nprompt=no\n[dn]\nCN=check CA\n"
        "[v3]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n")
    for name in ("ca", "stranger"):
        openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", f"{name}.key")
        openssl("req", "-x509", "-new", "-key", f"{name}.key", "-config", "ca.cnf", "-days", "2", "-sha256", "-out", f"{name}.pem")
    signed("server", "serverAuth", "ca")
    signed("client", "clientAuth", "ca")


def tls_server(folder, newest):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(f"{folder}/server.pem", f"{folder}/server.key")
    context.load_verify_locations(f"{folder}/ca.pem")
    context.verify_mode = ssl.CERT_REQUIRED
    context.maximum_version = newest
    port = free_port()
    serve(StartAsyncTlsServer, address=("127.0.0.1", port), sslctx=context)
    wait_for(port)
    return str(port)


def serial_line():
    """Two pseudo-terminals with a thread carrying bytes between them."""
    ends = [pty.openpty() for _ in range(2)]
    masters = [master for master, _ in ends]
    for _, slave in ends:
        tty.setraw(slave)

    def carry():
        while True:
            for ready in select.select(masters, [], [])[0]:
                os.write(masters[1 - masters.index(ready)], os.read(ready, 256))

    threading.Thread(target=carry, daemon=True).start()
    return [os.ttyname(slave) for _, slave in ends]


def our_client(folder):
    check = build("interop/client_check.iyi", f"{folder}/client_check")

    def agrees(*words):
        subprocess.run([check, *words], check=True, timeout=60)

    def tool(*words):
        return subprocess.run([f"{folder}/modbus", *words], timeout=30, capture_output=True, text=True)

    port = free_port()
    serve(StartAsyncTcpServer, address=("127.0.0.1", port))
    wait_for(port)
    agrees("tcp", str(port))
    theirs = ModbusTcpClient("127.0.0.1", port=port)
    assert theirs.connect()
    kinds = theirs.DATATYPE
    for address, count, kind, order, wanted in (
        (150, 2, kinds.FLOAT32, "big", -118.625), (152, 2, kinds.INT32, "big", -123456789),
        (154, 4, kinds.FLOAT64, "big", 3.141592653589793), (158, 4, kinds.INT64, "big", -1234567890123456789),
        (162, 4, kinds.STRING, "big", "Hello"), (166, 2, kinds.FLOAT32, "little", 25.5),
    ):
        registers = theirs.read_holding_registers(address, count=count).registers
        got = theirs.convert_from_registers(registers, kind, word_order=order)
        assert got == wanted, (address, got, wanted)
    theirs.close()
    print("ok - pymodbus reads the wide numbers and the text this client wrote")
    for words, wanted in (
        (["read", "holding", "107", "3"], "107\t555\n108\t0\n109\t100\n"),
        (["read", "holding", "109", "1", "--scale", "0.1"], "109\t10.0\n"),
        (["read", "input", "9", "1", "--type", "int16", "--scale", "0.01"], "9\t-0.01\n"),
        (["read", "holding", "120", "1", "--type", "float32"], "120\t25.0\n"),
        (["read", "holding", "130", "1", "--type", "int64"], "130\t-2\n"),
        (["read", "holding", "134", "1", "--type", "float64", "--order", "CDAB"], "134\t-118.625\n"),
        (["read", "holding", "140", "4", "--type", "text"], "140\tSN-42\n"),
        (["identify"], "vendor\tACME\nproduct code\tPLC-1\nrevision\tv3\nvendor url\thttp://acme.example\n"
                       "product name\tBig PLC\nmodel name\tMark 1\napplication name\tpress\n"),
    ):
        done = tool(*words, "--port", str(port))
        assert (done.returncode, done.stdout) == (0, wanted), (words, done)
    print("ok - so does the command line, in every type tried")

    port = free_port()
    serve(StartAsyncTcpServer, address=("127.0.0.1", port), framer=FramerType.RTU)
    wait_for(port)
    agrees("rtu", str(port))
    assert tool("read", "holding", "107", "1", "--rtu", "--port", str(port)).stdout == "107\t555\n"

    port = free_port()
    serve(StartAsyncTcpServer, address=("127.0.0.1", port), framer=FramerType.ASCII)
    wait_for(port)
    agrees("ascii", str(port))
    assert tool("read", "holding", "107", "1", "--ascii", "--port", str(port)).stdout == "107\t555\n"

    port = free_port()
    serve(StartAsyncUdpServer, address=("127.0.0.1", port))
    time.sleep(1)
    agrees("udp", str(port))
    assert tool("read", "holding", "107", "1", "--udp", "--port", str(port)).stdout == "107\t555\n"

    theirs, ours = serial_line()
    serve(StartAsyncSerialServer, port=theirs, framer=FramerType.ASCII, baudrate=19200)
    time.sleep(1)
    agrees("ascii-serial", ours)

    theirs, ours = serial_line()
    serve(StartAsyncSerialServer, port=theirs, framer=FramerType.RTU, baudrate=19200)
    time.sleep(1)
    agrees("serial", ours)
    done = tool("read", "holding", "107", "1", "--serial", ours, "--baud", "19200")
    assert done.stdout == "107\t555\n", done

    # A pseudo-terminal has no parity, so for that look at what stty is told.
    shim = pathlib.Path(folder, "stty")
    shim.write_text(f'#!/bin/sh\necho "$@" > {folder}/told\nexit 1\n')
    shim.chmod(0o755)
    for kind, stop, bits, wanted in (("none", "1", "8", "-parenb -cstopb"), ("even", "1", "7", "parenb -parodd -cstopb"),
                               ("odd", "2", "8", "parenb parodd cstopb")):
        subprocess.run([f"{folder}/modbus", "read", "coils", "0", "1", "--serial", ours, "--parity", kind, "--stop-bits", stop, "--data-bits", bits],
                       env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"}, capture_output=True, timeout=30)
        told = pathlib.Path(folder, "told").read_text().strip()
        assert told.endswith(f"{ours} raw -echo 9600 cs{bits} clocal cread -crtscts {wanted}"), told
    print("ok - so does the command line on a serial line, which is set up as asked")

    certificates(folder)
    port = tls_server(folder, ssl.TLSVersion.TLSv1_3)
    agrees("tls", port, folder)
    old = tls_server(folder, ssl.TLSVersion.TLSv1_2)
    agrees("tls12", old, folder)
    mine = ["--cert", f"{folder}/client.pem", "--key", f"{folder}/client.key"]
    read = ["read", "holding", "107", "1", "--tls", "--timeout", "5000"]
    trusted = ["--ca", f"{folder}/ca.pem"]
    done = tool(*read, "--host", "localhost", "--port", port, *trusted, *mine)
    assert done.stdout == "107\t555\n", done
    for reason, words in (
        ("an unknown issuer", ["--host", "localhost", "--port", port, "--ca", f"{folder}/stranger.pem", *mine]),
        ("the system's issuers", ["--host", "localhost", "--port", port, *mine]),
        ("another name", ["--host", "127.0.0.1", "--port", port, *trusted, *mine]),
        ("no client certificate", ["--host", "localhost", "--port", port, *trusted]),
        ("TLS 1.2 unasked", ["--host", "localhost", "--port", old, *trusted, *mine]),
    ):
        done = tool(*read, *words)
        assert done.returncode == 1 and done.stdout == "" and "panic" not in done.stderr, (reason, done)
        print(f"ok - refuses {reason}: {done.stderr.strip()[:110]}")


SETUP = """{"devices": [
  {"unit": 1, "identity": ["iyi-modbus", "SIMULATOR", "v9"], "discrete": [{"address": 2, "value": true}],
   "input": [{"address": 1, "value": 235}, {"address": 2, "value": 480}, {"address": 10, "type": "float64", "order": "CDAB", "value": -118.625}],
   "files": {"4": [10, 11, 12, 13, 14, 15]}, "queues": {"1246": [440, 4740]}},
  {"unit": 17, "holding": [{"address": 0, "value": 1717}]}
]}"""


def asks_everything(client, on_line):
    """Every function pymodbus has, asked of our simulator."""
    one = {"device_id": 1}
    assert client.connect()
    assert client.read_input_registers(1, count=2, **one).registers == [235, 480]
    double = client.read_input_registers(10, count=4, **one).registers
    assert client.convert_from_registers(double, client.DATATYPE.FLOAT64, word_order="little") == -118.625
    assert not client.write_register(5, 4321, **one).isError()
    assert not client.write_registers(6, [1, 65535], **one).isError()
    assert client.read_holding_registers(5, count=3, **one).registers == [4321, 1, 65535]
    assert not client.write_coil(3, True, **one).isError()
    assert not client.write_coils(4, [False, True] * 6, **one).isError()
    assert client.read_coils(3, count=13, **one).bits[:13] == [True] + [False, True] * 6
    assert client.read_discrete_inputs(0, count=9, **one).bits[:9] == [False, False, True] + [False] * 6
    assert len(client.read_holding_registers(0, count=125, **one).registers) == 125
    assert client.read_holding_registers(999, count=2, **one).exception_code == 2
    assert not client.mask_write_register(address=5, and_mask=0xF0F0, or_mask=0x0A0A, **one).isError()
    assert client.read_holding_registers(5, **one).registers == [(4321 & 0xF0F0) | 0x0A0A]
    both = client.readwrite_registers(read_address=20, read_count=3, write_address=21, values=[8, 9], **one)
    assert both.registers == [0, 8, 9]
    assert client.read_exception_status(**one).status == 0
    assert client.diag_query_data(b"\xa5\x37", **one).message == b"\xa5\x37"
    assert client.diag_read_diagnostic_register(**one).message == b"\0\0"
    assert client.diag_read_bus_exception_error_count(**one).message == b"\0\x01"
    assert client.diag_read_device_message_count(**one).message > b"\0\x0a"
    for ask in (client.diag_read_bus_message_count, client.diag_read_bus_comm_error_count, client.diag_read_device_no_response_count,
                client.diag_read_device_nak_count, client.diag_read_device_busy_count, client.diag_read_bus_char_overrun_count,
                client.diag_clear_counters, client.diag_clear_overrun_counter):
        assert not ask(**one).isError(), ask
    counter = client.diag_get_comm_event_counter(**one)
    assert counter.status and counter.count == 2, counter
    log = client.diag_get_comm_event_log(**one)
    assert log.status and log.event_count == 2 and len(log.events) > 40, log
    assert client.report_device_id(**one).identifier == b"iyi-modbus-SIMULATOR-v9"
    assert client.read_device_information(**one).information == {0: b"iyi-modbus", 1: b"SIMULATOR", 2: b"v9"}
    assert client.read_fifo_queue(address=1246, **one).values == [440, 4740]
    write = [FileRecord(file_number=4, record_number=2, record_data=b"\x12\x34\x56\x78")]
    assert not client.write_file_record(write, **one).isError()
    read = [FileRecord(file_number=4, record_number=1, record_length=6), FileRecord(file_number=4, record_number=5, record_length=2)]
    assert [r.record_data for r in client.read_file_record(read, **one).records] == [b"\0\x0b\x12\x34\x56\x78", b"\0\x0f"]
    assert client.read_holding_registers(0, device_id=17).registers == [1717]
    if on_line:
        client.write_register(30, 77, device_id=0, no_response_expected=True)
        time.sleep(0.1)
        assert [client.read_holding_registers(30, device_id=unit).registers for unit in (1, 17)] == [[77], [77]]
    else:
        assert client.read_holding_registers(0, device_id=9).exception_code == 11
    client.close()


def our_simulator(folder):
    setup = pathlib.Path(folder, "setup.json")
    setup.write_text(SETUP)

    def simulated(name, make, *words, on_line=False, listens=True):
        port = free_port()
        process = subprocess.Popen([f"{folder}/modbus", "simulate", "--setup", str(setup), "--port", str(port), *words],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            wait_for(port) if listens else time.sleep(1)
            asks_everything(make(port), on_line)
        except BaseException:
            process.kill()
            print(process.stderr.read(), file=sys.stderr)
            raise
        finally:
            process.kill()
        print(f"ok - a pymodbus client agrees with this simulator over {name}")

    quick = {"timeout": 2, "retries": 0}
    simulated("tcp", lambda port: ModbusTcpClient("127.0.0.1", port=port, **quick))
    simulated("rtu", lambda port: ModbusTcpClient("127.0.0.1", port=port, framer=FramerType.RTU, **quick), "--rtu", on_line=True)
    simulated("ascii", lambda port: ModbusTcpClient("127.0.0.1", port=port, framer=FramerType.ASCII, **quick), "--ascii", on_line=True)
    simulated("udp", lambda port: ModbusUdpClient("127.0.0.1", port=port, **quick), "--udp", listens=False)

    context = ssl.create_default_context(cafile=f"{folder}/ca.pem")
    context.load_cert_chain(f"{folder}/client.pem", f"{folder}/client.key")
    server = ["--tls", "--cert", f"{folder}/server.pem", "--key", f"{folder}/server.key", "--ca", f"{folder}/ca.pem"]
    simulated("tls", lambda port: ModbusTlsClient("localhost", port=port, sslctx=context, **quick), *server)

    for name, framer, words in (("a serial line, rtu", FramerType.RTU, []), ("a serial line, ascii", FramerType.ASCII, ["--ascii"])):
        theirs, ours = serial_line()
        simulated(name, lambda port: ModbusSerialClient(theirs, framer=framer, baudrate=19200, **quick),
                  "--serial", ours, "--baud", "19200", *words, on_line=True, listens=False)


def command_line(folder):
    def run(*words):
        done = subprocess.run([f"{folder}/modbus", *words], timeout=30, capture_output=True, text=True)
        assert "panic" not in done.stderr, done.stderr
        return done

    for words in (["dance"], ["read"], ["read", "holding", "0"], ["read", "nothing", "0", "1"],
                  ["read", "holding", "x", "1"], ["read", "holding", "70000", "1"], ["read", "holding", "0", "0"],
                  ["read", "holding", "0", "1", "--port", "99999"], ["read", "holding", "0", "1", "--port"],
                  ["read", "holding", "0", "1", "--unit", "256"], ["read", "holding", "0", "1", "--surprise"],
                  ["read", "holding", "0", "1", "--type", "int7"], ["read", "holding", "0", "1", "--order", "AB"],
                  ["read", "holding", "0", "1", "--scale", "x"], ["read", "holding", "0", "1", "--type", "text", "--scale", "2"],
                  ["read", "holding", "0", "1", "--tls", "--ca", "/no/such/file"], ["read", "holding", "0", "1", "--ca", "x"],
                  ["read", "holding", "0", "1", "--tls", "--cert", "x"], ["read", "holding", "0", "1", "--serial", "COM1"],
                  ["read", "holding", "0", "1", "--serial", "/dev/x", "--parity", "odd-ish"],
                  ["read", "holding", "0", "1", "--serial", "/dev/x", "--tls"], ["identify", "extra"],
                  ["read", "holding", "0", "1", "--udp", "--ascii"], ["read", "holding", "0", "1", "--data-bits", "9", "--serial", "/dev/x"],
                  ["simulate", "extra"], [], ["simulate", "--tls"], ["simulate", "--setup", "/no/such/file"], ["simulate", "--serial", "/dev/no-such"],
                  ["read", "holding", "0", "1", "--web", "80"], ["read", "holding", "0", "1", "--echo"]):
        assert run(*words).returncode == 2, words
    assert run("--help").returncode == 0
    lost = run("read", "holding", "0", "1", "--port", str(free_port()))
    assert lost.returncode == 1 and "connection refused" in lost.stderr, lost.stderr
    print("ok - the command line refuses 31 mistakes and reports a missing device")


with tempfile.TemporaryDirectory() as folder:
    build("modbus.iyi", f"{folder}/modbus")
    our_client(folder)
    our_simulator(folder)
    command_line(folder)
os._exit(0)
