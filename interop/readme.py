#!/usr/bin/env python3
"""Compiles the examples of README.md and README.tr.md, and runs those that can
run without a device of one's own: against this package's simulator."""

import pathlib
import re
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = "5020"
START = """module app
import github.com/cangnss/iyi-modbus/client::{ModbusClient}
import github.com/cangnss/iyi-modbus/protocol::{ModbusError}
"""


def iyi(*words, cwd, timeout=300):
    done = subprocess.run(["iyi", *words], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    assert done.returncode == 0, (words, done.stdout[-2000:], done.stderr[-2000:])
    return done.stdout


def examples(name, folder):
    text = (ROOT / name).read_text()
    blocks = re.findall(r"```crystal\n(.*?)```", text, re.S)
    pieces = []
    for block in blocks:
        module = re.match(r"module (\S+)", block)
        if module is None:
            pieces.append(block)
            continue
        path = folder / f"{module[1]}.iyi"
        path.parent.mkdir(exist_ok=True)
        path.write_text(block)
        if path.parent.name == "test":
            assert "1 passed, 0 failed" in iyi("test", "test/", cwd=folder)
        elif "loop do" in block:
            iyi("build", "-o", "poll", path.name, cwd=folder)
            poll = subprocess.Popen(["./poll"], cwd=folder, stdout=subprocess.PIPE, text=True)
            lines = [poll.stdout.readline() for _ in range(2)]
            poll.kill()
            assert all(line.endswith(" 23.5\n") for line in lines), lines
        else:
            out = iyi("run", path.name, cwd=folder)
            assert "23.5" in out and "48.0" in out and out.strip() in text, out
    # The rest are pieces of one program.
    lines = "".join(pieces).splitlines()
    imports = [line for line in lines if line.startswith("import ")]
    others = [line for line in lines if not line.startswith("import ")]
    program = [START, *imports, f'client = ModbusClient.new("127.0.0.1", {PORT})', *others,
               "problem = read_values(client)", "puts problem.message if problem.is_a?(ModbusError)"]
    (folder / "app.iyi").write_text("\n".join(program) + "\n")
    out = iyi("run", "app.iyi", cwd=folder)
    assert "17: 235" in out and "3: 10" in out, out
    setup = folder / "plant.json"
    setup.write_text(re.search(r"```json\n(.*?)```", text, re.S)[1])
    return len(blocks), setup


def simulate(tool, *words):
    device = subprocess.Popen([tool, "simulate", "--port", PORT, *words], stdout=subprocess.PIPE, text=True)
    device.stdout.readline()
    time.sleep(0.3)
    return device


with tempfile.TemporaryDirectory() as folder:
    folder = pathlib.Path(folder)
    tool = str(folder / "modbus")
    iyi("build", "-o", tool, "modbus.iyi", cwd=ROOT)
    for name in ("README.md", "README.tr.md"):
        project = folder / name.replace(".", "_")
        project.mkdir()
        (project / "iyi.mod").write_text(
            "module app\nrequire github.com/cangnss/iyi-modbus v0.0.0\n"
            f'replace github.com/cangnss/iyi-modbus => "{ROOT}"\n')
        device = simulate(tool)
        try:
            count, setup = examples(name, project)
        finally:
            device.kill()
            device.wait()
        device = simulate(tool, "--setup", str(setup))
        try:
            read = subprocess.run([tool, "read", "holding", "0", "1", "--type", "float32", "--order", "CDAB", "--port", PORT],
                                  capture_output=True, text=True, timeout=30)
            assert read.stdout == "0\t25.5\n", read
        finally:
            device.kill()
            device.wait()
        print(f"ok - the {count} examples of {name} compile and run")
