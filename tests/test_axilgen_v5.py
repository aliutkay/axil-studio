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


# SystemRDL kinds of step 3.3b (spec "rdl"): each mutation breaks one rule and must be caught
RDL_MUTATIONS = [
    ("alias_woset_overwrites", "4'd5:\tr_outp <= (r_outp | (", "4'd5:\tr_outp <= (32'h0 | (", 0,
     "alias SETR: writing 1 sets, 0 keeps the bit"),
    ("alias_woclr_missing", "4'd6:\tr_outp", "4'd15:\tr_outp", 1, "alias CLRR clears the primary's bits"),
    ("alias_view_wrong", "4'd8:\taxil_read_data\t<= { 16'h0, r_outp[15:0] };",
     "4'd8:\taxil_read_data\t<= { 16'h0, 16'h0 };", 0, "an alias reads its primary"),
    ("woset_is_wot", "| (apply_wstrb(0, wskd_data, wskd_strb) & 32'h1E))",
     "^ (apply_wstrb(0, wskd_data, wskd_strb) & 32'h1E))", 1, "W1S (woset) sets, does not invert"),
    ("wot_is_woset", "^ (apply_wstrb(0, wskd_data, wskd_strb) & 32'hF00))",
     "| (apply_wstrb(0, wskd_data, wskd_strb) & 32'hF00))", 0, "W1T (wot) inverts"),
    ("rset_no_read_set", "s_ctrl <= (s_next_ctrl | 32'h10000)", "s_ctrl <= (s_next_ctrl | 32'h00000)", 1,
     "RS (rset): a read sets the field"),
    ("wzc_clears_on_one", "apply_wstrb(0, ~wskd_data, wskd_strb) & 32'h70000F",
     "apply_wstrb(0, wskd_data, wskd_strb) & 32'h70000F", 0, "W0C (wzc): writing 0 clears"),
    ("rclr_not_cleared", "32'h3100 : 32'h0))) | k_set_evt;", "32'h3000 : 32'h0))) | k_set_evt;", 1,
     "RC (rclr): a read clears"),
    ("sticky_clear_wins", "32'h3100 : 32'h0))) | k_set_evt;", "32'h3100 : 32'h0)));", 0,
     "W0C / RC: an event in the clearing clock is lost"),
    ("pulse_shadows_ro", "<= { 22'h0, i_fifo_flags, i_fifo_level };", "<= { 22'h0, i_fifo_flags, 8'h0 };", 0,
     "PULSE + RO on the same bits: the RO value is read"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", RDL_MUTATIONS, ids=[m[0] for m in RDL_MUTATIONS])
def test_rdl_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["rdl"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=600)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# SystemRDL properties of 3.3b batch B (spec "hwb"); an anchor may occur more than once (the same
# field logic in the register's next value and in an alias write): every occurrence is changed
HWB_MUTATIONS = [
    ("hwclr_over_hwset", "(i_ctrl_mode_hwset ? 32'hF0 : (i_ctrl_mode_hwclr ? 32'h0 : r_ctrl))",
     "(i_ctrl_mode_hwclr ? 32'h0 : (i_ctrl_mode_hwset ? 32'hF0 : r_ctrl))", 0, "hwset wins over hwclr"),
    ("we_ignored", "i_ctrl_mode_we ?", "1'b0 ?", 1, "we loads the hardware value"),
    ("hwset_wrong_bits", "(i_ctrl_setb_hwset ? 32'hF00", "(i_ctrl_setb_hwset ? 32'h700", 0,
     "hwset sets every bit of the field"),
    ("hw_beats_sw", "== 3'd0) ? wskd_r_ctrl",
     "== 3'd0) ? (i_ctrl_mode_we ? ((wskd_r_ctrl & ~32'hF0) | { 24'h0, i_ctrl_mode, 4'h0 }) : wskd_r_ctrl)", 1,
     "software precedence: a bus write wins over we in the same clock"),
    ("swmod_ignores_wstrb",
     "stb_ctrl_en_swmod <= ((axil_write_ready && awskd_addr[REG_AW-1:0] == 3'd0) && wskd_strb[0])",
     "stb_ctrl_en_swmod <= ((axil_write_ready && awskd_addr[REG_AW-1:0] == 3'd0) && 1'b1)", 0,
     "swmod only when a byte of the field is written"),
    ("swmod_on_read", "stb_ctrl_en_swmod <= ((axil_write_ready",
     "stb_ctrl_en_swmod <= (axil_read_ready && arskd_addr[REG_AW-1:0] == 3'd0) || ((axil_write_ready", 1,
     "swmod: a read of an RW field does not change it"),
    ("rclr_swmod_missing", "stb_evt_c_swmod <= (axil_read_ready", "stb_evt_c_swmod <= 1'b0 && (axil_read_ready", 0,
     "swmod: a read that clears the field (rclr)"),
    ("swacc_no_read", "stb_stat_lvl_swacc <= (axil_read_ready", "stb_stat_lvl_swacc <= 1'b0 && (axil_read_ready", 1,
     "swacc: a read of the field"),
    ("posedge_is_level", "(i_evt_a & ~e_evt_a)", "i_evt_a", 0, "posedge intr: set at the rising edge only"),
    ("negedge_is_posedge", "(~i_evt_b & e_evt_b)", "(i_evt_b & ~e_evt_b)", 1, "negedge intr"),
    ("enable_ignored", "(|(f_evt[3:0] & r_ien[3:0]))", "(|f_evt[3:0])", 0, "enable gates the interrupt"),
    ("mask_inverted", "(|(k_evt[8] & ~r_ien[8]))", "(|(k_evt[8] & r_ien[8]))", 1, "mask gates the interrupt"),
    ("flag_out_wrong", "assign\to_evt_c = k_evt[13:12];", "assign\to_evt_c = i_evt_c;", 0,
     "hw = rw: the flag value is the output"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", HWB_MUTATIONS, ids=[m[0] for m in HWB_MUTATIONS])
def test_hwb_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["hwb"]
    text = G.gen_verilog(spec)
    assert old in text, f"mutation anchor not found: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=600)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# SystemRDL counters of 3.3b batch C (spec "cnt")
CNT_MUTATIONS = [
    ("incr_step_wrong", "(i_cnt0_lvl_incr ? 10'd3", "(i_cnt0_lvl_incr ? 10'd2", 0, "incrvalue"),
    ("no_incrsaturate", "c_cnt0_lvl <= 8'hFF;", "c_cnt0_lvl <= c_sum_cnt0_lvl[7:0];", 1, "incrsaturate"),
    ("no_decrsaturate", "c_cnt0_lvl <= 8'd0;", "c_cnt0_lvl <= c_sum_cnt0_lvl[7:0];", 0, "decrsaturate"),
    ("count_beats_bus_write", "else if (axil_write_ready && awskd_addr[REG_AW-1:0] == 2'd0)\n\t\tc_cnt0_evts",
     "else if (axil_write_ready && awskd_addr[REG_AW-1:0] == 2'd0 && !i_cnt0_evts_incr)\n\t\tc_cnt0_evts", 1,
     "software precedence: a bus write wins over counting"),
    ("rclr_missing", "c_cnt1_hits <= 8'd0;", "c_cnt1_hits <= c_sum_cnt1_hits[7:0];", 0, "a read clears an RC counter"),
    ("overflow_on_bus_write", "stb_cnt0_evts_overflow <= !(axil_write_ready && awskd_addr[REG_AW-1:0] == 2'd0) && ",
     "stb_cnt0_evts_overflow <= ", 1, "no overflow when the bus write replaces the count"),
    ("underflow_missing", "2'd1) && c_sum_cnt1_down[5];", "2'd1) && 1'b0;", 0, "underflow strobe"),
    ("incrthreshold_off_by_one", "(c_cnt0_evts >= 16'h64)", "(c_cnt0_evts > 16'h64)", 1, "incrthreshold: value >= threshold"),
    ("decrthreshold_off_by_one", "(c_cnt0_lvl <= 8'h5)", "(c_cnt0_lvl < 8'h5)", 0, "decrthreshold: value <= threshold"),
    ("wide_step_wrong", "34'd65536", "34'd65535", 1, "32-bit counter step"),
    ("incr_and_decr_together", "(i_cnt1_wrap_decr ? 10'd7", "(i_cnt1_wrap_decr && !i_cnt1_wrap_incr ? 10'd7", 0,
     "incr and decr in one clock: the difference"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", CNT_MUTATIONS, ids=[m[0] for m in CNT_MUTATIONS])
def test_cnt_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["cnt"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=600)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# SystemRDL wide registers and read / write buffers of 3.3b batch D (spec "wide")
WIDE_MUTATIONS = [
    ("commit_on_low_word", "else if (axil_write_ready && awskd_addr[REG_AW-1:0] == 4'd5)\n\t\tr_wbuf",
     "else if (axil_write_ready && awskd_addr[REG_AW-1:0] == 4'd4)\n\t\tr_wbuf", 0, "the top word commits"),
    ("commit_ignores_bytes", "(wb_wbuf & wbm_wbuf) | (r_wbuf[31:0] & ~wbm_wbuf)", "wb_wbuf", 1,
     "only the bytes written since the last commit change"),
    ("held_word_read_back", "v_wbuf = { r_wbuf[63:28], 8'h0, r_wbuf[19:0] };",
     "v_wbuf = { r_wbuf[63:28], 8'h0, wb_wbuf[19:0] };", 0, "a held write is not read back before the commit"),
    ("buffer_bytes_not_added", "wbe_big[7:4] <= wbe_big[7:4] | wskd_strb;", "wbe_big[7:4] <= wskd_strb;", 1,
     "bytes of several writes add up"),
    ("top_word_no_strobes", "apply_wstrb(r_big[127:96], wskd_data, wskd_strb)", "wskd_data", 0,
     "byte strobes of the top word"),
    ("word_to_wrong_half", "4'd3:\tr_plain[63:32] <= apply_wstrb(r_plain[63:32], wskd_data, wskd_strb) & 32'hFF0000FF;",
     "4'd3:\tr_plain[31:0] <= apply_wstrb(r_plain[31:0], wskd_data, wskd_strb) & 32'hFF000FFF;", 1,
     "each word writes its own bits"),
    ("upper_word_read_live", "4'd13:\taxil_read_data\t<= rb_stamp[31:0];", "4'd13:\taxil_read_data\t<= v_stamp[63:32];", 0,
     "with buffer_reads the upper words read the latched value"),
    ("latch_on_wrong_word", "== 4'd8)\n\t\trb_big", "== 4'd9)\n\t\trb_big", 1, "a read of the lowest word latches"),
    ("latch_shifted", "rb_big <= v_big[127:32];", "rb_big <= v_big[95:0];", 0, "latched words keep their place"),
    ("field_across_words", "assign\to_wbuf_b = r_wbuf[63:28];", "assign\to_wbuf_b = { r_wbuf[63:32], 4'h0 };", 1,
     "a field across two words"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", WIDE_MUTATIONS, ids=[m[0] for m in WIDE_MUTATIONS])
def test_wide_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["wide"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=900)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# PeakRDL wbuffer_trigger / rbuffer_trigger of 3.3b batch D (spec "trig")
TRIG_MUTATIONS = [
    ("commit_on_wrong_field", "else if (r_ctrl[0])\n\t\tr_cfg", "else if (r_ctrl[12])\n\t\tr_cfg", 0,
     "wbuffer_trigger = CTRL.GO"),
    ("write_in_trigger_clock_lost", "wbe_cfg[3:0] <= (r_ctrl[0] ? 4'h0 : wbe_cfg[3:0]) | wskd_strb;",
     "wbe_cfg[3:0] <= r_ctrl[0] ? 4'h0 : (wbe_cfg[3:0] | wskd_strb);", 1,
     "a write in the trigger clock waits for the next trigger"),
    ("commit_ignores_bytes", "((wb_pair & wbm_pair) | (r_pair & ~wbm_pair))", "wb_pair", 0,
     "only the bytes written since the last commit change"),
    ("held_write_read_back", "v_cfg = { r_cfg[31:20], 4'h0, r_cfg[15:0] };",
     "v_cfg = { wb_cfg[31:20], 4'h0, r_cfg[15:0] };", 1, "a held write is not read back before the trigger"),
    ("latch_on_wrong_field", "else if (p_ctrl[4])\n\t\trb_cnt", "else if (r_ctrl[0])\n\t\trb_cnt", 1,
     "rbuffer_trigger = CTRL.LATCH"),
    ("latch_on_register_write", "(axil_read_ready && arskd_addr[REG_AW-1:0] == 4'd8))\n\t\trb_data",
     "(axil_write_ready && awskd_addr[REG_AW-1:0] == 4'd8))\n\t\trb_data", 0,
     "rbuffer_trigger = KICK: a read of KICK latches"),
    ("trigger_field_not_synchronized", "else if (s2_ctrl_snap)", "else if (i_ctrl_snap)", 1,
     "a sync RO trigger field acts through its synchronizer"),
    ("triggered_word_read_live", "axil_read_data\t<= rb_pair[63:32];", "axil_read_data\t<= v_pair[63:32];", 0,
     "with a read trigger every word reads the latched value"),
    ("latch_lowest_word_only", "rb_mixd <= v_mixd;", "rb_mixd <= { rb_mixd[63:32], v_mixd[31:0] };", 1,
     "the read trigger latches every word"),
    ("input_triggers_swapped", "else if (i_pair_rbuffer_trigger)", "else if (i_pair_wbuffer_trigger)", 0,
     "rbuffer_trigger = true: its own input"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", TRIG_MUTATIONS, ids=[m[0] for m in TRIG_MUTATIONS])
def test_trig_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["trig"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=900)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# SystemRDL swwe / swwel of 3.3b batch E (spec "swe")
SWE_MUTATIONS = [
    ("swwel_polarity", "{8{!i_ctrl_speed_swwe}}, {4{r_ctrl[0]}}", "{8{!i_ctrl_speed_swwe}}, {4{!r_ctrl[0]}}", 0,
     "swwel: the write is allowed while the enable is 0"),
    ("swwe_input_ignored", "{8{!i_ctrl_speed_swwe}}", "8'h0", 1, "swwe input"),
    ("wrong_enable_field", "{4{!s_ctrl[1]}}", "{4{!s_ctrl[0]}}", 0, "swwe = CTRL.UNLK"),
    ("blocked_drops_hw_write",
     "((wskd_r_ctrl & ~swb_ctrl) | (((r_ctrl & ~32'hF00000) | ((i_ctrl_lim_hwset ? 32'hF00000 : r_ctrl) & 32'hF00000)) & swb_ctrl))",
     "((wskd_r_ctrl & ~swb_ctrl) | (r_ctrl & swb_ctrl))", 1, "a blocked write is no write: the IP's hwset applies"),
    ("alias_write_not_gated", "& ~32'hFFF0)) & ~swb_ctrl) | (", "& ~32'hFFF0)) & ~32'h0) | (", 0,
     "a write through an alias is blocked too"),
    ("w1c_clear_not_gated", "& 32'h300F & ~swb_flags))", "& 32'h300F))", 1, "W1C clearing write blocked"),
    ("w0c_clear_not_gated", "& 32'h300 & ~swb_flags)", "& 32'h300)", 0, "W0C clearing write blocked"),
    ("stored_not_gated", "& ~swb_sto) | (s_sto & swb_sto))", ") | (s_sto & 32'h0))", 1, "W1S / W1T / RS writes blocked"),
    ("swmod_on_blocked_write", "wskd_strb[0] && i_flags_f1_swwe);", "wskd_strb[0]);", 0, "no swmod for a blocked write"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", SWE_MUTATIONS, ids=[m[0] for m in SWE_MUTATIONS])
def test_swe_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["swe"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=900)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# SystemRDL external registers of 3.3b batch F1 (spec "ext")
EXT_MUTATIONS = [
    ("biten_ignores_strobe", "{ {8{wskd_strb[3]}}, {8{wskd_strb[2]}}, {8{wskd_strb[1]}}, {8{wskd_strb[0]}} } & 32'hFFFF;",
     "32'hFFFF;", 0, "wr_biten: the bytes written"),
    ("biten_not_masked", "{8{wskd_strb[0]}} } & 32'hFFFF;", "{8{wskd_strb[0]}} } & 32'hFFFFFFFF;", 1,
     "wr_biten: only the RW fields"),
    ("wr_data_wrong", "assign\to_xrw_wr_data = wskd_data;", "assign\to_xrw_wr_data = ~wskd_data;", 0, "wr_data"),
    ("req_is_wr_wrong", "assign\to_xrw_req_is_wr = ext_wreq_xrw;", "assign\to_xrw_req_is_wr = ext_rreq_xrw;", 1,
     "req_is_wr"),
    ("rd_data_not_masked", "i_xrw_rd_data & 32'hFF0FFFF;", "i_xrw_rd_data;", 0, "only the fields read"),
    ("read_response_before_ack", "else if ((axil_read_ready && !ext_rreq) || ext_rack)",
     "else if (axil_read_ready || ext_rack)", 1, "the read response waits for rd_ack"),
    ("write_response_before_ack", "else if ((axil_write_ready && !ext_wreq) || ext_wack)",
     "else if (axil_write_ready || ext_wack)", 0, "the write response waits for wr_ack"),
    ("read_wait_lost", "else if (ext_rreq_xrw && !i_xrw_rd_ack)\n\t\text_rp_xrw <= 1;",
     "else if (1'b0)\n\t\text_rp_xrw <= 1;", 1, "a late rd_ack still ends the read"),
    ("ack_of_other_register", "ext_rack_xro = i_xro_rd_ack && (ext_rreq_xro || ext_rp_xro);",
     "ext_rack_xro = i_xrw_rd_ack && (ext_rreq_xro || ext_rp_xro);", 0, "each register its own rd_ack"),
    ("write_while_write_waits", "!ext_wpend && !(ext_waddr && (ext_rpend\n\t\t\t\t\t|| (ext_rturn",
     "!(ext_waddr && (ext_rpend\n\t\t\t\t\t|| (ext_rturn", 1, "no write while an external write waits"),
    ("ext_read_with_ext_write", "!(ext_raddr && (ext_wpend || ext_wreq));\n\t\tassign\text_rwant",
     "!(ext_raddr && ext_wpend);\n\t\tassign\text_rwant", 1, "no external read and write together"),
    ("no_turn_taking", "else if (ext_wreq)\n\t\text_rturn <= 1;", "else if (1'b0)\n\t\text_rturn <= 1;", 1,
     "an external read is not starved by external writes"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", EXT_MUTATIONS, ids=[m[0] for m in EXT_MUTATIONS])
def test_ext_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["ext"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=900)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# err_if_bad_addr / err_if_bad_rw of 3.3b batch F1 (spec "ext": both)
ERR_MUTATIONS = [
    ("bad_addr_write_okay", "default:\taxil_bresp <= 2'b10;", "default:\taxil_bresp <= 2'b00;", 0,
     "err_if_bad_addr: a write of an unused offset"),
    ("bad_addr_read_okay", "default:\taxil_rresp <= 2'b10;", "default:\taxil_rresp <= 2'b00;", 1,
     "err_if_bad_addr: a read of an unused offset"),
    ("bad_rw_write_okay", "3'd2:\taxil_bresp <= 2'b10;", "3'd2:\taxil_bresp <= 2'b00;", 1,
     "err_if_bad_rw: a write of a read-only register"),
    ("bad_rw_read_okay", "3'd4:\taxil_rresp <= 2'b10;", "3'd4:\taxil_rresp <= 2'b00;", 0,
     "err_if_bad_rw: a read of a write-only register"),
    ("good_read_error", "3'd6:\taxil_rresp <= 2'b00;", "3'd6:\taxil_rresp <= 2'b10;", 1, "OKAY for LAST"),
    ("rresp_not_driven", "assign\tS_AXI_RRESP = axil_rresp;", "assign\tS_AXI_RRESP = 2'b00;", 0, "RRESP"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", ERR_MUTATIONS, ids=[m[0] for m in ERR_MUTATIONS])
def test_err_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["ext"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=900)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]


# SystemRDL mem windows of 3.3b batch F2 (spec "mem")
MEM_MUTATIONS = [
    ("addr_word_bits_swapped", "{ awskd_addr[1:0], 2'b00 } : { arskd_addr[1:0], 2'b00 };",
     "{ awskd_addr[0], awskd_addr[1], 2'b00 } : { arskd_addr[1:0], 2'b00 };", 0, "o_addr: the entry written"),
    ("read_addr_from_write", "{ awskd_addr[1:0], 2'b00 } : { arskd_addr[1:0], 2'b00 };",
     "{ awskd_addr[1:0], 2'b00 } : { awskd_addr[1:0], 2'b00 };", 1, "o_addr: the entry read"),
    ("addr_not_byte_address", "{ awskd_addr[1:0], 2'b00 } : { arskd_addr[1:0], 2'b00 };",
     "{ 2'b00, awskd_addr[1:0] } : { 2'b00, arskd_addr[1:0] };", 0, "o_addr is a byte address"),
    ("window_too_small", "ext_rreq_ram = axil_read_ready && arskd_addr[REG_AW-1:2] == 2'd1;",
     "ext_rreq_ram = axil_read_ready && arskd_addr[REG_AW-1:0] == 4'd4;", 1, "every entry of the window"),
    ("window_too_large", "ext_wreq_ram = axil_write_ready && awskd_addr[REG_AW-1:2] == 2'd1;",
     "ext_wreq_ram = axil_write_ready && awskd_addr[REG_AW-1:3] == 1'd0;", 0,
     "the window ends at its last entry"),
    ("window_resp_bad_addr", "else if (arskd_addr[REG_AW-1:2] == 2'd1)\taxil_rresp <= 2'b00;",
     "else if (arskd_addr[REG_AW-1:0] == 4'd4)\taxil_rresp <= 2'b00;", 1, "OKAY for every entry"),
    ("rom_write_okay", "if (awskd_addr[REG_AW-1:1] == 3'd1)\taxil_bresp <= 2'b10;",
     "if (awskd_addr[REG_AW-1:1] == 3'd1)\taxil_bresp <= 2'b00;", 0, "err_if_bad_rw: a write of a read-only window"),
]


@pytest.mark.parametrize("mid,old,new,skid,why", MEM_MUTATIONS, ids=[m[0] for m in MEM_MUTATIONS])
def test_mem_mutation_is_caught(mid, old, new, skid, why):
    spec = V.SPECS["mem"]
    text = G.gen_verilog(spec)
    assert text.count(old) == 1, f"mutation anchor not found once: {old!r}"
    r = V.check(spec, skid, 0, 0, text=text.replace(old, new), timeout=900)
    assert r["status"] == "FAIL", f"{mid} ({why}) was not caught: {r['status']}\n" + r["log"][-2000:]
