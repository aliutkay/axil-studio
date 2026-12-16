"""V5 of the register slaves axilgen generates (scripts/axilgen_v5.py).

- every register map of axilgen_v5.SPECS x the parameter matrix: AXI4-Lite protocol (our
  faxil_slave_props and ZipCPU wb2axip faxil_slave, as easyaxil binds it) and the function of every
  field kind against a reference model, by k-induction;
- mutation tests (AXV-26): small faults put into the generated text; each must make the proof fail.
Needs SymbiYosys (oss-cad-suite); skipped without it.
"""

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import axilgen_v5 as V                      # noqa: E402
from axil_studio.core import axilgen as G   # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("sby") is None, reason="needs SymbiYosys (sby)")


@pytest.mark.parametrize("skid,lowpower,extra_aw", V.MATRIX, ids=lambda v: str(v))
@pytest.mark.parametrize("name", list(V.SPECS))
def test_v5_proof(name, skid, lowpower, extra_aw):
    r = V.check(V.SPECS[name], skid, lowpower, extra_aw)
    assert r["ok"], r["status"] + "\n" + r["log"][-3000:]


# (id, old text, new text, OPT_SKIDBUFFER, what the fault breaks)
MUTATIONS = [
    ("bresp_error", "assign\tS_AXI_BRESP = 2'b00;", "assign\tS_AXI_BRESP = 2'b10;", 0,
     "AXV-11 OKAY response"),
    ("b_not_cleared", "\telse if (S_AXI_BREADY)\n\t\taxil_bvalid <= 0;",
     "\telse if (S_AXI_BREADY && S_AXI_WVALID)\n\t\taxil_bvalid <= 0;", 0,
     "AXV-08: a second B for one write"),
    ("ar_ignores_rvalid", "axil_arready = !S_AXI_RVALID;", "axil_arready = 1'b1;", 0,
     "AXV-04: R data changes while RVALID waits"),
    ("rw_ignores_wstrb", "apply_wstrb(r_ctrl, wskd_data, wskd_strb)", "apply_wstrb(r_ctrl, wskd_data, 4'hF)", 1,
     "AXV-12 byte strobes of an RW register"),
    ("pulse_ignores_wstrb", "p_cmd <= apply_wstrb(0, wskd_data, wskd_strb)", "p_cmd <= apply_wstrb(0, wskd_data, 4'hF)", 0,
     "AXV-12 byte strobes of a PULSE register"),
    ("w1c_clear_wins", "\t\t\t\t| w1c_set_evt;", "\t\t\t\t;", 1,
     "W1C: an event in the clearing clock is lost"),
    ("sync_one_stage", "{ s2_stat_lvl, s1_stat_lvl } <= { s1_stat_lvl, i_stat_lvl };",
     "{ s2_stat_lvl, s1_stat_lvl } <= { i_stat_lvl, i_stat_lvl };", 0, "RO sync: two flip-flops"),
    ("rd_strobe_on_write", "stb_stat_rd <= axil_read_ready && (arskd_addr", "stb_stat_rd <= axil_write_ready && (awskd_addr", 1,
     "rd_strobe"),
    ("const_value", "<= { 8'hA5,", "<= { 8'hA4,", 0, "CONST read value"),
    ("decode_too_narrow", "localparam\tREG_AW = 3;", "localparam\tREG_AW = 2;", 0,
     "address decode: MIX (offset 0x14) aliases CTRL"),
    ("irq_term_missing", "assign\to_irq = (|f_evt[0]) | (|f_evt[4:3]) | (|f_mix[7]);",
     "assign\to_irq = (|f_evt[0]) | (|f_evt[4:3]);", 0, "irq of a W1C field"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["allkinds"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=600)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]
