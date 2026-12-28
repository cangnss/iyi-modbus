"""How this package compares with the Modbus libraries of other languages.

    pip install pymodbus==3.17.0
    apt install libmodbus-dev golang-go gcc    # Go 1.22 or later
    python3 bench/compare/run.py          # about 8 minutes, Linux only

Clients all read from one server, peer.c, and servers are all asked by one load
generator, also peer.c; neither uses a Modbus library. The two sides have a
processor core each. Every number is the middle one of five runs, and the runs
of the contestants are interleaved, so that a slow minute of the machine does
not fall on one of them. Every answer is checked.
"""
import os, pathlib, socket, statistics, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RUNS = int(os.environ.get("RUNS", 5))
SECONDS = int(os.environ.get("SECONDS_EACH", 4))


def build(folder):
    def run(*words, **options):
        subprocess.run(words, check=True, **options)

    run("cc", "-O2", "-o", f"{folder}/peer", HERE / "peer.c")
    run("cc", "-O2", "-I/usr/include/modbus", "-o", f"{folder}/c", HERE / "client.c", "-lmodbus", "-lpthread")
    run("iyi", "build", "--release", "-o", f"{folder}/iyi", "bench/compare/ours.iyi", cwd=ROOT)
    run("go", "build", "-mod=mod", "-o", f"{folder}/go", ".", cwd=HERE / "golang")
    return {
        "iyi-modbus": [f"{folder}/iyi"],
        "simonvetter/modbus (Go)": [f"{folder}/go"],
        "libmodbus (C)": [f"{folder}/c"],
        "pymodbus (Python)": [sys.executable, "-W", "ignore", str(HERE / "client.py")],
    }


def on(core, words):
    return ["taskset", "-c", str(core), *map(str, words)]


def start_server(words):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    process = subprocess.Popen(on(0, [*words, "serve", port]), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return process, port
        except OSError:
            time.sleep(0.05)
    sys.exit(f"{words} does not listen")


def used(pid):
    """Processor seconds and peak memory in MB of a running process."""
    fields = pathlib.Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    peak = [line for line in pathlib.Path(f"/proc/{pid}/status").read_text().splitlines() if line.startswith("VmHWM")]
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"), int(peak[0].split()[1]) / 1024


def measure(words, port, count, every):
    """Runs a client and answers its numbers, with its own processor time."""
    process = subprocess.Popen(on(1, [*words, port, count, SECONDS, every]), stdout=subprocess.PIPE, text=True)
    text = process.stdout.read()
    _, status, usage = os.wait4(process.pid, 0)
    assert status == 0, (words, status)
    total, wrong, took, half, most = map(float, text.split())
    assert wrong == 0, (words, wrong)
    return {"rate": total / took, "half": half, "most": most, "cpu": (usage.ru_utime + usage.ru_stime) / took * 100,
            "each": (usage.ru_utime + usage.ru_stime) / total * 1e6}


def table(title, results, memory=False):
    print(f"\n### {title}\n")
    print("| | Requests a second | Half within | 99% within | Processor per request |" + (" Memory |" if memory else ""))
    print("|---|---|---|---|---|" + ("---|" if memory else ""))
    for name, runs in results.items():
        middle = {key: statistics.median(run[key] for run in runs) for key in runs[0]}
        low, high = min(run["rate"] for run in runs), max(run["rate"] for run in runs)
        print(f"| {name} | {middle['rate']:,.0f} ({low:,.0f} to {high:,.0f}) | {middle['half']:.3f} ms | {middle['most']:.3f} ms "
              f"| {middle['each']:.1f} µs |" + (f" {middle['memory']:.0f} MB |" if memory else ""), flush=True)


def main():
    with tempfile.TemporaryDirectory() as folder:
        contestants = build(folder)
        peer = [f"{folder}/peer"]
        server, port = start_server(peer)
        for title, count, every in (("Clients: one connection", 1, 0), ("Clients: 50 connections at once", 50, 0),
                                    ("Clients: 50 connections, each asking every 100 ms", 50, 100)):
            results = {name: [] for name in contestants}
            for _ in range(RUNS):
                for name, words in contestants.items():
                    results[name].append(measure(words, port, count, every))
            table(title, results)
        server.kill()
        for title, count in (("Servers: one connection", 1), ("Servers: 50 connections at once", 50)):
            results = {name: [] for name in contestants}
            for _ in range(RUNS):
                for name, words in contestants.items():
                    server, port = start_server(words)
                    before, _ = used(server.pid)
                    run = measure([*peer, "load"], port, count, 0)
                    after, memory = used(server.pid)
                    run["each"], run["memory"] = (after - before) / (run["rate"] * SECONDS) * 1e6, memory
                    results[name].append(run)
                    server.kill()
                    server.wait()
            table(title, results, memory=True)


main()
