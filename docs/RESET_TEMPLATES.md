# Reset Templates

| | |
|---|---|
| Standard | [`RESET_STANDARD.md`](RESET_STANDARD.md). Each template names the RST rules it implements. |
| Where the code comes from | Only code published by the vendors: the MIT-licensed GitHub repositories of Intel / Altera and Microchip, and the vendors' help and documentation pages. The source files sit unmodified under `reset_templates/vendor/`. |
| Derived code | `reset_templates/reset_bridge.v` and `.vhd`, derived from the Intel code. Their equivalence to the Intel code is proven formally by `tests/test_reset_templates.py`. |
| Audience | Mainly AI agents that write or review RTL; also designers. |

Every template marks two kinds of code separately:
- **Vendor code (verbatim):** copied from the source without changing a line.
- **Application (this document):** a line written for this standard using vendor syntax. The line itself
  does not appear in the source; the command or attribute it uses does.

## Files

| File | Contents | Source |
|---|---|---|
| `reset_templates/vendor/intel/eth_f_reset_synchronizer.v` | Intel reset synchronizer | OFS `ofs-fim-common` [K1] |
| `reset_templates/vendor/intel/eth_f_altera_std_synchronizer_nocut.v` | Intel synchronizer chain (carries the attributes) | OFS `ofs-fim-common` [K1] |
| `reset_templates/vendor/intel/LICENSE.txt` | MIT licence (Intel / Altera) | [K1] |
| `reset_templates/vendor/microchip/CORERESET.tcl` | Creates `CORERESET_PF` | PolarFire SoC Icicle Kit reference design [K2] |
| `reset_templates/vendor/microchip/CLOCKS_AND_RESETS.tcl` | One `CORERESET_PF` per clock domain, input gating | [K2] |
| `reset_templates/vendor/microchip/LICENSE.md` | MIT licence (Microchip) | [K2] |
| `reset_templates/reset_bridge.v` | T1: reset bridge, Verilog, active-low | derived from [K1] |
| `reset_templates/reset_bridge.vhd` | T2: reset bridge, VHDL-93 | translation of T1 |

---

## T1 — Reset bridge, Verilog (Intel)

Rules: RST-01, RST-02, RST-03, RST-13, RST-21, RST-24.

**Vendor code (verbatim)**, `eth_f_reset_synchronizer.v` [K1]. The head of the chain takes a constant
`1'b1`, the reset clears the whole chain, and the output is inverted to give an active-high reset:

```verilog
module eth_f_reset_synchronizer (
    input   aclr, // no domain
    input   clk,
    output  aclr_sync
);

wire aclr_sync_n;

    eth_f_altera_std_synchronizer_nocut #(
                    .depth(3),
                    .rst_value(1'b0)
         )  synchronizer_nocut_inst  (
                    .clk(clk),
                    .reset_n(!aclr),
                    .din(1'b1),
                    .dout(aclr_sync_n)
    );

assign aclr_sync = ~aclr_sync_n;

endmodule
```

**Vendor code (verbatim)**, the Quartus attributes in `eth_f_altera_std_synchronizer_nocut.v` [K1]:

```verilog
   (* altera_attribute = {"-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON  "} *) reg din_s1;

   (* altera_attribute = {"-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON"} *) reg [depth-2:0] dreg;
```

The header of the same file says: *"the embedded false path constraint is removed in this module. If
you use this module, you will have to apply the appropriate timing constraints."* The constraint is in T3.

**Template**, `reset_templates/reset_bridge.v`. It is the synthesised part of the two modules above,
with these differences:

| Difference | Reason |
|---|---|
| The two modules are merged into one | The bridge travels as a single file. |
| Input `arst_n` and output `rst_n` are active-low | RST-21 (AXI `ARESETn` polarity). The Intel module takes and gives an active-high `aclr`. |
| The simulation-only metastability injection (`__ALTERA_STD__METASTABLE_SIM`) is removed | It does not change the synthesised hardware. |
| The `rst_value = 1` branch is removed | The Intel reset synchronizer does not use it (`rst_value(1'b0)`). |
| The `depth` parameter is named `DEPTH` | Default 3, same as Intel. |

The register names (`din_s1`, `dreg`) and the `altera_attribute` strings are unchanged, so Quartus
assignments and timing constraints written for the Intel code find the same names.

**Verification**, `tests/test_reset_templates.py`:
- `reset_bridge` (`DEPTH = 3`) is proven equivalent to Intel's `eth_f_reset_synchronizer`, wrapped with
  inverters on its input and output, using a Yosys `miter` and SAT induction: both designs start in an
  arbitrary state, reset is asserted on the first step, and the outputs are equal on every later step.
- The same proof must fail for `DEPTH = 4`. The test checks this too, which shows the proof does catch
  a difference.

## T2 — Reset bridge, VHDL-93

Rules: same as T1.

**Template**, `reset_templates/reset_bridge.vhd`, a line-by-line translation of T1. The VHDL syntax of
`altera_attribute` comes from the Quartus help [K3]:

**Vendor code (verbatim)** [K3]:

```vhdl
attribute altera_attribute : string;
attribute altera_attribute of my_reg : signal is "-name POWER_UP_LEVEL HIGH";
```

**Verification**, `tests/test_reset_templates.py`:
- The `.vhd` is proven equivalent to the `.v` for `DEPTH` = 2, 3, 4 and 6 (Yosys with the GHDL plugin).
- `ghdl -a --std=93 -Wall` passes with no warnings. Strict VHDL-93 rejects characters outside
  ISO-8859-1 even in comments, so the template comments are plain ASCII.

## T3 — Timing constraint (Quartus SDC)

Rules: RST-17.

**Vendor code (verbatim)**, the examples on the Quartus `set_false_path` help page [K4]:

```tcl
# Set a false-path between two unrelated clocks
set_false_path -from [get_clocks clkA] -to [get_clocks clkB]
# Set a false-path for a specific path
set_false_path -from [get_pins regA|clk] -to [get_pins regB|aclr]
```

**Application (this document)**: the path from the external reset port to the asynchronous clear of
the bridge flip-flops is cut from timing analysis. Port and hierarchy names depend on the design:

```tcl
set_false_path -from [get_ports {ext_rst_n}] -to [get_registers {*|reset_bridge:*|din_s1 *|reset_bridge:*|dreg[*]}]
```

- Only the bridge **input** is a false path. The net from the bridge output to the flip-flops of the
  domain is analysed (recovery / removal) and gets no false path (RST-17).
- When the reset comes from a vendor reset IP (Reset Release, `CORERESET_PF`), use the IP's own
  constraints.

## T4 — Intel families with an SDM: Reset Release IP

Rules: RST-04, RST-06. Families: Stratix 10, Agilex 3 / 5 / 7 / 9.

**Vendor code (verbatim)**, a Reset Release IP instance in OFS `port_gasket.sv`
(`jtag_pr_reset_release` is the name of an IP generated from the Reset Release IP in Quartus), and
the Agilex 5 equivalent [K1]:

```systemverilog
`ifdef CONFIG_AGILEX5
   assign stp_jtag_if.reset = cfg_mon.s10_user_rst_clkgate_0.ninit_done;
`else
   jtag_pr_reset_release u_reset_release (
      .ninit_done(stp_jtag_if.reset)
   );
`endif
```

**Application (this document)**: user logic is held in reset while `nINIT_DONE` is high [I11][I21].
This signal and the other static hard-reset sources are combined at the **input** of the T1 bridge
(RST-04). Example with an active-low external reset pin and an active-high PLL lock:

```verilog
wire ninit_done;
reset_release u_reset_release (.ninit_done(ninit_done));   // Reset Release IP generated in Quartus

wire arst_n = ext_rst_n & pll_locked & ~ninit_done;           // static sources only (RST-04)

reset_bridge #(.DEPTH(3)) u_rst_core (.clk(core_clk), .arst_n(arst_n), .rst_n(core_rst_n));
```

`reset_release` is the name given to the IP in Quartus; the port name `ninit_done` is the one the
generated IP has.

## T5 — Microchip PolarFire / PolarFire SoC: `CORERESET_PF`

Rules: RST-01, RST-02, RST-04, RST-06.

**Vendor code (verbatim)**, creating the IP, `CORERESET.tcl` [K2]:

```tcl
create_and_configure_core -download_core -core_vlnv {Actel:DirectCore:CORERESET_PF:*} -component_name {CORERESET} -params { }
```

**Vendor code (verbatim)**, one instance per clock domain and its input connections,
`CLOCKS_AND_RESETS.tcl` [K2]. Shown for one domain; the design has `RESET_FIC_0_CLK` to
`RESET_FIC_3_CLK`, four instances wired the same way:

```tcl
sd_instantiate_macro -sd_name ${sd_name} -macro_name {AND3} -instance_name {EXTERNAL_RESETN}
sd_instantiate_component -sd_name ${sd_name} -component_name {CORERESET} -instance_name {RESET_FIC_0_CLK}
sd_connect_pins_to_constant -sd_name ${sd_name} -pin_names {RESET_FIC_0_CLK:BANK_x_VDDI_STATUS} -value {VCC}
sd_connect_pins_to_constant -sd_name ${sd_name} -pin_names {RESET_FIC_0_CLK:BANK_y_VDDI_STATUS} -value {VCC}
sd_connect_pins_to_constant -sd_name ${sd_name} -pin_names {RESET_FIC_0_CLK:SS_BUSY} -value {GND}
sd_connect_pins_to_constant -sd_name ${sd_name} -pin_names {RESET_FIC_0_CLK:FF_US_RESTORE} -value {GND}
sd_connect_pins -sd_name ${sd_name} -pin_names {"CCC_FIC_x_CLK:OUT0_FABCLK_0" "FIC_0_CLK" "RESET_FIC_0_CLK:CLK" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"CCC_FIC_x_CLK:PLL_LOCK_0" "RESET_FIC_0_CLK:PLL_LOCK" "RESET_FIC_1_CLK:PLL_LOCK" "RESET_FIC_2_CLK:PLL_LOCK" "RESET_FIC_3_CLK:PLL_LOCK" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"EXTERNAL_RESETN:A" "EXT_RST_N" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"EXTERNAL_RESETN:B" "MSS_PLL_LOCKS" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"EXTERNAL_RESETN:C" "PCIe_CLK_LOCK:A" "TRANSMIT_PLL_0:PLL_LOCK" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"EXTERNAL_RESETN:Y" "RESET_FIC_0_CLK:EXT_RST_N" "RESET_FIC_1_CLK:EXT_RST_N" "RESET_FIC_2_CLK:EXT_RST_N" "RESET_FIC_3_CLK:EXT_RST_N" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"INIT_MONITOR_0:DEVICE_INIT_DONE" "RESET_FIC_0_CLK:INIT_DONE" "RESET_FIC_1_CLK:INIT_DONE" "RESET_FIC_2_CLK:INIT_DONE" "RESET_FIC_3_CLK:INIT_DONE" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"INIT_MONITOR_0:FABRIC_POR_N" "RESET_FIC_0_CLK:FPGA_POR_N" "RESET_FIC_1_CLK:FPGA_POR_N" "RESET_FIC_2_CLK:FPGA_POR_N" "RESET_FIC_3_CLK:FPGA_POR_N" }
sd_connect_pins -sd_name ${sd_name} -pin_names {"RESETN_FIC_0_CLK" "RESET_FIC_0_CLK:FABRIC_RESET_N" }
```

How this structure maps to the rules of the standard:

| In the Microchip design | Rule |
|---|---|
| Each clock domain (`FIC_0..3_CLK`) has its own `CORERESET_PF` instance | RST-02 |
| The external reset and the PLL locks go through one `AND3` into `EXT_RST_N` | RST-04 (static sources combined at the input) |
| `PLL_LOCK` comes from the CCC; `INIT_DONE` and `FPGA_POR_N` come from `PF_INIT_MONITOR` | RST-06 [M1][M2] |
| Domain logic uses `FABRIC_RESET_N` directly, with no separate bridge in between | RST-06 (no extra bridge needed for the same domain) |
| `BANK_x/y_VDDI_STATUS` tied to VCC; `SS_BUSY` and `FF_US_RESTORE` tied to GND | Inputs unused in this design. A design that uses Flash*Freeze or bank monitoring connects them to the related signals [M2]. |

No MIT-licensed vendor connection example was found for SmartFusion2 / IGLOO2 `CoreResetP`, so there
is no template for it. Rule RST-06 still applies.

## T6 — Preservation and synchronizer attributes

Rules: RST-24.

**Quartus, vendor code (verbatim)**, `preserve` [K5][K6]:

```verilog
(*preserve*) reg reg1;
reg reg1 /* synthesis preserve */;
```

```vhdl
attribute preserve: boolean;
attribute preserve of reg1: signal is true;
```

**Quartus, vendor code (verbatim)**, `altera_attribute` in Verilog [K7]:

```verilog
(* altera_attribute = "-name POWER_UP_LEVEL HIGH" *) reg q;
```

**Quartus**: the Synchronizer Identification logic option takes `Off`, `Auto`, `Forced if
Asynchronous` or `Forced`; `Forced` must not be applied to the whole design [K8]. Intel's own reset
synchronizer (T1) applies `FORCED` only to the first register of the chain (`din_s1`); T1 and T2 keep
this.

**Synplify Pro (Libero), vendor code (verbatim)**, the `syn_safe_cdc` example [M15]:

```verilog
reg ar /* synthesis syn_safe_cdc = 1 */;
reg zr;
reg sync;
always @(posedge clk1)
begin
    ar <= a;
end
always @(posedge clk2)
begin
    zr <= ar;
    sync <= zr;
end
```

The exact syntax of `syn_preserve` is in Microchip's Synplify Pro reference manual. The manual could
not be downloaded for this work, so no example is given here.

---

## Templates not included, and why

| Topic | Reason |
|---|---|
| Code on Intel's *Use Synchronized Asynchronous Reset* page [I1] | intel.com refuses automated downloads (HTTP 403), so the code could not be copied verbatim. T1 is Intel's published, MIT-licensed code for the same structure. |
| Hyperflex synchronous reset code (AN 917, RST-22) [I20] | Same reason. |
| Soft reset and priority examples (RST-14, RST-15) [I2] | Same reason. |
| SmartFusion2 / IGLOO2 `CoreResetP` connection | No MIT-licensed vendor example found. |
| RTG4 `RGRESET` triplicated connection (AN4829) [M16] | The source document has no code, only a description of the structure. |

## References

- [K1] Altera / Intel, OFS `ofs-fim-common` (MIT), commit `147cae890b7d1245301cf5cde229f761b287b70d`:
  `src/common/he_hssi/pkt_client_mac_seg/eth_f_reset_synchronizer.v`,
  `src/common/he_hssi/pkt_client_mac_seg/eth_f_altera_std_synchronizer_nocut.v`,
  `src/fpga_family/agilex/port_gasket/port_gasket.sv`.
  https://github.com/OFS/ofs-fim-common
- [K2] Microchip, PolarFire SoC Icicle Kit Reference Design (MIT), commit
  `1f713c5700e271414d4d3a525d457c8f08e6147f`: `script_support/components/CORERESET.tcl`,
  `script_support/components/CLOCKS_AND_RESETS.tcl`.
  https://github.com/polarfire-soc/icicle-kit-reference-design
- [K3] Quartus Help, *altera_attribute VHDL Synthesis Attribute*.
  https://resources.altera.com/quartushelp/15.1/hdl/vhdl/vhdl_file_dir_attribute.htm
- [K4] Quartus Help, *set_false_path* (SDC 1.5).
  https://resources.altera.com/quartushelp/24.1/tafs/tafs/tcl_pkg_sdc_ver_1.5_cmd_set_false_path.htm
- [K5] Quartus Help, *preserve Verilog HDL Synthesis Attribute*.
  https://resources.altera.com/quartushelp/17.1/hdl/vlog/vlog_file_dir_preserve.htm
- [K6] Quartus Help, *preserve VHDL Synthesis Attribute*.
  https://resources.altera.com/quartushelp/15.1/hdl/vhdl/vhdl_file_dir_preserve.htm
- [K7] Quartus Help, *altera_attribute Verilog HDL Synthesis Attribute*.
  https://resources.altera.com/quartushelp/17.1/hdl/vlog/vlog_file_dir_attribute.htm
- [K8] Quartus Help, *Synchronizer Identification logic option*.
  https://resources.altera.com/quartushelp/18.1/logicops/logicops/def_analyze_metastability.htm
- [I1], [I2], [I11], [I20], [I21], [M1], [M2], [M15], [M16]: see `RESET_STANDARD.md`, section 8.
