"""axilgpio VHDL reset refactor (roadmap step 2.2, docs/RESET_STANDARD.md):
ips/axilgpio/vhdl against ips/axilgpio/vhdl/ref/.

1. V3: every parameter set of axilgpio is equal to its 1:1 translation (ref/) after reset and
   around every later reset (ips/axilgpio/vhdl/verif/gpio_reset_v3.py).
2. A forgotten reset is caught: axilgpio with bvalid_proc's asynchronous reset removed fails V3.
3. Resources: no gross blow-up (>1.5x + 4) from the reset change on PolarFire (synth_microchip) or
   Cyclone V (synth_intel_alm).
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VHDL = os.path.join(ROOT, "ips", "axilgpio", "vhdl")
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SCRIPTS = os.path.join(ROOT, "scripts")
for _p in (os.path.join(VHDL, "verif"), SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gpio_reset_v3 as reset_v3  # noqa: E402
import hdlproof  # noqa: E402

needs_plugin = pytest.mark.skipif(
    not hdlproof.have_ghdl_plugin(),
    reason="Yosys with the GHDL plugin (yosys -m ghdl) not installed",
)

BLOWUP = 1.5

PARAM_IDS = [hdlproof.format_label(p) or "defaults" for p in reset_v3.PARAMS]


@needs_plugin
@pytest.mark.parametrize("i", range(len(reset_v3.PARAMS)), ids=PARAM_IDS)
def test_reset_refactor_is_equal_after_reset(i):
    r = reset_v3.check(reset_v3.PARAMS[i])
    assert r["ok"], (PARAM_IDS[i], reset_v3.status(r), r["log"][-3000:])
    for t in hdlproof.DEFAULT_TARGETS:
        g, h = r.get("gold_" + t) or {}, r.get("gate_" + t) or {}
        assert g and h, (i, t, "synthesis failed", g, h)
        for k in ("LUT", "FF", "RAM"):
            assert h.get(k, 0) <= g.get(k, 0) * BLOWUP + 4, (i, t, k, "resource blow-up", g, h)
        assert (h.get("LUT", 0) + h.get("CARRY", 0)) <= (g.get("LUT", 0) + g.get("CARRY", 0)) * BLOWUP + 4, (
            i, t, "LUT+CARRY", "resource blow-up", g, h
        )


@needs_plugin
def test_forgotten_reset_is_caught(tmp_path):
    """Removing the async reset on a control register (axil_bvalid) must fail V3."""
    src = open(os.path.join(VHDL, "axilgpio.vhd"), encoding="utf-8").read().replace("\r\n", "\n")
    old = (
        "    bvalid_proc : process (S_AXI_ACLK, S_AXI_ARESETN)\n"
        "    begin\n"
        "        if S_AXI_ARESETN = '0' then\n"
        "            axil_bvalid <= '0';\n"
        "        elsif rising_edge(S_AXI_ACLK) then"
    )
    new = (
        "    bvalid_proc : process (S_AXI_ACLK)\n"
        "    begin\n"
        "        if rising_edge(S_AXI_ACLK) then"
    )
    assert src.count(old) == 1, "mutation point not found in axilgpio.vhd"
    mutant = tmp_path / "axilgpio.vhd"
    mutant.write_text(src.replace(old, new), encoding="utf-8", newline="\n")
    gate = [
        os.path.join(COMMON, "skidbuffer.vhd"),
        str(mutant),
    ]
    r = reset_v3.check(reset_v3.PARAMS[0], gate=gate, timeout=300, synth=False)
    assert not r["ok"] and r["unproven"] == 1, ("mutant not caught", r["log"][-2000:])
