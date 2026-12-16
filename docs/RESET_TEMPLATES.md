# Reset Templates

| | |
|---|---|
| Standard | [`RESET_STANDARD.md`](RESET_STANDARD.md). Each template names the RST rules it implements. |
| Where the code comes from | Only code published by the vendors: the MIT-licensed GitHub repositories of Intel / Altera and Microchip, and the vendors' help and documentation pages (including the Synplify Pro for Microchip user guide). The source files sit unmodified under `reset_templates/vendor/`. |
| Vendor independence | The bridge logic is plain HDL with no vendor primitive or IP; any synthesis tool builds the same circuit. Only the attributes are tool-specific: each template carries the Quartus attribute and the Synplify Pro attribute side by side, and each tool reads its own. T3 to T5 are tool or family integration and do not go into IP source. |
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
| `reset_templates/vendor/intel/mem_ss_tg_axi.sdc` | Intel timing constraints for a reset synchronizer built from the same chain | OFS `ofs-fim-common` [K1] |
| `reset_templates/vendor/intel/LICENSE.txt` | MIT licence (Intel / Altera) | [K1] |
| `reset_templates/vendor/microchip/CORERESET.tcl` | Creates `CORERESET_PF` | PolarFire SoC Icicle Kit reference design [K2] |
| `reset_templates/vendor/microchip/CLOCKS_AND_RESETS.tcl` | One `CORERESET_PF` per clock domain, input gating | [K2] |
| `reset_templates/vendor/microchip/LICENSE.md` | MIT licence (Microchip) | [K2] |
| `reset_templates/reset_bridge.v` | T1: reset bridge, Verilog, active-low | derived from [K1] |
| `reset_templates/reset_bridge.vhd` | T2: reset bridge, VHDL-93 | translation of T1 |

---

## T1 — Reset bridge, Verilog

Rules: RST-01, RST-03, RST-13, RST-21, RST-24. One instance per clock domain (RST-02) is a system-level
rule; see T4 and T5.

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
| A Synplify Pro `syn_preserve` comment is added to each register | RST-24 in the Microchip flow: Synplify Pro does not read `altera_attribute`. |

The register names (`din_s1`, `dreg`) and the `altera_attribute` strings are unchanged, so Quartus
assignments and timing constraints written for the Intel code find the same names.

**Vendor syntax (verbatim)**, Synplify Pro for Microchip user guide [K10]: a Verilog attribute is a block
comment placed after the object and before the semicolon,

```verilog
/* synthesis attributeName = value */
```

and the guide's own `syn_preserve` example is

```verilog
reg [5:0] q, q_a, q_b, q_c, q_d /* synthesis syn_preserve=1 */;
```

The guide adds that in this example the attribute applies only to the last register of the statement
(`q_d`), so each register gets its own `reg` statement; T1 declares `din_s1` and `dreg` separately. Intel
uses the same comment form next to an `altera_attribute` in its own MIT-licensed code [K1]:

```verilog
   (* altera_attribute = {"-name MAX_FANOUT 1; -name ADV_NETLIST_OPT_ALLOWED ALWAYS_ALLOW"}*) logic core_zero_tieoff_r /* synthesis dont_merge syn_preserve = 1*/;
```

Quartus reads `syn_preserve` as a synonym of `preserve` [K5], so the added comment does not change the
Quartus result; T1 already sets `PRESERVE_REGISTER ON`.

**Verification**, `tests/test_reset_templates.py`:
- `reset_bridge` (`DEPTH = 3`) is proven equivalent to Intel's `eth_f_reset_synchronizer`, wrapped with
  inverters on its input and output, using a Yosys `miter` and SAT induction: both designs start in an
  arbitrary state, reset is asserted on the first step, and the outputs are equal on every later step.
- The same proof must fail for `DEPTH = 4`. The test checks this too, which shows the proof does catch
  a difference.
- Scope: Yosys `async2sync` models the asynchronous clear as a synchronous one, so the proof shows
  equivalence at every clock edge (reset value, release latency, steady state). Behaviour between clock
  edges, such as the moment of asynchronous assertion, is outside this proof; both designs use the same
  asynchronous-clear flip-flop description for it.

## T2 — Reset bridge, VHDL-93

Rules: same as T1.

**Template**, `reset_templates/reset_bridge.vhd`, a line-by-line translation of T1, with one addition:
the generic is declared `integer range 2 to integer'high`, so a chain shorter than two flip-flops
(RST-03) is rejected when the design is elaborated. The VHDL syntax of `altera_attribute` comes from the
Quartus help [K3]:

**Vendor code (verbatim)** [K3]:

```vhdl
attribute altera_attribute : string;
attribute altera_attribute of my_reg : signal is "-name POWER_UP_LEVEL HIGH";
```

The Synplify Pro VHDL form is an attribute declaration followed by an attribute specification.
**Vendor code (verbatim)**, Synplify Pro for Microchip user guide [K10]:

```vhdl
attribute syn_noclockbuf : boolean;
attribute syn_noclockbuf of clk :signal is true;
```

T2 applies the same form to `syn_preserve` on `din_s1` and `dreg`. The guide lists `syn_preserve` on a
VHDL signal as the way to preserve sequential components [K10]. Quartus accepts `syn_preserve` as a
synonym of `preserve` [K6].

**Verification**, `tests/test_reset_templates.py`:
- The `.vhd` is proven equivalent to the `.v` for `DEPTH` = 2, 3, 4 and 6 (Yosys with the GHDL plugin).
- `ghdl -a --std=93 -Wall` passes with no warnings. Strict VHDL-93 rejects characters outside
  ISO-8859-1 even in comments, so the template comments are plain ASCII.
- Elaboration with `DEPTH = 1` fails (generic out of range).
- The shipped copy lives at `hdl/vhdl/common/reset_bridge.vhd`; `tests/test_reset_templates.py` checks that it stays byte-identical to `docs/reset_templates/reset_bridge.vhd`.

## T3 — Timing constraint (Quartus SDC)

Rules: RST-17.

**Vendor code (verbatim)**, `mem_ss_tg_axi.sdc` [K1]. Intel applies it to `reset_n_int_sync_inst`, an
`altera_std_synchronizer_nocut` used as a reset synchronizer: the same chain (`din_s1`, `dreg`) that T1 is
built from.

```tcl
set ::syn_flow 0
set ::sta_flow 0
set ::fit_flow 0
set ::pow_flow 0

if { $::TimeQuestInfo(nameofexecutable) == "quartus_map" || $::TimeQuestInfo(nameofexecutable) == "quartus_syn" } {
    set ::syn_flow 1
} elseif { $::TimeQuestInfo(nameofexecutable) == "quartus_sta" } {
    set ::sta_flow 1
} elseif { $::TimeQuestInfo(nameofexecutable) == "quartus_fit" } {
    set ::fit_flow 1
} elseif { $::TimeQuestInfo(nameofexecutable) == "quartus_pow" } {
    set ::pow_flow 1
}

proc apply_sdc_reset_synchronizer {hier_path} {
    global ::fit_flow

    set tmp_pin [get_pins -nowarn ${hier_path}|clrn]
    if {[get_collection_size $tmp_pin] > 0} {
        if {$::fit_flow == 1} {
            set_multicycle_path -through $tmp_pin -to $hier_path -setup 7 -end
            set_multicycle_path -through $tmp_pin -to $hier_path -hold 6 -end
        } else {
            set_false_path -through $tmp_pin -to $hier_path
        }
    }
}
```

```tcl
apply_sdc_reset_synchronizer "reset_n_int_sync_inst|*"
```

What the procedure does:
- It cuts every path that goes **through the asynchronous clear pin** (`clrn`) of the chain's
  registers. The cut therefore covers every reset source combined at the bridge input (external pin,
  PLL lock, `nINIT_DONE`; see T4 and RST-04), not only the external pin.
- The data path inside the chain (`din_s1` to `dreg`) does not go through `clrn` and stays analysed.
- During fitting (`quartus_fit`) it uses a multicycle constraint instead of the false path; in timing
  analysis it is a false path (`set_false_path` options and `-through` semantics: [K4]).
- The net from the bridge output to the flip-flops of the domain is not touched: recovery / removal is
  analysed on it (RST-17).

**Application (this document)**: the same procedure called for a T1 / T2 instance. The argument is the
instance path of the bridge followed by `|*`:

```tcl
apply_sdc_reset_synchronizer "u_rst_core|*"
```

- In the default matching scheme of `get_pins`, the pattern is matched against the full hierarchical
  name, level by level, and a wildcard covers **one** hierarchy level only [K9]. The path is therefore
  written from the top, with one name per level: `u_rst_core|*` for a bridge instantiated in the top
  level, `u_sys|u_rst_core|*` for a bridge one level down. A leading `*|` would require at least one level
  above the bridge and would match nothing for a bridge in the top level.
- `-nowarn` hides an empty match: after adding the constraint, check in the Timing Analyzer that the
  `clrn` pins of the bridge are found.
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

**Synplify Pro (Libero), vendor syntax (verbatim)**, `syn_preserve`: see T1 (Verilog) and T2 (VHDL)
[K10]. The same guide states that the retiming feature does not retime flip-flops that have
`syn_preserve` set [K10], which is the RST-24 requirement. `syn_safe_cdc` does the opposite on a CDC
path: Synplify Pro no longer adds `syn_preserve` there [M15], so it is not used on the bridge.

---

## Templates not included, and why

| Topic | Reason |
|---|---|
| Code on Intel's *Use Synchronized Asynchronous Reset* page [I1] | intel.com refuses automated downloads (HTTP 403). The same documents are now also served from docs.altera.com, but those pages are built by script in the browser and could not be copied verbatim for this work. T1 is Intel's published, MIT-licensed code for the same structure. |
| Hyperflex synchronous reset code (AN 917, RST-22) [I20] | Same reason. |
| Soft reset and priority examples (RST-14, RST-15) [I2] | Same reason. |
| SmartFusion2 / IGLOO2 `CoreResetP` connection | No MIT-licensed vendor example found. |
| RTG4 `RGRESET` triplicated connection (AN4829) [M16] | The source document has no code, only a description of the structure. |

## References

- [K1] Altera / Intel, OFS `ofs-fim-common` (MIT), commit `147cae890b7d1245301cf5cde229f761b287b70d`:
  `src/common/he_hssi/pkt_client_mac_seg/eth_f_reset_synchronizer.v`,
  `src/common/he_hssi/pkt_client_mac_seg/eth_f_altera_std_synchronizer_nocut.v`,
  `src/fpga_family/agilex/port_gasket/port_gasket.sv`,
  `src/common/mem_tg/tg_axi_mem/mem_ss_tg/mem_ss_tg_axi_100/src/mem_ss_tg_axi.sdc`,
  `src/common/mem_tg/tg_axi_mem/mem_ss_tg/mem_ss_tg_axi_100/src/altera_emif_avl_tg_2_top.sv`.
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
- [K9] Quartus Help, *get_pins* (SDC 1.5), matching schemes.
  https://resources.altera.com/quartushelp/24.1/tafs/tafs/tcl_pkg_sdc_ver_1.5_cmd_get_pins.htm
- [K10] Synopsys, *Synplify Pro for Microchip Edition User Guide*, October 2021 (version R-2021.03M-SP1),
  published by Microchip: *Specifying Attributes and Directives in VHDL* and *in Verilog* (pp. 93–96),
  *How Retiming Works* (p. 411), *Preserving Objects from Being Optimized Away* (p. 413).
  https://ww1.microchip.com/downloads/aemdocuments/documents/FPGA/core-docs/synnplifypro-me/synplify_pro_me_2021-03sp1/fpga_user_guide_Synplify_Pro_ME_2021.03SP1.pdf
- [I1], [I2], [I11], [I20], [I21], [M1], [M2], [M15], [M16]: see `RESET_STANDARD.md`, section 8.
