"""axilgen's VHDL output equal to its V5-proven Verilog output (scripts/axilgen_vhdl_eq.py, roadmap 3.3).

- every map of the VHDL output x the parameter matrix: same outputs clock by clock once reset is
  released (bounded);
- mutation tests: small faults put into the generated VHDL; each must make the check fail.
Needs SymbiYosys with the GHDL plugin (oss-cad-suite); skipped without it.
"""

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import axilgen_v5 as V5                     # noqa: E402
import axilgen_vhdl_eq as E                 # noqa: E402
from axil_studio.core import axilgen_vhdl as GV   # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("sby") is None, reason="needs SymbiYosys (sby)")

# every V5 map (roadmap 3.3 batches 1 and 2)
MAPS = ["allkinds", "single", "readonly", "sparse", "rdl", "hwb", "swe", "err",
        "cnt", "wide", "trig", "ext", "ext2", "mem", "memonly"]


@pytest.mark.parametrize("skid,lowpower,extra_aw", E.MATRIX, ids=lambda v: str(v))
@pytest.mark.parametrize("name", MAPS)
def test_vhdl_equals_verilog(name, skid, lowpower, extra_aw):
    r = E.check(V5.SPECS[name], skid, lowpower, extra_aw, E.depth_for(name, skid))
    assert r["ok"], r["status"] + "\n" + r["log"][-3000:]


# (id, map, old, new, OPT_SKIDBUFFER, OPT_LOWPOWER)
MUTATIONS = [
    ("reset_value", "single", 'x"DEADBEEF"', 'x"DEADBEEE"', 0, 0),
    ("bvalid_on_strobe", "single", "axil_bvalid <= '1';", "axil_bvalid <= S_AXI_WSTRB(0);", 0, 0),
    ("rw_mask", "hwb", 'r_ien <= wskd_r_ien and x"0000010F";', 'r_ien <= wskd_r_ien and x"0000000F";', 1, 0),
    ("w1c_set_loses", "hwb", "f_evt <= (f_evt and (not (wskd_strobed and x\"0001000F\"))) or w1c_set_evt;",
     "f_evt <= (f_evt and (not (wskd_strobed and x\"0001000F\")));", 0, 1),
    ("edge_kept_in_reset", "hwb", "e_evt_b <= '0';", "e_evt_b <= '1';", 1, 1),
    ("cnt_threshold", "cnt", "c_cnt0_evts >= unsigned'(x\"0064\")", "c_cnt0_evts >= unsigned'(x\"0065\")", 0, 0),
    ("cnt_no_saturate", "cnt", "c_cnt0_lvl <= (others => '1');", "c_cnt0_lvl <= c_sum_cnt0_lvl(7 downto 0);", 1, 0),
    ("rbuf_misses_live_input", "wide", "rb_big <= v_big(127 downto 32);", "rb_big <= r_big(127 downto 32);", 0, 1),
    ("ext_wack_lost_when_waiting", "ext", "ext_wack_xrw <= i_xrw_wr_ack and (ext_wreq_xrw or ext_wp_xrw);",
     "ext_wack_xrw <= i_xrw_wr_ack and ext_wreq_xrw;", 1, 1),
    ("mem_write_uses_read_addr", "mem", 'o_ram_addr      <= (awskd_addr(1 downto 0) & "00") when',
     'o_ram_addr      <= (arskd_addr(1 downto 0) & "00") when', 0, 0),
]


@pytest.mark.parametrize("mid,name,old,new,skid,lp", MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_vhdl_mutation(mid, name, old, new, skid, lp):
    spec = V5.SPECS[name]
    text = GV.gen_vhdl(spec)
    assert old in text, mid
    r = E.check(spec, skid, lp, 0, E.depth_for(name, skid), vhdl_text=text.replace(old, new, 1))
    assert r["status"] == "FAIL", f"{mid}: {r['status']}"
