"""pymodbus in the comparison; see run.py."""
import asyncio, sys, time

from pymodbus.client import AsyncModbusTcpClient, ModbusTcpClient

RIGHT = [7 * i for i in range(10)]
PLACES = 1000000
times, wrong = [0] * (PLACES + 1), 0


def note(before, got):
    global wrong
    times[min(int((time.perf_counter() - before) * 1e6), PLACES)] += 1
    wrong += got.isError() or got.registers != RIGHT


async def many(port, count, seconds, every):
    clients = [AsyncModbusTcpClient("127.0.0.1", port=port, timeout=10, retries=0) for _ in range(count)]
    for client in clients:
        assert await client.connect()
        await client.read_holding_registers(0, count=10)
    start = time.perf_counter()

    async def one(i, client):
        due = start + every / 1000 * i / count
        while time.perf_counter() < start + seconds:
            if every:
                await asyncio.sleep(max(0, due - time.perf_counter()))
                due += every / 1000
            before = time.perf_counter()
            note(before, await client.read_holding_registers(0, count=10))
        client.close()

    await asyncio.gather(*(one(i, client) for i, client in enumerate(clients)))
    return time.perf_counter() - start


def single(port, seconds):
    client = ModbusTcpClient("127.0.0.1", port=port, timeout=10, retries=0)
    assert client.connect()
    client.read_holding_registers(0, count=10)
    start = time.perf_counter()
    while time.perf_counter() < start + seconds:
        before = time.perf_counter()
        note(before, client.read_holding_registers(0, count=10))
    return time.perf_counter() - start


def within(part):
    left = int(sum(times) * part)
    for place, count in enumerate(times):
        left -= count
        if left <= 0:
            return place / 1000


async def serve(port):
    from pymodbus.server import StartAsyncTcpServer
    from pymodbus.simulator import DataType, SimData, SimDevice

    block = [SimData(0, values=RIGHT + [0] * 990, datatype=DataType.REGISTERS)]
    await StartAsyncTcpServer(SimDevice(id=1, simdata=block), address=("127.0.0.1", port), max_connections=100)


if sys.argv[1] == "serve":
    asyncio.run(serve(int(sys.argv[2])))
port, count, seconds, every = map(int, sys.argv[1:])
# With one connection the simple client is the quicker of its two.
took = single(port, seconds) if count == 1 and not every else asyncio.run(many(port, count, seconds, every))
print(sum(times), wrong, round(took, 1), within(0.5), within(0.99))
