#!/usr/bin/env python3
"""Run uart_selftest.s on cmd_seq + two real axiluart_phy blocks (Icarus Verilog) and check its result.

    python3 ips/axiluart_phy/examples/selftest/sim/run_selftest.py

The program's own .equ values are kept except the clock / baud rates (two fast rates so that the
simulation stays short: divisors 16 and 23 at 50 MHz) and the bytes per format. Six wirings:
one UART looped on itself, two UARTs, two UARTs with RS-485 2-wire transceivers on one bus (both
directions, SWAP = 1), and three faults (line broken, line inverted, one transceiver that cannot
drive) that the self-test must report. Needs Python 3.8+ and Icarus Verilog. Exit code 0 = passed.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EX = os.path.dirname(HERE)
IP = os.path.dirname(os.path.dirname(EX))
ROOT = os.path.dirname(os.path.dirname(IP))
sys.path.insert(0, os.path.join(ROOT, "hdl", "cmd_seq", "sw"))
import seqasm  # noqa: E402

FAST = {"CLK_HZ": 50_000_000, "BAUD1": 3_125_000, "BAUD2": 2_173_913, "BAUD3": 0, "BAUD4": 0, "BAUD5": 0,
        "NBYTES": 4}
NBAUD = 2
NAMES = {1: "CAPS", 2: "REG", 3: "DATA", 4: "TXHOLD", 5: "BURST", 6: "TXRST", 7: "BREAK", 8: "OVFL",
         9: "RXEN", 10: "POLAR", 11: "HALF", 12: "DRIVE", 13: "DEPIN", 14: "PERR", 15: "FERR"}


def source(overrides):
    with open(os.path.join(EX, "uart_selftest.s"), encoding="utf-8") as fh:
        src = fh.read()
    for name, value in overrides.items():
        src, n = re.subn(rf"^(\.equ\s+{name}\s+)\S+", rf"\g<1>{value}", src, flags=re.M)
        assert n == 1, name
    return src


def run(wire, overrides=None):
    """Simulate one wiring; returns dict(status, cycles, err, d=[D[0..63]])."""
    ov = dict(FAST)
    if wire == 0:
        ov["UB"] = "0x0005_0000"
    ov.update(overrides or {})
    prog, _ = seqasm.assemble(source(ov))
    words = [w for _, w, _ in prog]
    total = sum((w & 0xFFFFFFFF) + (w >> 32) for w in words) & 0xFFFFFFFF
    work = tempfile.mkdtemp(prefix="uart_selftest_")
    try:
        hexf = os.path.join(work, "p.hex")
        with open(hexf, "w") as fh:
            fh.write(seqasm.hex_text(prog))
        exe = os.path.join(work, "tb")
        rtl = os.path.join(ROOT, "hdl", "cmd_seq", "rtl")
        v = os.path.join(ROOT, "hdl", "v2005")
        hdl = os.path.join(IP, "hdl")
        subprocess.run(["iverilog", "-g2012", "-o", exe,
                        f'-Ptb_selftest.PROG="{hexf}"', f"-Ptb_selftest.NPROG={len(words)}",
                        f"-Ptb_selftest.SUM=32'h{total:08X}", f"-Ptb_selftest.WIRE={wire}",
                        os.path.join(HERE, "tb_selftest.v"), os.path.join(rtl, "cmd_seq.v"),
                        os.path.join(rtl, "cmd_seq_core.v")]
                       + [os.path.join(hdl, f) for f in ("axiluart_phy.v", "axiluart_v2.v", "txuart_v2.v",
                                                          "uart_phy_adapter.v")]
                       + [os.path.join(v, "wbuart32", f) for f in ("rxuart.v", "ufifo.v")]
                       + [os.path.join(v, "common", "skidbuffer.v")], check=True)
        out = subprocess.run(["vvp", "-n", exe], check=True, capture_output=True, text=True).stdout
    finally:
        shutil.rmtree(work, ignore_errors=True)
    m = re.search(r"STATUS (\w+) CYCLES (\d+)", out)
    d = [int(x, 16) for _, x in sorted(((int(i), x) for i, x in re.findall(r"^D (\d+) (\w+)", out, re.M)))]
    return dict(status=int(m.group(1), 16), cycles=int(m.group(2)), err=int(re.search(r"ERR_CODE (\w+)", out).group(1), 16),
                busy=int(re.search(r"BUSERR (\d+)", out).group(1)), d=d, n=len(words))


def describe(r):
    d = r["d"]
    fails = {NAMES.get(i - 16, i - 16): d[i] for i in range(17, 32) if d[i]}
    return (f"STATE {d[0]}, passed {d[1]}, failed {d[2]}, skipped {d[3]}, first failure "
            f"{NAMES.get(d[4], d[4])} {'B -> A' if d[32] else 'A -> B'} (SETUP 0x{d[5]:08X} expected 0x{d[6]:X} got 0x{d[7]:X}), "
            f"per test {fails}, {r['cycles']} cycles, ERR_CODE {r['err']}")


RS485 = {"CTRL_A": "0x41", "CTRL_B": "0x80", "SWAP": 1}   # sender: DE high, TX on; receiver: RX on
# wire, label, program values, STATE expected, skips per baud and direction / (direction of the first failure)
CASES = ((0, "one UART, TX looped to RX", {}, 1, 2), (1, "two UARTs", {}, 1, 1),
         (2, "line broken (must fail)", {}, 2, 0), (3, "line inverted (must fail)", {}, 2, 0),
         (4, "two UARTs, 2-wire + 2-wire bus, both directions", RS485, 1, 1),
         (5, "2-wire bus, B cannot drive (must fail B -> A)", RS485, 2, 1))


def main(wires=(0, 1, 2, 3, 4, 5), overrides=None):
    """Run the wirings; overrides (e.g. {"BAUD2": 0}) go into the program like FAST."""
    errors = []
    nbaud = NBAUD - sum(1 for k, v in (overrides or {}).items() if k.startswith("BAUD") and not v)
    for wire, label, ov, state, skips in (c for c in CASES if c[0] in wires):
        dirs = 2 if ov.get("SWAP") else 1
        r = run(wire, {**ov, **(overrides or {})})
        d = r["d"]
        ok = r["status"] & 2 and not r["err"] and not r["busy"] and d[0] == state
        if state == 1:
            ok = ok and d[2] == 0 and d[3] == skips * nbaud * dirs and d[9] == 1
        else:
            ok = ok and d[2] > 0 and d[4] == 3 and d[32] == skips
        print(f"  {label}: {'ok' if ok else 'WRONG'} - {describe(r)}")
        if not ok:
            errors.append(label)
    print(f"uart_selftest ({r['n']} instructions):", "PASSED" if not errors else "FAILED")
    return 1 if errors else 0


if __name__ == "__main__":
    if not (shutil.which("iverilog") and shutil.which("vvp")):
        print("iverilog / vvp not found")
        sys.exit(2)
    sys.exit(main())
