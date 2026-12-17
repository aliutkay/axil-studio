#!/usr/bin/env python3
"""V5 (AXI4-Lite protocol + register behavior) formal proof of the GPIO VHDL (`axilgpio.vhd`).

    python3 ips/axilgpio/vhdl/verif/v5_gpio_vhdl.py                  # all 6 sets: prove + cover
    python3 ips/axilgpio/vhdl/verif/v5_gpio_vhdl.py 0 3              # selected sets by index
    python3 ips/axilgpio/vhdl/verif/v5_gpio_vhdl.py --mutations        # run mutation checks
    python3 ips/axilgpio/vhdl/verif/v5_gpio_vhdl.py --mode prove 0     # prove only

Roadmap step 2.5 (docs/ROADMAP_VHDL.md row V5, docs/AXI_VERIFICATION_TEMPLATES.md F1-F4):
- Elaborates `axilgpio.vhd` (with `skidbuffer.vhd`) via the Yosys GHDL plugin and `-g` generics.
- Reads `verif/axil/wb2axip/faxil_slave.v` (`read_verilog -sv`, with `F_OPT_ASYNC_RESET = 1`,
  `F_OPT_INITIAL = 0`, `F_OPT_ASSUME_RESET = 1`, `F_OPT_BRESP = 0`, `F_OPT_RRESP = 0`) and a
  Verilog harness `axilgpio_v5_top` (`read_verilog -sv -formal`), followed by `prep -flatten` and
  `async2sync`.
- Adds F3 induction invariants tying `faxil_slave` outstanding counters to handshake outputs,
  plus port-level register assertions (LOAD/SET/CLEAR/TOGGLE on `o_gpio`, byte strobes, reads of
  all registers, 2-FF CDC `IN_DATA`, W1C `CHANGED`, `INT_MASK` / `INT_ACTIVE` / `o_int`,
  `OPT_LOWPOWER` zeroing, and async reset values) and cover properties.
- Mutation tests put small faults into a temporary copy of `axilgpio.vhd` and verify V5 catches
  every one.

Needs SymbiYosys (`sby`) and Yosys with the GHDL plugin (`yosys -m ghdl`).
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
VHDL_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(VHDL_DIR)))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

SKID = os.path.join(ROOT, "hdl", "vhdl", "common", "skidbuffer.vhd")
CORE = os.path.join(VHDL_DIR, "axilgpio.vhd")
FAXIL_SLAVE = os.path.join(ROOT, "verif", "axil", "wb2axip", "faxil_slave.v")

# Same 6 parameter sets as pk_equiv.py and gpio_reset_v3.py
PARAMS = [
    {},
    {"NOUT": N(32), "NIN": N(32), "DEFAULT_OUTPUT": U(0xA5C3_0F81, 32)},
    {"NOUT": N(8), "NIN": N(0), "DEFAULT_OUTPUT": U(0x5A, 32)},
    {"NOUT": N(1), "NIN": N(1), "DEFAULT_OUTPUT": U(1, 32), "OPT_SKIDBUFFER": B(0)},
    {"NOUT": N(12), "NIN": N(9), "OPT_LOWPOWER": B(1), "DEFAULT_OUTPUT": U(0x0F0, 32)},
    {"NOUT": N(17), "NIN": N(20), "OPT_SKIDBUFFER": B(0), "OPT_LOWPOWER": B(1),
     "C_AXI_ADDR_WIDTH": N(8), "DEFAULT_OUTPUT": U(0x1_2345, 32)},
]

PROVE_DEPTH = 10
COVER_DEPTH = 30

# Faults injected into a temporary copy of axilgpio.vhd (real file is never touched).
# Each tuple: (id, param_idx, old_text, new_text, description)
MUTATIONS = [
    (
        "bvalid_early",
        3,
        "            if axil_write_ready = '1' then\n                axil_bvalid <= '1';",
        "            if axil_write_ready = '1' or S_AXI_AWVALID = '1' then\n                axil_bvalid <= '1';",
        "AXV-08: BVALID raised early on AWVALID without W handshake",
    ),
    (
        "rresp_slverr",
        3,
        '    S_AXI_RRESP  <= "00";',
        '    S_AXI_RRESP  <= "10";',
        "AXV-11: RRESP returns SLVERR instead of OKAY",
    ),
    (
        "set_as_load",
        3,
        "                    when \"001\" =>       -- SET\n"
        "                        for k in 0 to 3 loop\n"
        "                            if wskd_strb(k) = '1' then\n"
        "                                r_gpio(k*8+7 downto k*8) <= r_gpio(k*8+7 downto k*8)\n"
        "                                                            or wskd_data(k*8+7 downto k*8);\n"
        "                            end if;\n"
        "                        end loop;",
        "                    when \"001\" =>       -- SET\n"
        "                        r_gpio <= wskd_gpio;",
        "Register function: SET implemented as LOAD",
    ),
    (
        "read_wrong_reg",
        3,
        '            when "100"  => rd := ck_gpio;',
        '            when "100"  => rd := ck_toggled;',
        "Register function: IN_DATA read returns CHANGED instead",
    ),
    (
        "int_unmasked",
        3,
        "                r_int <= or_reduce(r_mask and toggled);",
        "                r_int <= or_reduce(toggled);",
        "Register function: interrupt o_int not masked by r_mask",
    ),
    (
        "lowpower_rdata_not_cleared",
        4,
        "                    if axil_read_ready = '0' then\n"
        "                        axil_read_data <= (others => '0');",
        "                    if axil_read_ready = '0' then\n"
        "                        axil_read_data <= next_read_data;",
        "OPT_LOWPOWER: RDATA not zeroed when RVALID is low",
    ),
]


def _param_vals(params):
    p = params or {}
    aw = p.get("C_AXI_ADDR_WIDTH", N(5))[0]
    skid = p.get("OPT_SKIDBUFFER", B(1))[0]
    lp = p.get("OPT_LOWPOWER", B(0))[0]
    nout = p.get("NOUT", N(30))[0]
    nin = p.get("NIN", N(5))[0]
    default_out = p.get("DEFAULT_OUTPUT", U(0, 32))[0]
    return aw, skid, lp, nout, nin, default_out


def _harness_verilog(params):
    """Build the Verilog V5 harness instantiating VHDL `axilgpio` and `faxil_slave`."""
    aw, skid, lp, nout, nin, default_out = _param_vals(params)
    in_w = max(nin, 1)
    nin_mask = 0xFFFF_FFFF if nin == 32 else ((1 << nin) - 1)
    return f"""`default_nettype none

module axilgpio_v5_top (
    input  wire                        S_AXI_ACLK,
    input  wire                        S_AXI_ARESETN,
    input  wire                        S_AXI_AWVALID,
    input  wire [{aw - 1}:0]           S_AXI_AWADDR,
    input  wire [2:0]                  S_AXI_AWPROT,
    input  wire                        S_AXI_WVALID,
    input  wire [31:0]                 S_AXI_WDATA,
    input  wire [3:0]                  S_AXI_WSTRB,
    input  wire                        S_AXI_BREADY,
    input  wire                        S_AXI_ARVALID,
    input  wire [{aw - 1}:0]           S_AXI_ARADDR,
    input  wire [2:0]                  S_AXI_ARPROT,
    input  wire                        S_AXI_RREADY,
    input  wire [{in_w - 1}:0]         i_gpio
);
    localparam integer C_AXI_ADDR_WIDTH = {aw};
    localparam [0:0]   OPT_SKIDBUFFER   = 1'b{skid};
    localparam [0:0]   OPT_LOWPOWER     = 1'b{lp};
    localparam integer NOUT             = {nout};
    localparam integer NIN              = {nin};
    localparam [31:0]  DEFAULT_OUTPUT   = 32'h{default_out:08X};
    localparam [31:0]  NIN_MASK         = 32'h{nin_mask:08X};

    wire                        S_AXI_AWREADY;
    wire                        S_AXI_WREADY;
    wire                        S_AXI_BVALID;
    wire [1:0]                  S_AXI_BRESP;
    wire                        S_AXI_ARREADY;
    wire                        S_AXI_RVALID;
    wire [31:0]                 S_AXI_RDATA;
    wire [1:0]                  S_AXI_RRESP;
    wire [NOUT-1:0]             o_gpio;
    wire                        o_int;

    // GHDL elaborates `axilgpio` with the selected -g generics and exact entity port names.
    axilgpio u_dut (
        .S_AXI_ACLK    (S_AXI_ACLK),
        .S_AXI_ARESETN (S_AXI_ARESETN),
        .S_AXI_AWVALID (S_AXI_AWVALID),
        .S_AXI_AWREADY (S_AXI_AWREADY),
        .S_AXI_AWADDR  (S_AXI_AWADDR),
        .S_AXI_AWPROT  (S_AXI_AWPROT),
        .S_AXI_WVALID  (S_AXI_WVALID),
        .S_AXI_WREADY  (S_AXI_WREADY),
        .S_AXI_WDATA   (S_AXI_WDATA),
        .S_AXI_WSTRB   (S_AXI_WSTRB),
        .S_AXI_BVALID  (S_AXI_BVALID),
        .S_AXI_BREADY  (S_AXI_BREADY),
        .S_AXI_BRESP   (S_AXI_BRESP),
        .S_AXI_ARVALID (S_AXI_ARVALID),
        .S_AXI_ARREADY (S_AXI_ARREADY),
        .S_AXI_ARADDR  (S_AXI_ARADDR),
        .S_AXI_ARPROT  (S_AXI_ARPROT),
        .S_AXI_RVALID  (S_AXI_RVALID),
        .S_AXI_RREADY  (S_AXI_RREADY),
        .S_AXI_RDATA   (S_AXI_RDATA),
        .S_AXI_RRESP   (S_AXI_RRESP),
        .o_gpio        (o_gpio),
        .i_gpio        (i_gpio),
        .o_int         (o_int)
    );

    localparam F_AXIL_LGDEPTH = 4;
    wire [F_AXIL_LGDEPTH-1:0] faxil_rd_outstanding;
    wire [F_AXIL_LGDEPTH-1:0] faxil_wr_outstanding;
    wire [F_AXIL_LGDEPTH-1:0] faxil_awr_outstanding;

    faxil_slave #(
        .C_AXI_DATA_WIDTH   (32),
        .C_AXI_ADDR_WIDTH   (C_AXI_ADDR_WIDTH),
        .F_OPT_BRESP        (1'b0),
        .F_OPT_RRESP        (1'b0),
        .F_OPT_ASSUME_RESET (1'b1),
        .F_OPT_NO_RESET     (1'b1),
        .F_OPT_ASYNC_RESET  (1'b1),
        .F_OPT_INITIAL      (1'b0),
        .F_OPT_COVER_BURST  (4),
        .F_LGDEPTH          (F_AXIL_LGDEPTH),
        .F_AXI_MAXWAIT      (3),
        .F_AXI_MAXDELAY     (3),
        .F_AXI_MAXRSTALL    (5)
    ) u_faxil (
        .i_clk                  (S_AXI_ACLK),
        .i_axi_reset_n          (S_AXI_ARESETN),
        .i_axi_awvalid          (S_AXI_AWVALID),
        .i_axi_awready          (S_AXI_AWREADY),
        .i_axi_awaddr           (S_AXI_AWADDR),
        .i_axi_awprot           (S_AXI_AWPROT),
        .i_axi_wvalid           (S_AXI_WVALID),
        .i_axi_wready           (S_AXI_WREADY),
        .i_axi_wdata            (S_AXI_WDATA),
        .i_axi_wstrb            (S_AXI_WSTRB),
        .i_axi_bvalid           (S_AXI_BVALID),
        .i_axi_bready           (S_AXI_BREADY),
        .i_axi_bresp            (S_AXI_BRESP),
        .i_axi_arvalid          (S_AXI_ARVALID),
        .i_axi_arready          (S_AXI_ARREADY),
        .i_axi_araddr           (S_AXI_ARADDR),
        .i_axi_arprot           (S_AXI_ARPROT),
        .i_axi_rvalid           (S_AXI_RVALID),
        .i_axi_rready           (S_AXI_RREADY),
        .i_axi_rdata            (S_AXI_RDATA),
        .i_axi_rresp            (S_AXI_RRESP),
        .f_axi_rd_outstanding   (faxil_rd_outstanding),
        .f_axi_wr_outstanding   (faxil_wr_outstanding),
        .f_axi_awr_outstanding  (faxil_awr_outstanding)
    );

    // ------------------------------------------------------------------------
    // F3 induction invariants (guarded by S_AXI_ARESETN because the DUT resets
    // asynchronously while faxil_slave's counters reset synchronously).
    // ------------------------------------------------------------------------
    always @(*)
    if (S_AXI_ARESETN) begin
        if (OPT_SKIDBUFFER) begin
            assert(faxil_awr_outstanding == (S_AXI_BVALID ? 1 : 0)
                + (S_AXI_AWREADY ? 0 : 1));
            assert(faxil_wr_outstanding  == (S_AXI_BVALID ? 1 : 0)
                + (S_AXI_WREADY  ? 0 : 1));
            assert(faxil_rd_outstanding  == (S_AXI_RVALID ? 1 : 0)
                + (S_AXI_ARREADY ? 0 : 1));
        end else begin
            assert(faxil_wr_outstanding  == (S_AXI_BVALID ? 1 : 0));
            assert(faxil_awr_outstanding == faxil_wr_outstanding);
            assert(faxil_rd_outstanding  == (S_AXI_RVALID ? 1 : 0));
            assert(S_AXI_AWREADY == S_AXI_WREADY);
            assert(S_AXI_ARREADY == !S_AXI_RVALID);
            if (S_AXI_AWREADY) begin
                assert(S_AXI_AWVALID);
                assert(S_AXI_WVALID);
            end
        end
    end

    // OPT_LOWPOWER and async reset pin checks
    always @(*) begin
        if (OPT_LOWPOWER && !S_AXI_RVALID)
            assert(S_AXI_RDATA == 32'h0);
        if (!S_AXI_ARESETN) begin
            assert(o_gpio == DEFAULT_OUTPUT[NOUT-1:0]);
            assert(o_int  == 1'b0);
        end
        if (NIN == 0)
            assert(o_int == 1'b0);
    end

    // ------------------------------------------------------------------------
    // Port-level commit detection and skid-buffer payload tracking
    // ------------------------------------------------------------------------
    reg [1:0] f_past = 2'b00;
    always @(posedge S_AXI_ACLK)
        f_past <= {{f_past[0], 1'b1}};
    wire f_past_valid  = f_past[0];
    wire f_past2_valid = f_past[1];

    wire f_awskd_valid = S_AXI_AWVALID || !S_AXI_AWREADY;
    wire f_wskd_valid  = S_AXI_WVALID  || !S_AXI_WREADY;
    wire f_arskd_valid = S_AXI_ARVALID || !S_AXI_ARREADY;

    wire f_wc = S_AXI_ARESETN && (OPT_SKIDBUFFER
        ? (f_awskd_valid && f_wskd_valid && (!S_AXI_BVALID || S_AXI_BREADY))
        : (S_AXI_AWVALID && S_AXI_AWREADY));
    wire f_rc = S_AXI_ARESETN && (OPT_SKIDBUFFER
        ? (f_arskd_valid && (!S_AXI_RVALID || S_AXI_RREADY))
        : (S_AXI_ARVALID && S_AXI_ARREADY));

    localparam integer K_W = 4;
    localparam integer K_R = 6;

    reg [K_W-1:0] h_aw_v;
    reg [K_W-1:0] h_w_v;
    reg [K_R-1:0] h_ar_v;

    reg [C_AXI_ADDR_WIDTH-1:0] h_aw_a [0:K_W-1];
    reg [31:0]                 h_w_d  [0:K_W-1];
    reg [3:0]                  h_w_s  [0:K_W-1];
    reg [C_AXI_ADDR_WIDTH-1:0] h_ar_a [0:K_R-1];

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)
    if (!S_AXI_ARESETN) begin
        h_aw_v <= {{K_W{{1'b0}}}};
        h_w_v  <= {{K_W{{1'b0}}}};
        h_ar_v <= {{K_R{{1'b0}}}};
    end else begin
        if (f_wc) begin
            h_aw_v <= {{K_W{{1'b0}}}};
            h_w_v  <= {{K_W{{1'b0}}}};
        end else begin
            h_aw_v <= {{h_aw_v[K_W-2:0], (S_AXI_AWVALID && S_AXI_AWREADY)}};
            h_w_v  <= {{h_w_v[K_W-2:0],  (S_AXI_WVALID  && S_AXI_WREADY)}};
        end
        if (f_rc)
            h_ar_v <= {{K_R{{1'b0}}}};
        else
            h_ar_v <= {{h_ar_v[K_R-2:0], (S_AXI_ARVALID && S_AXI_ARREADY)}};
    end

    integer si;
    always @(posedge S_AXI_ACLK) begin
        h_aw_a[0] <= S_AXI_AWADDR;
        h_w_d[0]  <= S_AXI_WDATA;
        h_w_s[0]  <= S_AXI_WSTRB;
        h_ar_a[0] <= S_AXI_ARADDR;
        for (si = 1; si < K_W; si = si + 1) begin
            h_aw_a[si] <= h_aw_a[si-1];
            h_w_d[si]  <= h_w_d[si-1];
            h_w_s[si]  <= h_w_s[si-1];
        end
        for (si = 1; si < K_R; si = si + 1)
            h_ar_a[si] <= h_ar_a[si-1];
    end

    wire f_aw_direct = !OPT_SKIDBUFFER || S_AXI_AWREADY;
    wire f_w_direct  = !OPT_SKIDBUFFER || S_AXI_WREADY;
    wire f_ar_direct = !OPT_SKIDBUFFER || S_AXI_ARREADY;

    wire f_aw_known  = f_aw_direct || (|h_aw_v);
    wire f_w_known   = f_w_direct  || (|h_w_v);
    wire f_ar_known  = f_ar_direct || (|h_ar_v);

    reg [C_AXI_ADDR_WIDTH-1:0] f_waddr;
    reg [31:0]                 f_wdata;
    reg [3:0]                  f_wstrb;
    reg [C_AXI_ADDR_WIDTH-1:0] f_raddr;
    integer mi;
    always @(*) begin
        f_waddr = S_AXI_AWADDR;
        if (!f_aw_direct) begin
            for (mi = 0; mi < K_W; mi = mi + 1)
                if (h_aw_v[mi])
                    f_waddr = h_aw_a[mi];
        end
        f_wdata = S_AXI_WDATA;
        f_wstrb = S_AXI_WSTRB;
        if (!f_w_direct) begin
            for (mi = 0; mi < K_W; mi = mi + 1)
                if (h_w_v[mi]) begin
                    f_wdata = h_w_d[mi];
                    f_wstrb = h_w_s[mi];
                end
        end
        f_raddr = S_AXI_ARADDR;
        if (!f_ar_direct) begin
            for (mi = 0; mi < K_R; mi = mi + 1)
                if (h_ar_v[mi])
                    f_raddr = h_ar_a[mi];
        end
    end

    wire [2:0] f_wsel = {{ (NIN > 0) ? f_waddr[4] : 1'b0, f_waddr[3:2] }};
    wire [2:0] f_rsel = {{ (NIN > 0) ? f_raddr[4] : 1'b0, f_raddr[3:2] }};

    // ------------------------------------------------------------------------
    // Register-level assertions: output GPIO (LOAD / SET / CLEAR / TOGGLE)
    // ------------------------------------------------------------------------
    reg [31:0] f_cur_gpio;
    always @(*) begin
        f_cur_gpio = 32'h0;
        f_cur_gpio[NOUT-1:0] = o_gpio;
    end

    wire [31:0] f_wstrb_exp = {{
        {{8{{f_wstrb[3]}}}},
        {{8{{f_wstrb[2]}}}},
        {{8{{f_wstrb[1]}}}},
        {{8{{f_wstrb[0]}}}}
    }};

    reg [31:0] f_exp_gpio_32;
    always @(*) begin
        f_exp_gpio_32 = f_cur_gpio;
        case (f_wsel)
            3'b000: f_exp_gpio_32 = (f_cur_gpio & ~f_wstrb_exp) | (f_wdata & f_wstrb_exp);
            3'b001: f_exp_gpio_32 = f_cur_gpio | (f_wdata & f_wstrb_exp);
            3'b010: f_exp_gpio_32 = f_cur_gpio & ~(f_wdata & f_wstrb_exp);
            3'b011: f_exp_gpio_32 = f_cur_gpio ^ (f_wdata & f_wstrb_exp);
            default: f_exp_gpio_32 = f_cur_gpio;
        endcase
    end

    always @(posedge S_AXI_ACLK)
    if (f_past_valid && S_AXI_ARESETN) begin
        if (!$past(S_AXI_ARESETN))
            assert(o_gpio == DEFAULT_OUTPUT[NOUT-1:0]);
        else if ($past(f_wc)) begin
            if ($past(f_aw_known && f_w_known))
                assert(o_gpio == $past(f_exp_gpio_32[NOUT-1:0]));
        end else
            assert(o_gpio == $past(o_gpio));
    end

    // Reads of output registers (0..3, and 4..7 when NIN == 0)
    always @(posedge S_AXI_ACLK)
    if (f_past_valid && S_AXI_ARESETN && $past(S_AXI_ARESETN) && $past(f_rc)) begin
        assert(S_AXI_RVALID);
        if ($past(f_ar_known) && !$past(f_rsel[2]))
            assert(S_AXI_RDATA == $past(f_cur_gpio));
    end

    // ------------------------------------------------------------------------
    // Input CDC, change detection (W1C), interrupt mask, and input reads
    // ------------------------------------------------------------------------
    generate if (NIN > 0) begin : GEN_INPUT_CHECKS
        reg [NIN-1:0] m_q_gpio;
        reg [NIN-1:0] m_qq_gpio;
        reg [NIN-1:0] m_last_gpio;

        always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN)
        if (!S_AXI_ARESETN) begin
            m_q_gpio    <= {{NIN{{1'b0}}}};
            m_qq_gpio   <= {{NIN{{1'b0}}}};
            m_last_gpio <= {{NIN{{1'b0}}}};
        end else begin
            m_q_gpio    <= i_gpio[NIN-1:0];
            m_qq_gpio   <= m_q_gpio;
            m_last_gpio <= m_qq_gpio;
        end

        wire [NIN-1:0] f_edge = m_last_gpio ^ m_qq_gpio;

        reg [31:0] f_exp_indata;
        always @(*) begin
            f_exp_indata = 32'h0;
            f_exp_indata[NIN-1:0] = m_qq_gpio;
        end

        wire f_addr_is_chg  = (f_waddr[C_AXI_ADDR_WIDTH-1:2] == {aw - 2}'d5);
        wire f_addr_is_mask = (f_waddr[C_AXI_ADDR_WIDTH-1:2] == {aw - 2}'d6);

        reg [NIN-1:0] f_w1c_clr;
        integer ik;
        always @(*) begin
            f_w1c_clr = {{NIN{{1'b0}}}};
            if (f_wc && f_aw_known && f_w_known && f_addr_is_chg) begin
                for (ik = 0; ik < NIN; ik = ik + 1)
                    f_w1c_clr[ik] = f_wstrb[ik / 8] && f_wdata[ik];
            end
        end

        wire f_mask_wr = f_wc && f_aw_known && f_w_known && f_addr_is_mask;

        // 1-cycle delayed read checks (IN_DATA, INT_ACTIVE, upper unused bits)
        always @(posedge S_AXI_ACLK)
        if (f_past_valid && S_AXI_ARESETN && $past(S_AXI_ARESETN) && $past(f_rc && f_ar_known)) begin
            if ($past(f_rsel) == 3'b100)
                assert(S_AXI_RDATA == $past(f_exp_indata));
            if ($past(f_rsel) == 3'b111)
                assert(o_int == (|S_AXI_RDATA));
            if ($past(f_rsel[2]) && (NIN < 32))
                assert((S_AXI_RDATA & ~NIN_MASK) == 32'h0);
        end

        // 2-cycle finite-history checks (reset state, edge->CHANGED, W1C, INT_MASK)
        always @(posedge S_AXI_ACLK)
        if (f_past2_valid && S_AXI_ARESETN && $past(S_AXI_ARESETN)) begin
            if (!$past(S_AXI_ARESETN, 2)) begin
                assert(o_int == 1'b0);
                if ($past(f_rc && f_ar_known) && $past(f_rsel[2]) && ($past(f_rsel) != 3'b100))
                    assert(S_AXI_RDATA == 32'h0);
            end else begin
                // Any input edge at t-2 sets CHANGED by t-1 (read back at t)
                if ($past(f_rc && f_ar_known && (f_rsel == 3'b101)))
                    assert((S_AXI_RDATA[NIN-1:0] & $past(f_edge, 2)) == $past(f_edge, 2));

                // W1C clear on CHANGED at t-2 without simultaneous edge clears bits by t-1
                if ($past(f_rc && f_ar_known && (f_rsel == 3'b101)))
                    assert((S_AXI_RDATA[NIN-1:0] & ($past(f_w1c_clr, 2) & ~$past(f_edge, 2))) == {{NIN{{1'b0}}}});

                if (($past(f_w1c_clr, 2) & ~$past(f_edge, 2)) == {{NIN{{1'b1}}}})
                    assert(o_int == 1'b0);

                // Write to INT_MASK at t-2 updates mask by t-1 and controls o_int by t
                if ($past(f_mask_wr, 2)) begin
                    if ($past(f_rc && f_ar_known && (f_rsel == 3'b110)))
                        assert((S_AXI_RDATA & $past(f_wstrb_exp & NIN_MASK, 2))
                               == $past(f_wdata & f_wstrb_exp & NIN_MASK, 2));
                    if ($past((f_wstrb_exp & NIN_MASK) == NIN_MASK, 2)) begin
                        if ($past((f_wdata & NIN_MASK) == 32'h0, 2))
                            assert(o_int == 1'b0);
                        if ($past(f_rc && f_ar_known && (f_rsel == 3'b111)))
                            assert((S_AXI_RDATA & ~$past(f_wdata & NIN_MASK, 2)) == 32'h0);
                    end
                    if ($past((f_wdata[NIN-1:0] & f_wstrb_exp[NIN-1:0] & f_edge) != {{NIN{{1'b0}}}}, 2))
                        assert(o_int == 1'b1);
                end
            end
        end

        // Cover interrupt rise and clear
        always @(posedge S_AXI_ACLK)
        if (f_past_valid && S_AXI_ARESETN) begin
            cover(o_int);
            if ($past(S_AXI_ARESETN))
                cover($fell(o_int));
        end
    end endgenerate

    // Cover write and read completions and output modification
    always @(posedge S_AXI_ACLK)
    if (S_AXI_ARESETN) begin
        cover(S_AXI_BVALID && S_AXI_BREADY);
        cover(S_AXI_RVALID && S_AXI_RREADY);
        cover(S_AXI_BVALID && S_AXI_BREADY && S_AXI_RVALID && S_AXI_RREADY);
        cover(o_gpio != DEFAULT_OUTPUT[NOUT-1:0]);
    end
endmodule
`default_nettype wire
"""


def _sby_text(params, mode, depth):
    gen = hdlproof._generics(params)
    gen_part = f"{gen} " if gen else ""
    return "\n".join([
        "[options]",
        f"mode {mode}",
        f"depth {depth}",
        "",
        "[engines]",
        "smtbmc yices",
        "",
        "[script]",
        "plugin -i ghdl",
        f"ghdl --std=93c {gen_part}skidbuffer.vhd axilgpio.vhd -e axilgpio",
        "read_verilog -sv faxil_slave.v",
        "read_verilog -sv -formal harness.v",
        "prep -top axilgpio_v5_top -flatten",
        "async2sync",
        "",
        "[files]",
        "skidbuffer.vhd",
        "axilgpio.vhd",
        "faxil_slave.v",
        "harness.v",
        "",
    ])


def check(params=None, *, mode="prove", depth=None, core_file=None, timeout=1800, tries=3):
    """Run SymbiYosys V5 (`prove` or `cover`) on `axilgpio.vhd` for one parameter set."""
    params = params or {}
    if depth is None:
        depth = PROVE_DEPTH if mode == "prove" else COVER_DEPTH

    log = ""
    t0 = time.time()
    for _ in range(tries):
        with tempfile.TemporaryDirectory(prefix="axilgpio_v5_sby_") as work:
            shutil.copy2(SKID, os.path.join(work, "skidbuffer.vhd"))
            shutil.copy2(core_file or CORE, os.path.join(work, "axilgpio.vhd"))
            shutil.copy2(FAXIL_SLAVE, os.path.join(work, "faxil_slave.v"))
            with open(os.path.join(work, "harness.v"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(_harness_verilog(params))
            with open(os.path.join(work, "v5.sby"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(_sby_text(params, mode, depth))

            try:
                proc = subprocess.run(
                    ["sby", "-f", "v5.sby"],
                    cwd=work,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                log = proc.stdout + proc.stderr
            except subprocess.TimeoutExpired as exc:
                out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
                log = out + err + "\nTIMEOUT"
                break

            if "GHDL Bug occurred" not in log:
                break

    status = (
        "PASS" if re.search(r"DONE \(PASS", log)
        else "FAIL" if re.search(r"DONE \(FAIL", log)
        else "ERROR"
    )
    return {
        "ok": status == "PASS",
        "status": status,
        "mode": mode,
        "depth": depth,
        "seconds": time.time() - t0,
        "log": log,
    }


def check_mutation(mut, timeout=600):
    """Apply one mutation from MUTATIONS to a temp copy of axilgpio.vhd and run V5 prove."""
    mid, pidx, old, new, desc = mut
    src = open(CORE, encoding="utf-8").read().replace("\r\n", "\n")
    count = src.count(old)
    if count != 1:
        return {
            "id": mid,
            "ok": False,
            "status": "ERROR",
            "seconds": 0.0,
            "desc": desc,
            "log": f"mutation anchor count={count}, expected 1",
        }
    with tempfile.TemporaryDirectory(prefix=f"axilgpio_mut_{mid}_") as tmp:
        mutant = os.path.join(tmp, "axilgpio.vhd")
        with open(mutant, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(src.replace(old, new))
        r = check(PARAMS[pidx], mode="prove", core_file=mutant, timeout=timeout)
        r["id"] = mid
        r["desc"] = desc
        return r


def label(params):
    return hdlproof.format_label(params, hex_keys=("DEFAULT_OUTPUT",)) or "defaults"


def main(argv):
    ap = argparse.ArgumentParser(description="V5 AXI4-Lite formal proof of axilgpio.vhd")
    ap.add_argument("indices", nargs="*", type=int, help="Parameter set indices (0..5); default all")
    ap.add_argument("--mode", choices=("prove", "cover", "both"), default="both")
    ap.add_argument("--depth", type=int, default=None)
    ap.add_argument("--mutations", action="store_true", help="Run mutation tests instead of (or with) sets")
    ap.add_argument("--jobs", type=int, default=1, help="Parallel SBY jobs (clamped to 1..2)")
    args = ap.parse_args(argv)

    jobs = max(1, min(args.jobs, 2))
    bad = 0

    if args.mutations:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(check_mutation, MUTATIONS))
        for r in results:
            caught = r["status"] == "FAIL"
            print(f"[mut:{r['id']}] {r['status']} ({r['seconds']:.1f} s) | {r['desc']}", flush=True)
            if not caught:
                bad += 1
                print(r["log"][-2000:], flush=True)
        return 1 if bad else 0

    indices = args.indices or list(range(len(PARAMS)))
    modes = ("prove", "cover") if args.mode == "both" else (args.mode,)
    tasks = [(i, m) for i in indices for m in modes]

    def _run_task(item):
        i, m = item
        return i, m, check(PARAMS[i], mode=m, depth=args.depth)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i, m, r in pool.map(_run_task, tasks):
            print(
                f"[{i}] {m:5s} d={r['depth']} {label(PARAMS[i])}: {r['status']} ({r['seconds']:.1f} s)",
                flush=True,
            )
            if not r["ok"]:
                bad += 1
                print(r["log"][-3000:], flush=True)

    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
