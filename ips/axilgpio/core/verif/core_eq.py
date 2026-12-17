"""The VHDL GPIO core (axilgpio_core.vhd, new reset style) equals the Verilog one (axilgpio_core.v, the
core the GPIO pilot's transaction-level proof used) once reset is released.

Same inputs to both every clock; the Verilog core gets i_reset = not rstn (synchronous), the VHDL core
i_reset_n = rstn (asynchronous); reset is held for the first two clocks and may come back at any time;
the outputs are compared on every clock where reset is released now and was one clock before. The
core's state is its last two inputs and the last irq, so k-induction proves it.

SymbiYosys with the GHDL plugin (oss-cad-suite). Run in WSL:
    tabbypy3 ips/axilgpio/core/verif/core_eq.py [NIN ...]
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
CORE_V = os.path.join(CORE, "axilgpio_core.v")
CORE_VHD = os.path.join(CORE, "axilgpio_core.vhd")
NINS = (1, 5, 32)

MITER = """`default_nettype none
module miter #(parameter NIN = 5) (input wire clk, input wire rstn, input wire [NIN-1:0] gpio,
\tinput wire [NIN-1:0] changed, input wire [NIN-1:0] mask, input wire irq);
\twire [NIN-1:0] g_pins, v_pins, g_act, v_act;
\twire g_int, v_int;
\taxilgpio_core #(.NIN(NIN)) u_g(.i_clk(clk), .i_reset(!rstn), .i_gpio(gpio), .o_pins(g_pins),
\t\t.i_changed(changed), .i_mask(mask), .o_active(g_act), .i_irq(irq), .o_int(g_int));
\tgate_core u_v(.i_clk(clk), .i_reset_n(rstn), .i_gpio(gpio), .o_pins(v_pins),
\t\t.i_changed(changed), .i_mask(mask), .o_active(v_act), .i_irq(irq), .o_int(v_int));
\treg [1:0] age = 0;
\treg past_rstn = 0;
\talways @(posedge clk) begin
\t\tif (age != 2'b11) age <= age + 1'b1;
\t\tpast_rstn <= rstn;
\tend
\talways @(*) if (age < 2) assume(!rstn);
\talways @(*) if (age >= 2 && rstn && past_rstn) begin
\t\tassert(g_pins == v_pins);
\t\tassert(g_act == v_act);
\t\tassert(g_int == v_int);
\tend
endmodule
"""


def check(nin=5, vhdl_text=None, depth=6, timeout=600):
    """{"ok", "status", "log"}: prove the two cores equal for NIN = nin (vhdl_text: a mutant core)."""
    d = tempfile.mkdtemp(prefix="gpio_core_eq_")
    try:
        with open(os.path.join(d, "gate.vhd"), "w", newline="\n") as fh:
            fh.write(vhdl_text if vhdl_text is not None else open(CORE_VHD, encoding="utf-8").read())
        shutil.copy(CORE_V, os.path.join(d, "axilgpio_core.v"))
        with open(os.path.join(d, "miter.v"), "w", newline="\n") as fh:
            fh.write(MITER)
        sby = f"""[options]
mode prove
depth {depth}

[engines]
smtbmc yices

[script]
plugin -i ghdl
ghdl --std=93c -gNIN={nin} gate.vhd -e axilgpio_core
rename axilgpio_core gate_core
read_verilog -sv axilgpio_core.v
read_verilog -formal miter.v
chparam -set NIN {nin} miter
prep -top miter
async2sync

[files]
gate.vhd
axilgpio_core.v
miter.v
"""
        with open(os.path.join(d, "eq.sby"), "w", newline="\n") as fh:
            fh.write(sby)
        try:
            p = subprocess.run(["sby", "-f", "eq.sby"], cwd=d, capture_output=True, text=True, timeout=timeout)
            log = p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            log = "TIMEOUT"
        status = "PASS" if re.search(r"DONE \(PASS", log) else "FAIL" if re.search(r"DONE \(FAIL", log) else "ERROR"
        return {"ok": status == "PASS", "status": status, "log": log}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main(argv):
    bad = 0
    for nin in [int(a) for a in argv] or NINS:
        r = check(nin)
        print(f"NIN={nin}: {r['status']}", flush=True)
        bad += not r["ok"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
