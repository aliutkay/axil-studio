#!/usr/bin/env python3
"""V2 / wrapper equivalence proof for axiluart_phy_pk (roadmap step 1.3).

Proves with SymbiYosys + Yosys GHDL plugin that `axiluart_phy_pk.vhd` (the packed
VHDL-93 wrapper) behaves identically to instantiating `axiluart_phy.vhd` directly
while forwarding all 9 generics unchanged, across the defaults and non-default
generic sets. Also checks strict VHDL-93 elaboration with GHDL and Yosys
synthesis FF counts (`axiluart_phy_pk` vs `axiluart_phy`).

Usage (WSL with oss-cad-suite on PATH):
    tabbypy3 ips/uart/vhdl/verif/pk_equiv.py
    tabbypy3 ips/uart/vhdl/verif/pk_equiv.py defaults max_fifo_flow
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VHDL = os.path.dirname(HERE)
IP = os.path.dirname(VHDL)
ROOT = os.path.dirname(os.path.dirname(IP))
COMMON = os.path.join(ROOT, "hdl", "vhdl", "common")
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import hdlproof  # noqa: E402
from hdlproof import B, N, U  # noqa: E402

ORDER_CORE = [
    "skidbuffer.vhd",
    "ufifo.vhd",
    "rxuart.vhd",
    "txuart_v2.vhd",
    "axiluart_v2.vhd",
    "uart_phy_adapter.vhd",
    "axiluart_phy.vhd",
]
ORDER_PK = ORDER_CORE + ["axiluart_phy_pk.vhd"]


def _src_path(name):
    return os.path.join(COMMON if name == "skidbuffer.vhd" else VHDL, name)

PARAM_SETS = [
    ("defaults", {}),
    (
        "min_fifo_rx_only_no_dere",
        {
            "INITIAL_SETUP": U(0x3700_0008, 31),
            "LGFLEN": N(2),
            "HAS_TX": B(0),
            "HAS_RX": B(1),
            "HAS_DE": B(0),
            "HAS_RE": B(0),
            "HAS_FLOW": B(0),
            "DEF_CTRL": U(0x0000_00FF, 32),
            "DEF_TIMING": U(0x0000_0000, 32),
        },
    ),
    (
        "max_fifo_flow",
        {
            "INITIAL_SETUP": U(0x0000_0019, 31),
            "LGFLEN": N(10),
            "HAS_TX": B(1),
            "HAS_RX": B(1),
            "HAS_DE": B(1),
            "HAS_RE": B(1),
            "HAS_FLOW": B(1),
            "DEF_CTRL": U(0x0000_00C6, 32),
            "DEF_TIMING": U(0x0001_0002, 32),
        },
    ),
    (
        "tx_only_flow",
        {
            "INITIAL_SETUP": U(0x4000_0010, 31),
            "LGFLEN": N(6),
            "HAS_TX": B(1),
            "HAS_RX": B(0),
            "HAS_DE": B(1),
            "HAS_RE": B(0),
            "HAS_FLOW": B(1),
            "DEF_CTRL": U(0x0000_0046, 32),
            "DEF_TIMING": U(0x0010_0008, 32),
        },
    ),
    (
        "high_bits_setup_ctrl_timing",
        {
            "INITIAL_SETUP": U(0x7F12_3456, 31),
            "LGFLEN": N(5),
            "HAS_TX": B(1),
            "HAS_RX": B(1),
            "HAS_DE": B(0),
            "HAS_RE": B(1),
            "HAS_FLOW": B(1),
            "DEF_CTRL": U(0x8000_00CF, 32),
            "DEF_TIMING": U(0xFEDC_BA98, 32),
        },
    ),
    (
        "ttl_no_dere_lgflen8",
        {
            "INITIAL_SETUP": U(0x4000_01B2, 31),
            "LGFLEN": N(8),
            "HAS_TX": B(1),
            "HAS_RX": B(1),
            "HAS_DE": B(0),
            "HAS_RE": B(0),
            "HAS_FLOW": B(0),
            "DEF_CTRL": U(0x0000_00C0, 32),
            "DEF_TIMING": U(0x0000_0000, 32),
        },
    ),
]


def have_sby():
    """Return True if SymbiYosys (`sby`) is available on PATH."""
    return bool(shutil.which("sby"))


def have_ghdl():
    """Return True if `ghdl` is available on PATH."""
    return bool(shutil.which("ghdl"))


def have_ghdl_plugin():
    """Return True if Yosys with the GHDL plugin (`yosys -m ghdl`) is available."""
    return hdlproof.have_ghdl_plugin()


def _vhdl_literal(val):
    """Format an hdlproof parameter tuple (B/N/U) as a VHDL-93 literal."""
    raw, ghdl_str = val
    if ghdl_str in ("true", "false"):
        return ghdl_str
    if isinstance(raw, int) and ghdl_str != str(raw) and all(c in "01" for c in ghdl_str):
        return f'"{ghdl_str}"'
    return ghdl_str


def _miter_wrap_vhd():
    """VHDL-93 wrapper instantiating both axiluart_phy and axiluart_phy_pk with shared generics."""
    return """\
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity pk_miter_wrap is
    generic (
        INITIAL_SETUP : std_logic_vector(30 downto 0) := std_logic_vector(to_unsigned(434, 31));
        LGFLEN        : integer range 2 to 10 := 4;
        HAS_TX        : boolean  := true;
        HAS_RX        : boolean  := true;
        HAS_DE        : boolean  := true;
        HAS_RE        : boolean  := true;
        HAS_FLOW      : boolean  := false;
        DEF_CTRL      : std_logic_vector(31 downto 0) := x"000000C2";
        DEF_TIMING    : std_logic_vector(31 downto 0) := x"00FA0032"
    );
    port (
        s_axi_aclk    : in  std_logic;
        s_axi_aresetn : in  std_logic;
        i_rxd         : in  std_logic;
        i_cts_n       : in  std_logic;

        -- Direct axiluart_phy ports
        d_awvalid     : in  std_logic;
        d_awready     : out std_logic;
        d_awaddr      : in  std_logic_vector(4 downto 0);
        d_awprot      : in  std_logic_vector(2 downto 0);
        d_wvalid      : in  std_logic;
        d_wready      : out std_logic;
        d_wdata       : in  std_logic_vector(31 downto 0);
        d_wstrb       : in  std_logic_vector(3 downto 0);
        d_bvalid      : out std_logic;
        d_bready      : in  std_logic;
        d_bresp       : out std_logic_vector(1 downto 0);
        d_arvalid     : in  std_logic;
        d_arready     : out std_logic;
        d_araddr      : in  std_logic_vector(4 downto 0);
        d_arprot      : in  std_logic_vector(2 downto 0);
        d_rvalid      : out std_logic;
        d_rready      : in  std_logic;
        d_rdata       : out std_logic_vector(31 downto 0);
        d_rresp       : out std_logic_vector(1 downto 0);
        d_txd         : out std_logic;
        d_de          : out std_logic;
        d_re_n        : out std_logic;
        d_rts_n       : out std_logic;
        d_rx_int      : out std_logic;
        d_tx_int      : out std_logic;
        d_rxfifo_int  : out std_logic;
        d_txfifo_int  : out std_logic;

        -- Packed axiluart_phy_pk ports
        p_slave_axi_req : in  std_logic_vector(110 downto 0);
        p_slave_axi_rsp : out std_logic_vector(40 downto 0);
        p_txd           : out std_logic;
        p_de            : out std_logic;
        p_re_n          : out std_logic;
        p_rts_n         : out std_logic;
        p_rx_int        : out std_logic;
        p_tx_int        : out std_logic;
        p_rxfifo_int    : out std_logic;
        p_txfifo_int    : out std_logic
    );
end entity pk_miter_wrap;

architecture rtl of pk_miter_wrap is
begin

    u_direct : entity work.axiluart_phy
        generic map (
            INITIAL_SETUP => INITIAL_SETUP,
            LGFLEN        => LGFLEN,
            HAS_TX        => HAS_TX,
            HAS_RX        => HAS_RX,
            HAS_DE        => HAS_DE,
            HAS_RE        => HAS_RE,
            HAS_FLOW      => HAS_FLOW,
            DEF_CTRL      => DEF_CTRL,
            DEF_TIMING    => DEF_TIMING
        )
        port map (
            S_AXI_ACLK        => s_axi_aclk,
            S_AXI_ARESETN     => s_axi_aresetn,
            S_AXI_AWVALID     => d_awvalid,
            S_AXI_AWREADY     => d_awready,
            S_AXI_AWADDR      => d_awaddr,
            S_AXI_AWPROT      => d_awprot,
            S_AXI_WVALID      => d_wvalid,
            S_AXI_WREADY      => d_wready,
            S_AXI_WDATA       => d_wdata,
            S_AXI_WSTRB       => d_wstrb,
            S_AXI_BVALID      => d_bvalid,
            S_AXI_BREADY      => d_bready,
            S_AXI_BRESP       => d_bresp,
            S_AXI_ARVALID     => d_arvalid,
            S_AXI_ARREADY     => d_arready,
            S_AXI_ARADDR      => d_araddr,
            S_AXI_ARPROT      => d_arprot,
            S_AXI_RVALID      => d_rvalid,
            S_AXI_RREADY      => d_rready,
            S_AXI_RDATA       => d_rdata,
            S_AXI_RRESP       => d_rresp,
            o_txd             => d_txd,
            i_rxd             => i_rxd,
            o_de              => d_de,
            o_re_n            => d_re_n,
            o_rts_n           => d_rts_n,
            i_cts_n           => i_cts_n,
            o_uart_rx_int     => d_rx_int,
            o_uart_tx_int     => d_tx_int,
            o_uart_rxfifo_int => d_rxfifo_int,
            o_uart_txfifo_int => d_txfifo_int
        );

    u_pk : entity work.axiluart_phy_pk
        generic map (
            INITIAL_SETUP => INITIAL_SETUP,
            LGFLEN        => LGFLEN,
            HAS_TX        => HAS_TX,
            HAS_RX        => HAS_RX,
            HAS_DE        => HAS_DE,
            HAS_RE        => HAS_RE,
            HAS_FLOW      => HAS_FLOW,
            DEF_CTRL      => DEF_CTRL,
            DEF_TIMING    => DEF_TIMING
        )
        port map (
            S_AXI_ACLK        => s_axi_aclk,
            S_AXI_ARESETN     => s_axi_aresetn,
            o_txd             => p_txd,
            i_rxd             => i_rxd,
            o_de              => p_de,
            o_re_n            => p_re_n,
            o_rts_n           => p_rts_n,
            i_cts_n           => i_cts_n,
            o_uart_rx_int     => p_rx_int,
            o_uart_tx_int     => p_tx_int,
            o_uart_rxfifo_int => p_rxfifo_int,
            o_uart_txfifo_int => p_txfifo_int,
            SLAVE_AXI_REQ     => p_slave_axi_req,
            SLAVE_AXI_RSP     => p_slave_axi_rsp
        );

end architecture rtl;
"""


def _miter_sv():
    """SystemVerilog formal miter packing/unpacking AXI signals and asserting equal outputs."""
    return """\
module pk_miter (
    input  wire        s_axi_aclk,
    input  wire        s_axi_aresetn,
    input  wire        i_rxd,
    input  wire        i_cts_n,
    input  wire [31:0] awaddr_full,
    input  wire [2:0]  awprot,
    input  wire        awvalid,
    input  wire [31:0] wdata,
    input  wire [3:0]  wstrb,
    input  wire        wvalid,
    input  wire        bready,
    input  wire [31:0] araddr_full,
    input  wire [2:0]  arprot,
    input  wire        arvalid,
    input  wire        rready
);

    wire [110:0] pk_req = {
        awaddr_full, awprot, awvalid,
        wdata, wstrb, wvalid, bready,
        araddr_full, arprot, arvalid, rready
    };
    wire [40:0] pk_rsp;

    wire        d_awready, d_wready, d_bvalid, d_arready, d_rvalid;
    wire [1:0]  d_bresp, d_rresp;
    wire [31:0] d_rdata;
    wire        d_txd, d_de, d_re_n, d_rts_n;
    wire        d_rx_int, d_tx_int, d_rxfifo_int, d_txfifo_int;

    wire        p_txd, p_de, p_re_n, p_rts_n;
    wire        p_rx_int, p_tx_int, p_rxfifo_int, p_txfifo_int;

    pk_miter_wrap u_dut (
        .s_axi_aclk    (s_axi_aclk),
        .s_axi_aresetn (s_axi_aresetn),
        .i_rxd         (i_rxd),
        .i_cts_n       (i_cts_n),
        .d_awvalid     (awvalid),
        .d_awready     (d_awready),
        .d_awaddr      (awaddr_full[4:0]),
        .d_awprot      (awprot),
        .d_wvalid      (wvalid),
        .d_wready      (d_wready),
        .d_wdata       (wdata),
        .d_wstrb       (wstrb),
        .d_bvalid      (d_bvalid),
        .d_bready      (bready),
        .d_bresp       (d_bresp),
        .d_arvalid     (arvalid),
        .d_arready     (d_arready),
        .d_araddr      (araddr_full[4:0]),
        .d_arprot      (arprot),
        .d_rvalid      (d_rvalid),
        .d_rready      (rready),
        .d_rdata       (d_rdata),
        .d_rresp       (d_rresp),
        .d_txd         (d_txd),
        .d_de          (d_de),
        .d_re_n        (d_re_n),
        .d_rts_n       (d_rts_n),
        .d_rx_int      (d_rx_int),
        .d_tx_int      (d_tx_int),
        .d_rxfifo_int  (d_rxfifo_int),
        .d_txfifo_int  (d_txfifo_int),
        .p_slave_axi_req (pk_req),
        .p_slave_axi_rsp (pk_rsp),
        .p_txd           (p_txd),
        .p_de            (p_de),
        .p_re_n          (p_re_n),
        .p_rts_n         (p_rts_n),
        .p_rx_int        (p_rx_int),
        .p_tx_int        (p_tx_int),
        .p_rxfifo_int    (p_rxfifo_int),
        .p_txfifo_int    (p_txfifo_int)
    );

    wire        p_awready;
    wire        p_wready;
    wire [1:0]  p_bresp;
    wire        p_bvalid;
    wire        p_arready;
    wire [31:0] p_rdata;
    wire [1:0]  p_rresp;
    wire        p_rvalid;
    assign {p_awready, p_wready, p_bresp, p_bvalid, p_arready, p_rdata, p_rresp, p_rvalid} = pk_rsp;

    always @(*) begin
        assert (d_awready    == p_awready);
        assert (d_wready     == p_wready);
        assert (d_bresp      == p_bresp);
        assert (d_bvalid     == p_bvalid);
        assert (d_arready    == p_arready);
        assert (d_rdata      == p_rdata);
        assert (d_rresp      == p_rresp);
        assert (d_rvalid     == p_rvalid);
        assert (d_txd        == p_txd);
        assert (d_de         == p_de);
        assert (d_re_n       == p_re_n);
        assert (d_rts_n      == p_rts_n);
        assert (d_rx_int     == p_rx_int);
        assert (d_tx_int     == p_tx_int);
        assert (d_rxfifo_int == p_rxfifo_int);
        assert (d_txfifo_int == p_txfifo_int);
    end

endmodule
"""


def _sby_text(params, mode, depth):
    gen = hdlproof._generics(params)
    gen_part = f"{gen} " if gen else ""
    vhdl_files = ORDER_PK + ["pk_miter_wrap.vhd"]
    files = vhdl_files + ["pk_miter.sv"]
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
        f"ghdl --std=93c {gen_part}{' '.join(vhdl_files)} -e pk_miter_wrap",
        "read_verilog -formal pk_miter.sv",
        "hierarchy -top pk_miter",
        "proc",
        "setattr -mod -set keep_hierarchy 1 axiluart_phy_Brtl_*",
        "flatten",
        "opt_clean",
        "opt_merge -share_all",
        "setattr -mod -unset keep_hierarchy *",
        "flatten",
        "prep -top pk_miter",
        "async2sync",
        "opt_clean",
        "",
        "[files]",
    ] + files + [""])


def check_sby(params=None, *, mode="prove", depth=12, timeout=600, pk_source=None, tries=3):
    """Run SymbiYosys miter proving axiluart_phy_pk equal to axiluart_phy."""
    params = params or {}
    with tempfile.TemporaryDirectory(prefix="uart_pk_sby_") as d:
        for f in ORDER_CORE:
            shutil.copy2(_src_path(f), os.path.join(d, f))
        pk_dst = os.path.join(d, "axiluart_phy_pk.vhd")
        if pk_source is None:
            shutil.copy2(os.path.join(VHDL, "axiluart_phy_pk.vhd"), pk_dst)
        else:
            with open(pk_dst, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(pk_source)
        with open(os.path.join(d, "pk_miter_wrap.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_miter_wrap_vhd())
        with open(os.path.join(d, "pk_miter.sv"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_miter_sv())
        with open(os.path.join(d, "pk_equiv.sby"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_sby_text(params, mode, depth))

        t0 = time.time()
        log = ""
        for _ in range(tries):
            try:
                p = subprocess.run(
                    ["sby", "-f", "pk_equiv.sby"],
                    cwd=d,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                log = p.stdout + p.stderr
            except subprocess.TimeoutExpired as e:
                out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
                err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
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
            "seconds": time.time() - t0,
            "log": log,
        }


def _tb_elab_vhd(params):
    """Tiny VHDL-93 test top instantiating axiluart_phy_pk with explicit generics."""
    if params:
        gmap = ",\n            ".join(f"{k} => {_vhdl_literal(v)}" for k, v in params.items())
        gen_block = f"        generic map (\n            {gmap}\n        )\n"
    else:
        gen_block = ""
    return f"""\
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity tb_pk_elab is
end entity tb_pk_elab;

architecture rtl of tb_pk_elab is
    signal req : std_logic_vector(110 downto 0) := (others => '0');
    signal rsp : std_logic_vector(40 downto 0);
    signal txd, de, re_n, rts_n, rx_int, tx_int, rxfifo_int, txfifo_int : std_logic;
begin
    u_dut : entity work.axiluart_phy_pk
{gen_block}        port map (
            S_AXI_ACLK        => '0',
            S_AXI_ARESETN     => '0',
            o_txd             => txd,
            i_rxd             => '1',
            o_de              => de,
            o_re_n            => re_n,
            o_rts_n           => rts_n,
            i_cts_n           => '0',
            o_uart_rx_int     => rx_int,
            o_uart_tx_int     => tx_int,
            o_uart_rxfifo_int => rxfifo_int,
            o_uart_txfifo_int => txfifo_int,
            SLAVE_AXI_REQ     => req,
            SLAVE_AXI_RSP     => rsp
        );
end architecture rtl;
"""


def check_elaborate(params=None, *, timeout=120):
    """Analyze and elaborate axiluart_phy_pk with GHDL (--std=93 -Wall) for `params`."""
    params = params or {}
    with tempfile.TemporaryDirectory(prefix="uart_pk_elab_") as d:
        files = [_src_path(f) for f in ORDER_PK]
        r = subprocess.run(
            ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={d}"] + files,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if r.returncode != 0 or r.stderr.strip():
            return {"ok": False, "stage": "analyze", "log": r.stdout + r.stderr}

        if not params:
            r = subprocess.run(
                ["ghdl", "-e", "--std=93", f"--workdir={d}", "axiluart_phy_pk"],
                cwd=d,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if r.returncode != 0 or r.stderr.strip():
                return {"ok": False, "stage": "elaborate_pk", "log": r.stdout + r.stderr}

        tb_path = os.path.join(d, "tb_pk_elab.vhd")
        with open(tb_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_tb_elab_vhd(params))

        r = subprocess.run(
            ["ghdl", "-a", "--std=93", "-Wall", f"--workdir={d}", tb_path],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if r.returncode != 0 or r.stderr.strip():
            return {"ok": False, "stage": "analyze_tb", "log": r.stdout + r.stderr}

        r = subprocess.run(
            ["ghdl", "-e", "--std=93", f"--workdir={d}", "tb_pk_elab"],
            cwd=d,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if r.returncode != 0 or r.stderr.strip():
            return {"ok": False, "stage": "elaborate_tb", "log": r.stdout + r.stderr}

        r = subprocess.run(
            ["ghdl", "-r", "--std=93", f"--workdir={d}", "tb_pk_elab", "--stop-delta=1"],
            cwd=d,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if r.returncode != 0 or r.stderr.strip():
            return {"ok": False, "stage": "run_tb", "log": r.stdout + r.stderr}

        return {"ok": True, "stage": "ok", "log": ""}


def check_synth(params=None, targets=hdlproof.DEFAULT_TARGETS):
    """Synthesize axiluart_phy and axiluart_phy_pk with Yosys + GHDL and compare FF counts."""
    params = params or {}
    with tempfile.TemporaryDirectory(prefix="uart_pk_synth_") as d:
        core_files = [_src_path(f) for f in ORDER_CORE]
        pk_files = [_src_path(f) for f in ORDER_PK]
        read_core = hdlproof._read_vhdl_cmd("axiluart_phy", core_files, params, d, "core")
        read_pk = hdlproof._read_vhdl_cmd("axiluart_phy_pk", pk_files, params, d, "pk")
        res = {"ok": True}
        for t in targets:
            core_s = hdlproof._synth_stats("axiluart_phy", read_core, d, "core", target=t)
            pk_s = hdlproof._synth_stats("axiluart_phy_pk", read_pk, d, "pk", target=t)
            res[f"core_{t}"] = core_s
            res[f"pk_{t}"] = pk_s
            if not core_s or not pk_s or core_s.get("FF") != pk_s.get("FF"):
                res["ok"] = False
        return res


def main(argv=None):
    names = set(argv or [])
    sets = [(n, p) for n, p in PARAM_SETS if not names or n in names]
    if not sets:
        print(f"Unknown set(s): {sorted(names)}", file=sys.stderr)
        return 2

    bad = 0
    for name, params in sets:
        el = check_elaborate(params)
        r = check_sby(params)
        print(
            f"{name}: sby={r['status']} ({r['seconds']:.1f}s), "
            f"ghdl_elab={'OK' if el['ok'] else 'FAIL(' + el['stage'] + ')'}",
            flush=True,
        )
        if not (r["ok"] and el["ok"]):
            bad += 1
            if not el["ok"]:
                print(el["log"][-1500:])
            if not r["ok"]:
                print(r["log"][-2000:])

    s = check_synth({})
    print(f"synth defaults: {'OK' if s['ok'] else 'FAIL'}", flush=True)
    for t in hdlproof.DEFAULT_TARGETS:
        c, p = s.get(f"core_{t}", {}), s.get(f"pk_{t}", {})
        print(
            f"  {t:9} core LUT={c.get('LUT')} FF={c.get('FF')} CARRY={c.get('CARRY')} RAM={c.get('RAM')} | "
            f"pk LUT={p.get('LUT')} FF={p.get('FF')} CARRY={p.get('CARRY')} RAM={p.get('RAM')}",
            flush=True,
        )
    if not s["ok"]:
        bad += 1

    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
