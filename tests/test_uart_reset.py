"""uart IP, reset refactor (roadmap step 1.2, docs/RESET_STANDARD.md): ips/uart/vhdl against ref/.

1. V3: every module, every parameter set, is equal to its 1:1 translation (ref/) after reset and
   around every later reset (ips/uart/vhdl/verif/reset_v3.py). Full proof where it closes, a bounded proof
   from reset where it does not (marked BOUNDED there, roadmap principle 6).
2. A forgotten reset is caught: skidbuffer with r_valid's asynchronous reset removed fails V3.
3. Resources: no blow-up from the reset change, on PolarFire (the primary count, Yosys
   synth_microchip). Cyclone V is reported only: Yosys synth_intel_alm cannot map a flip-flop with
   both an asynchronous reset and a synchronous soft reset and spends LUTs on it (rxuart 97 -> 156);
   Libero gives 86 -> 106 LUT4 for the same rxuart change (ips/uart/docs/README.md).
"""

import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "uart", "vhdl")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
sys.path.insert(0, os.path.join(VHDL, "verif"))
import reset_v3  # noqa: E402
from reset_v3 import equiv, hdlproof  # noqa: E402
from tests.test_uart_vhdl import needs_plugin  # noqa: E402

BLOWUP = 1.5

CASES = [(top, i) for top in reset_v3.DEPTH for i in range(len(equiv.MODULES[top]["params"]))]

# Cases that take 2 .. 30 minutes each (ufifo with 16 or more entries, the whole IP) run only with
# AXIL_LONG_PROOFS=1; the rest take seconds. Results of the long ones: ips/uart/docs/README.md.
LONG = os.environ.get("AXIL_LONG_PROOFS") == "1"


def _long(top, i):
    p = equiv.MODULES[top]["params"][i]
    return top in ("axiluart_v2", "axiluart_phy") or (top == "ufifo" and p["LGFLEN"][0] >= 4)


@needs_plugin
@pytest.mark.parametrize("top, i", CASES, ids=[f"{t}-{i}" for t, i in CASES])
def test_reset_refactor_is_equal_after_reset(top, i):
    if _long(top, i) and not LONG:
        pytest.skip("long proof (2 .. 30 min): set AXIL_LONG_PROOFS=1")
    r = reset_v3.check(top, equiv.MODULES[top]["params"][i])
    assert r["ok"], (top, i, reset_v3.status(r), r["log"][-3000:])
    g, h = r.get("gold_polarfire") or {}, r.get("gate_polarfire") or {}
    assert g and h, (top, i, "synthesis failed")
    for k in ("LUT", "FF", "CARRY", "RAM"):
        assert h.get(k, 0) <= g.get(k, 0) * BLOWUP + 4, (top, i, k, "resource blow-up", g, h)


@needs_plugin
def test_forgotten_reset_is_caught():
    src = open(os.path.join(COMMON, "skidbuffer.vhd"), encoding="utf-8").read().replace("\r\n", "\n")
    old = ("        buf_valid : process (i_clk, rst_n)\n        begin\n            if rst_n = '0' then\n"
           "                r_valid <= '0';\n            elsif rising_edge(i_clk) then")
    new = "        buf_valid : process (i_clk)\n        begin\n            if rising_edge(i_clk) then"
    assert src.count(old) == 1, "mutation point not found in skidbuffer.vhd"
    p = equiv.MODULES["skidbuffer"]["params"][0]
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "skidbuffer.vhd")
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(src.replace(old, new))
        r = reset_v3.check("skidbuffer", p, gate=[f], timeout=300, synth=False)
    assert not r["ok"] and r["unproven"] == 1, ("mutant not caught", r["log"][-2000:])
