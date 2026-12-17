#!/usr/bin/env python3
"""Prove that the VHDL-93 packed wrapper `axilgpio_pk` equals `axilgpio` directly.

    python3 ips/axilgpio/vhdl/verif/pk_equiv.py          # every parameter set + synth FF check
    python3 ips/axilgpio/vhdl/verif/pk_equiv.py 0 1      # selected parameter sets by index

Roadmap step 2.3:
- SymbiYosys (`mode prove`, unbounded IC3/PDR via `abc pdr`) + GHDL plugin over a miter
  instantiating both `axilgpio` directly and `axilgpio_pk` (packing/unpacking
  SLAVE_AXI_REQ/RSP in the miter), driving identical inputs every clock and asserting all
  outputs equal (`setundef -init -zero` equalises the power-up state of the two RST-07
  instances while leaving reset unconstrained).
- Yosys synthesis (`synth_microchip` PolarFire, `synth_intel_alm` Cyclone V) for defaults:
  FF count of `axilgpio_pk` equals `axilgpio`.

Needs SymbiYosys (`sby`) and Yosys with the GHDL plugin (`yosys -m ghdl`).
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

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
PK = os.path.join(VHDL_DIR, "axilgpio_pk.vhd")

PARAMS = [
    {},
    {"NOUT": N(32), "NIN": N(32), "DEFAULT_OUTPUT": U(0xA5C3_0F81, 32)},
    {"NOUT": N(8), "NIN": N(0), "DEFAULT_OUTPUT": U(0x5A, 32)},
    {"NOUT": N(1), "NIN": N(1), "DEFAULT_OUTPUT": U(1, 32), "OPT_SKIDBUFFER": B(0)},
    {"NOUT": N(12), "NIN": N(9), "OPT_LOWPOWER": B(1), "DEFAULT_OUTPUT": U(0x0F0, 32)},
    {"NOUT": N(17), "NIN": N(20), "OPT_SKIDBUFFER": B(0), "OPT_LOWPOWER": B(1),
     "C_AXI_ADDR_WIDTH": N(8), "DEFAULT_OUTPUT": U(0x1_2345, 32)},
]


def _param_dims(params):
    p = params or {}
    aw = p.get("C_AXI_ADDR_WIDTH", N(5))[0]
    nout = p.get("NOUT", N(30))[0]
    nin = p.get("NIN", N(5))[0]
    return aw, nout, nin, max(nin, 1)


def _pair_vhdl():
    """Return VHDL-93 wrapper exposing both `axilgpio` and `axilgpio_pk` with lowercase ports."""
    return """\
library ieee;
use ieee.std_logic_1164.all;

entity axilgpio_pk_pair is
    generic (
        C_AXI_ADDR_WIDTH : positive range 5 to 32        := 5;
        OPT_SKIDBUFFER   : boolean                       := true;
        OPT_LOWPOWER     : boolean                       := false;
        NOUT             : positive range 1 to 32        := 30;
        NIN              : natural  range 0 to 32        := 5;
        DEFAULT_OUTPUT   : std_logic_vector(31 downto 0) := (others => '0')
    );
    port (
        clk              : in  std_logic;
        rst_n            : in  std_logic;
        awvalid          : in  std_logic;
        awaddr           : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
        awprot           : in  std_logic_vector(2 downto 0);
        wvalid           : in  std_logic;
        wdata            : in  std_logic_vector(31 downto 0);
        wstrb            : in  std_logic_vector(3 downto 0);
        bready           : in  std_logic;
        arvalid          : in  std_logic;
        araddr           : in  std_logic_vector(C_AXI_ADDR_WIDTH-1 downto 0);
        arprot           : in  std_logic_vector(2 downto 0);
        rready           : in  std_logic;
        i_gpio           : in  std_logic_vector(NIN - 1 + 1/(NIN + 1) downto 0);
        dir_awready      : out std_logic;
        dir_wready       : out std_logic;
        dir_bresp        : out std_logic_vector(1 downto 0);
        dir_bvalid       : out std_logic;
        dir_arready      : out std_logic;
        dir_rdata        : out std_logic_vector(31 downto 0);
        dir_rresp        : out std_logic_vector(1 downto 0);
        dir_rvalid       : out std_logic;
        dir_o_gpio       : out std_logic_vector(NOUT-1 downto 0);
        dir_o_int        : out std_logic;
        pk_slave_axi_req : in  std_logic_vector(110 downto 0);
        pk_slave_axi_rsp : out std_logic_vector(40 downto 0);
        pk_o_gpio        : out std_logic_vector(NOUT-1 downto 0);
        pk_o_int         : out std_logic
    );
end entity axilgpio_pk_pair;

architecture rtl of axilgpio_pk_pair is
begin
    u_direct : entity work.axilgpio
        generic map (
            C_AXI_ADDR_WIDTH => C_AXI_ADDR_WIDTH,
            C_AXI_DATA_WIDTH => 32,
            OPT_SKIDBUFFER   => OPT_SKIDBUFFER,
            OPT_LOWPOWER     => OPT_LOWPOWER,
            NOUT             => NOUT,
            NIN              => NIN,
            DEFAULT_OUTPUT   => DEFAULT_OUTPUT
        )
        port map (
            S_AXI_ACLK    => clk,
            S_AXI_ARESETN => rst_n,
            S_AXI_AWVALID => awvalid,
            S_AXI_AWREADY => dir_awready,
            S_AXI_AWADDR  => awaddr,
            S_AXI_AWPROT  => awprot,
            S_AXI_WVALID  => wvalid,
            S_AXI_WREADY  => dir_wready,
            S_AXI_WDATA   => wdata,
            S_AXI_WSTRB   => wstrb,
            S_AXI_BVALID  => dir_bvalid,
            S_AXI_BREADY  => bready,
            S_AXI_BRESP   => dir_bresp,
            S_AXI_ARVALID => arvalid,
            S_AXI_ARREADY => dir_arready,
            S_AXI_ARADDR  => araddr,
            S_AXI_ARPROT  => arprot,
            S_AXI_RVALID  => dir_rvalid,
            S_AXI_RREADY  => rready,
            S_AXI_RDATA   => dir_rdata,
            S_AXI_RRESP   => dir_rresp,
            o_gpio        => dir_o_gpio,
            i_gpio        => i_gpio,
            o_int         => dir_o_int
        );

    u_pk : entity work.axilgpio_pk
        generic map (
            C_AXI_ADDR_WIDTH => C_AXI_ADDR_WIDTH,
            OPT_SKIDBUFFER   => OPT_SKIDBUFFER,
            OPT_LOWPOWER     => OPT_LOWPOWER,
            NOUT             => NOUT,
            NIN              => NIN,
            DEFAULT_OUTPUT   => DEFAULT_OUTPUT
        )
        port map (
            S_AXI_ACLK    => clk,
            S_AXI_ARESETN => rst_n,
            o_gpio        => pk_o_gpio,
            i_gpio        => i_gpio,
            o_int         => pk_o_int,
            SLAVE_AXI_REQ => pk_slave_axi_req,
            SLAVE_AXI_RSP => pk_slave_axi_rsp
        );
end architecture rtl;
"""


def _miter_verilog(aw, nout, in_w):
    """Return Verilog formal miter packing/unpacking AXI signals and comparing all outputs."""
    hi_ports = ""
    aw32_expr = "awaddr"
    ar32_expr = "araddr"
    if aw < 32:
        hi_w = 32 - aw
        hi_ports = (
            f"    input wire [{hi_w - 1}:0] awaddr_hi,\n"
            f"    input wire [{hi_w - 1}:0] araddr_hi,\n"
        )
        aw32_expr = "{awaddr_hi, awaddr}"
        ar32_expr = "{araddr_hi, araddr}"

    return f"""\
module axilgpio_pk_miter (
    input wire clk,
    input wire rst_n,
    input wire awvalid,
    input wire [{aw - 1}:0] awaddr,
    input wire [2:0] awprot,
    input wire wvalid,
    input wire [31:0] wdata,
    input wire [3:0] wstrb,
    input wire bready,
    input wire arvalid,
    input wire [{aw - 1}:0] araddr,
    input wire [2:0] arprot,
    input wire rready,
{hi_ports}    input wire [{in_w - 1}:0] i_gpio
);
    wire [31:0] awaddr_32 = {aw32_expr};
    wire [31:0] araddr_32 = {ar32_expr};

    // Pack REQ [110:0] per axil_studio/core/axilpack.py layout
    wire [110:0] pk_slave_axi_req = {{
        awaddr_32,
        awprot,
        awvalid,
        wdata,
        wstrb,
        wvalid,
        bready,
        araddr_32,
        arprot,
        arvalid,
        rready
    }};

    wire dir_awready, dir_wready, dir_bvalid, dir_arready, dir_rvalid, dir_o_int;
    wire [1:0] dir_bresp, dir_rresp;
    wire [31:0] dir_rdata;
    wire [{nout - 1}:0] dir_o_gpio;

    wire [40:0] pk_slave_axi_rsp;
    wire [{nout - 1}:0] pk_o_gpio;
    wire pk_o_int;

    axilgpio_pk_pair u_pair (
        .clk(clk),
        .rst_n(rst_n),
        .awvalid(awvalid),
        .awaddr(awaddr),
        .awprot(awprot),
        .wvalid(wvalid),
        .wdata(wdata),
        .wstrb(wstrb),
        .bready(bready),
        .arvalid(arvalid),
        .araddr(araddr),
        .arprot(arprot),
        .rready(rready),
        .i_gpio(i_gpio),
        .dir_awready(dir_awready),
        .dir_wready(dir_wready),
        .dir_bresp(dir_bresp),
        .dir_bvalid(dir_bvalid),
        .dir_arready(dir_arready),
        .dir_rdata(dir_rdata),
        .dir_rresp(dir_rresp),
        .dir_rvalid(dir_rvalid),
        .dir_o_gpio(dir_o_gpio),
        .dir_o_int(dir_o_int),
        .pk_slave_axi_req(pk_slave_axi_req),
        .pk_slave_axi_rsp(pk_slave_axi_rsp),
        .pk_o_gpio(pk_o_gpio),
        .pk_o_int(pk_o_int)
    );

    // Unpack RSP [40:0] per axil_studio/core/axilpack.py layout
    wire        pk_awready = pk_slave_axi_rsp[40];
    wire        pk_wready  = pk_slave_axi_rsp[39];
    wire [1:0]  pk_bresp   = pk_slave_axi_rsp[38:37];
    wire        pk_bvalid  = pk_slave_axi_rsp[36];
    wire        pk_arready = pk_slave_axi_rsp[35];
    wire [31:0] pk_rdata   = pk_slave_axi_rsp[34:3];
    wire [1:0]  pk_rresp   = pk_slave_axi_rsp[2:1];
    wire        pk_rvalid  = pk_slave_axi_rsp[0];

    always @(*) begin
        assert(pk_awready == dir_awready);
        assert(pk_wready  == dir_wready);
        assert(pk_bresp   == dir_bresp);
        assert(pk_bvalid  == dir_bvalid);
        assert(pk_arready == dir_arready);
        assert(pk_rdata   == dir_rdata);
        assert(pk_rresp   == dir_rresp);
        assert(pk_rvalid  == dir_rvalid);
        assert(pk_o_gpio  == dir_o_gpio);
        assert(pk_o_int   == dir_o_int);
    end
endmodule
"""


def _sby_text(params):
    gen = hdlproof._generics(params)
    gen_part = f"{gen} " if gen else ""
    return "\n".join([
        "[options]",
        "mode prove",
        "",
        "[engines]",
        "abc pdr",
        "",
        "[script]",
        "plugin -i ghdl",
        f"ghdl --std=93c {gen_part}skidbuffer.vhd axilgpio.vhd axilgpio_pk.vhd pair.vhd -e axilgpio_pk_pair",
        "read_verilog -formal miter.v",
        "prep -top axilgpio_pk_miter -flatten",
        "async2sync",
        "setundef -init -zero",
        "",
        "[files]",
        "skidbuffer.vhd",
        "axilgpio.vhd",
        "axilgpio_pk.vhd",
        "pair.vhd",
        "miter.v",
        "",
    ])


def check(params=None, *, pk_file=None, timeout=600):
    """Run SymbiYosys unbounded proof (`abc pdr`) miter between `axilgpio` and `axilgpio_pk`."""
    params = params or {}
    aw, nout, _, in_w = _param_dims(params)
    with tempfile.TemporaryDirectory(prefix="axilgpio_pk_sby_") as work:
        shutil.copy2(SKID, os.path.join(work, "skidbuffer.vhd"))
        shutil.copy2(CORE, os.path.join(work, "axilgpio.vhd"))
        shutil.copy2(pk_file or PK, os.path.join(work, "axilgpio_pk.vhd"))
        with open(os.path.join(work, "pair.vhd"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_pair_vhdl())
        with open(os.path.join(work, "miter.v"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_miter_verilog(aw, nout, in_w))
        with open(os.path.join(work, "pk_equiv.sby"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_sby_text(params))

        t0 = time.time()
        try:
            proc = subprocess.run(
                ["sby", "-f", "pk_equiv.sby"],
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


def synth_compare(params=None, targets=hdlproof.DEFAULT_TARGETS):
    """Synthesise `axilgpio` and `axilgpio_pk` via Yosys + GHDL plugin and return stats."""
    params = params or {}
    out = {}
    with tempfile.TemporaryDirectory(prefix="axilgpio_pk_synth_") as work:
        read_direct = hdlproof._read_vhdl_cmd("axilgpio", [SKID, CORE], params, work, "direct")
        read_pk = hdlproof._read_vhdl_cmd("axilgpio_pk", [SKID, CORE, PK], params, work, "pk")
        for tg in targets:
            out[f"direct_{tg}"] = hdlproof._synth_stats("axilgpio", read_direct, work, "direct", target=tg)
            out[f"pk_{tg}"] = hdlproof._synth_stats("axilgpio_pk", read_pk, work, "pk", target=tg)
    return out


def main(argv):
    """Run all (or selected) SBY proofs and default-generic Yosys synthesis comparison."""
    indices = [int(a) for a in argv] if argv else list(range(len(PARAMS)))
    bad = 0
    for i in indices:
        p = PARAMS[i]
        label = hdlproof.format_label(p, hex_keys=("DEFAULT_OUTPUT",)) or "defaults"
        r = check(p)
        print(f"[{i}] {label}: {r['status']} ({r['seconds']:.1f} s)", flush=True)
        if not r["ok"]:
            bad += 1
            print(r["log"][-3000:], flush=True)

    sc = synth_compare({})
    for tg in hdlproof.DEFAULT_TARGETS:
        d = sc.get(f"direct_{tg}", {})
        k = sc.get(f"pk_{tg}", {})
        print(
            f"synth {tg}: direct LUT={d.get('LUT')} FF={d.get('FF')} CARRY={d.get('CARRY')} RAM={d.get('RAM')} | "
            f"pk LUT={k.get('LUT')} FF={k.get('FF')} CARRY={k.get('CARRY')} RAM={k.get('RAM')}",
            flush=True,
        )
        if not d or not k or d.get("FF") != k.get("FF"):
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
