# hdl/vhdl: VHDL-93 Studio Blocks

VHDL-93 RTL translations and shared infrastructure blocks for AXIL Studio (`docs/ROADMAP_VHDL.md`, Phase 0 and Phase 3).

| Path | Content | Status |
|---|---|---|
| `common/reset_bridge.vhd` | Reset bridge (T2, async assert / sync deassert) | Step 0.2 done |
| `interconnect/addrdecode.vhd` | Reset-refactored VHDL-93 `addrdecode` (`rst_n` async reset, no initial values) | Step 3.1 done |
| `interconnect/ref/addrdecode.vhd` | 1:1 VHDL-93 translation of `hdl/v2005/interconnect/addrdecode.v` (V3 gold, not exported) | Step 3.1 done |
| `interconnect/verif/equiv_addrdecode.py` | V1 equivalence sets and V2 sweep for `ref/addrdecode.vhd` | Step 3.1 done |
| `interconnect/reports/sweep_addrdecode.log` | V2 sweep proof log (48 / 48 proven) | Step 3.1 done |
| `interconnect/axilxbar.vhd` | Reset-refactored VHDL-93 `axilxbar` (`S_AXI_ARESETN` async reset, no initial values) | Step 3.1 done |
| `interconnect/ref/axilxbar.vhd` | 1:1 VHDL-93 translation of `hdl/v2005/interconnect/axilxbar.v` (V3 gold, not exported) | Step 3.1 done |
| `interconnect/verif/equiv_axilxbar.py` | V1 equivalence sets and V2 sweep for `ref/axilxbar.vhd` | Step 3.1 done |
| `interconnect/reports/sweep_axilxbar.log` | V2 sweep proof log (36 / 36 proven) | Step 3.1 done |
| `interconnect/verif/xbar_reset_v3.py` | V3 equivalence proof runner (`ref/` vs reset-refactored) | Step 3.1 done |
| `cmd_seq/cmd_seq_core.vhd` | Reset-refactored VHDL-93 `cmd_seq_core` (`ref/` holds 1:1 gold) | Step 3.4b done |
| `cmd_seq/cmd_seq.vhd` | Reset-refactored VHDL-93 `cmd_seq` (`ref/` holds 1:1 gold) | Step 3.4b done |
| `cmd_seq/cmd_seq_axi4.vhd` | Reset-refactored VHDL-93 `cmd_seq_axi4` (`ref/` holds 1:1 gold) | Step 3.4b done |
| `cmd_seq/verif/equiv_cmdseq.py` | V1 compositional equivalence and V2 sweep for `cmd_seq*` | Step 3.4 (1:1) done |
| `cmd_seq/reports/sweep.log` | V2 sweep proof log (48 / 48 proven) | Step 3.4 (1:1) done |
| `cmd_seq/verif/cmdseq_reset_v3.py` | V3 reset-refactor equivalence proof runner (`ref/` vs reset-refactored) | Step 3.4b done |
| `cmd_seq/reports/v3_run.log` | V3 run log | Step 3.4b done |
| `cmd_seq/reports/libero.log` | Libero V8 synthesis report | Step 3.4b done |
| `hexbus/*.vhd` | Reset-refactored VHDL-93 `hexbus_axil_top` + `_pk` + 11 leaves (`rst_n` / `S_AXI_ARESETN` async reset, no initial values) | Step 3.5 part 2 done |
| `hexbus/ref/*.vhd` | 1:1 VHDL-93 translations of `hexbus_axil_top` + `_pk` + 11 leaves (V3 gold, not exported) | Step 3.5 part 1 done |
| `hexbus/equiv_hexbus.py` | V1 / V2 SBY equivalence (`ref/` vs Verilog), compositional top proofs, and synth resource report | Step 3.5 part 1 done |
| `hexbus/hexbus_reset_v3.py` | V3 equivalence proof runner (`ref/` vs reset-refactored), mutations, and synth resource check | Step 3.5 part 2 done |
| `hexbus/sweep.log` | V2 sweep log (67 / 67 passed: 43 proven, 24 bounded, 0 failed) | Step 3.5 part 1 done |

## VHDL-93 — addrdecode

`interconnect/ref/addrdecode.vhd` is the 1:1 hand translation of `hdl/v2005/interconnect/addrdecode.v` (V3 gold, not exported). `interconnect/addrdecode.vhd` is the reset-refactored version following `docs/RESET_STANDARD.md` (roadmap step 3.1):

- **Reset (`rst_n`):** active-low asynchronous reset replaces the synchronous active-high `i_reset` port. Control registers `r_valid` (RST-09, RST-21) and `r_decode` (RST-09) reset asynchronously to `'0'` on `rst_n = '0'`. `r_addr` and `r_data` are split by `OPT_LOWPOWER`: when `OPT_LOWPOWER` is true they reset asynchronously to zero, and when `OPT_LOWPOWER` is false they sit in a clock-only `process (i_clk)` without reset (RST-11, RST-12, RST-13). No `:=` signal initial values (RST-07).
- **Generic widths:** VHDL-93 generics cannot depend on other generics, so `SLAVE_ADDR` and `SLAVE_MASK` are fixed 2048-bit `std_logic_vector` generics (supporting `NS * AW <= 2048`, low `NS * AW` bits used) and `ACCESS_ALLOWED` is a fixed 64-bit `std_logic_vector` (low `NS` bits used).
- **Not translated:** the ZipCPU `ifdef FORMAL` section stays in `hdl/v2005/interconnect/addrdecode.v`.

### Verification (`tests/test_addrdecode_vhdl.py`, `tests/test_interconnect_reset.py`)

Requires Yosys with the GHDL plugin (`yosys -m ghdl`):

- **V1:** `interconnect/verif/equiv_addrdecode.py` proves `ref/addrdecode.vhd` equivalent to the Verilog cycle by cycle (`equiv_make` / `equiv_simple` / `equiv_induct`, initial values included) for 8 parameter sets covering `NS` = 1, 4, 8, 16, `AW` = 12, 16, 32, `OPT_REGISTERED` x `OPT_LOWPOWER`, `OPT_NONESEL = 0` (`SINGLE_SLAVE` and `GENERAL_CASE` default slave 0), partial `ACCESS_ALLOWED`, overlapping slave windows, and 32-bit MSB-set masks.
- **V2:** `interconnect/reports/sweep_addrdecode.log`, 48 seeded sets across `NS` in `(1, 2, 3, 4, 6, 8, 12, 16)`, `AW` in `(8, 12, 16, 20, 24, 32)`, `DW` in `(1, 3, 8, 16, 32, 38)`, all `(OPT_REGISTERED, OPT_LOWPOWER)` pairs, catch-all default slave 0, disabled slave 0, partial `ACCESS_ALLOWED`, overlapping regions, and MSB-set masks. **48 / 48 proven**.
- **V3:** `interconnect/verif/xbar_reset_v3.py` proves refactored `addrdecode.vhd` equal to `ref/addrdecode.vhd` after reset (and around any later reset of >= 2 clocks) by full temporal induction across all **8 / 8** parameter sets (`o_addr` / `o_data` qualified by `o_valid` when `OPT_REGISTERED and not OPT_LOWPOWER`).
- **Strict VHDL-93 / V4:** `tests/test_vhdl_rules.py` passes all static rules (no `:=`, reset branch tests only `rst_n`, 7-bit ASCII, VHDL-93 only) and GHDL analyses both `addrdecode.vhd` and `ref/addrdecode.vhd` with `--std=93 -Wall` and elaborates (`ghdl --synth --std=93`) across multiple generic combinations.

### Resources — addrdecode

Target families only: Microchip PolarFire (`synth_microchip`) and Intel Cyclone V (`synth_intel_alm`). There is no percentage tolerance; tests only guard against a gross blow-up (1.5x + 4). Final numbers come from Libero / Quartus (roadmap V8).

**1:1 Verilog -> VHDL (`ref/addrdecode.vhd`, Yosys):**

| Set | PolarFire LUT | Cyclone V LUT | FF |
|---|---|---|---|
| `defaults` (NS 8, AW 32, DW 38) | 11 -> 11 | 9 -> 9 | 0 -> 0 |
| `xbar_reg_8s` (NS 8, AW 32, DW 3, OPT_REGISTERED) | 14 -> 15 | 12 -> 12 | 45 -> 45 |
| `reg_lp_4s_partial` (NS 4, AW 16, DW 8, REG+LP, ACCESS 0b1011) | 34 -> 34 | 32 -> 32 | 29 -> 29 |
| `single_default_comb` (NS 1, AW 12, DW 4, MASK=0) | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `single_masked_reg_lp` (NS 1, AW 12, DW 4, REG+LP) | 24 -> 24 | 21 -> 21 | 19 -> 19 |
| `default_slave0_reg` (NS 4, AW 16, DW 16, REG, slave 0 default) | 9 -> 9 | 7 -> 7 | 37 -> 37 |
| `overlap_denied0_lp` (NS 4, AW 16, DW 8, LP, ACCESS 0b1110) | 5 -> 5 | 4 -> 4 | 0 -> 0 |
| `wide_16s_32b_reg_lp` (NS 16, AW 32, DW 3, REG+LP, ACCESS 0xFFFE) | 72 -> 70 | 67 -> 68 | 52 -> 52 |

**Reset refactor (`ref/addrdecode.vhd` -> `addrdecode.vhd`, Yosys, V3):**

| Set | V3 | PolarFire LUT | PolarFire CARRY | PolarFire FF | PolarFire RAM | Cyclone V LUT | Cyclone V CARRY | Cyclone V FF | Cyclone V RAM |
|---|---|---|---|---|---|---|---|---|---|
| `defaults` (NS 8, AW 32, DW 38) | PROVEN | 11 -> 11 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 9 -> 9 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `xbar_reg_8s` (NS 8, AW 32, DW 3, REG) | PROVEN | 15 -> 13 | 0 -> 0 | 45 -> 45 | 0 -> 0 | 12 -> 11 | 0 -> 0 | 45 -> 45 | 0 -> 0 |
| `reg_lp_4s_partial` (NS 4, AW 16, DW 8, REG+LP) | PROVEN | 34 -> 33 | 0 -> 0 | 29 -> 29 | 0 -> 0 | 32 -> 31 | 0 -> 0 | 29 -> 29 | 0 -> 0 |
| `single_default_comb` (NS 1, AW 12, DW 4) | PROVEN | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `single_masked_reg_lp` (NS 1, AW 12, DW 4, REG+LP) | PROVEN | 24 -> 23 | 0 -> 0 | 19 -> 19 | 0 -> 0 | 21 -> 21 | 0 -> 0 | 19 -> 19 | 0 -> 0 |
| `default_slave0_reg` (NS 4, AW 16, DW 16, REG) | PROVEN | 9 -> 7 | 0 -> 0 | 37 -> 37 | 0 -> 0 | 7 -> 6 | 0 -> 0 | 37 -> 37 | 0 -> 0 |
| `overlap_denied0_lp` (NS 4, AW 16, DW 8, LP) | PROVEN | 5 -> 5 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 4 -> 4 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `wide_16s_32b_reg_lp` (NS 16, AW 32, DW 3, REG+LP) | PROVEN | 70 -> 88 | 0 -> 0 | 52 -> 52 | 0 -> 0 | 68 -> 64 | 0 -> 0 | 52 -> 52 | 0 -> 0 |

```bash
python3 hdl/vhdl/interconnect/verif/equiv_addrdecode.py
python3 hdl/vhdl/interconnect/verif/equiv_addrdecode.py --sweep hdl/vhdl/interconnect/reports/sweep_addrdecode.log --jobs 4
python3 hdl/vhdl/interconnect/verif/xbar_reset_v3.py addrdecode
```

### Libero (V8)

Microchip Libero SoC 2026.1 / Synplify Pro `Y-2026.03M` (`PolarFire MPF100T FCG484 STD`, `VHDL_93`), from `hdl/vhdl/interconnect/reports/libero_addrdecode.log` (0 errors on all runs):

| Set | LUT4 (Verilog -> VHDL) | DFF (Verilog -> VHDL) | ARI1 | RAM | MACC |
|---|---|---|---|---|---|
| `defaults` (NS 8, AW 32, DW 38) | 10 -> 10 | 0 -> 0 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `xbar_reg_8s` (NS 8, AW 32, DW 3, OPT_REGISTERED) | 14 -> 14 | 45 -> 45 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `reg_lp_4s_partial` (NS 4, AW 16, DW 8, REG+LP, ACCESS 0b1011) | 15 -> 15 | 29 -> 29 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `wide_16s_32b_reg_lp` (NS 16, AW 32, DW 3, REG+LP, ACCESS 0xFFFE) | 44 -> 44 | 52 -> 52 | 0 -> 0 | 0 -> 0 | 0 -> 0 |

- Wide `std_logic_vector` generics (`SLAVE_ADDR` and `SLAVE_MASK` at 2048 bits, `ACCESS_ALLOWED` at 64 bits) are accepted cleanly by Synplify when passed via `SYNPLIFY_OPTIONS` (`set_option -hdl_param -set`) as VHDL hex literals (`x"..."`). Plain bit strings without `x"` are parsed as decimal integers and overflow 32 bits.
- Both Verilog and VHDL synthesize to identical `LUT4` and `DFF` counts on every tested set, confirming constant propagation and denied-slave pruning (`r_decode(2)` pruned in `reg_lp_4s_partial`, `r_decode(0)` pruned in `wide_16s_32b_reg_lp`).

```bash
python scripts/libero_report.py --block addrdecode
```

## VHDL-93 — axilxbar

`interconnect/ref/axilxbar.vhd` is the 1:1 hand translation of `hdl/v2005/interconnect/axilxbar.v` (V3 gold, not exported). `interconnect/axilxbar.vhd` is the reset-refactored version following `docs/RESET_STANDARD.md` (roadmap step 3.1):

- **Dependencies:** refactored `axilxbar.vhd` instantiates refactored `interconnect/addrdecode.vhd` and refactored `hdl/vhdl/common/skidbuffer.vhd` (step 1.2), driving `rst_n => S_AXI_ARESETN` directly (no inverted `i_reset` signal, RST-04, RST-21). `ref/axilxbar.vhd` keeps `ref/addrdecode.vhd` and `ips/uart/vhdl/ref/skidbuffer.vhd`.
- **Reset (`S_AXI_ARESETN`):**
  - Control-path registers (`wgrant`, `swgrant`, `rgrant`, `srgrant`, `r_linger`/`linger_counter`, `r_swindex`, `r_srindex`, `r_mwindex`, `r_mrindex`, `axi_awvalid`, `axi_wvalid`, `axi_bready`, `axi_arvalid`, `axi_rready`, `r_bvalid`, `axi_bvalid`, `r_rvalid`, `axi_rvalid`, `awpending`/`swempty`/`swfull`, `missing_wdata`, `r_wdata_expected`, `rpending`/`srempty`/`srfull`) reset asynchronously on `S_AXI_ARESETN = '0'` (RST-09, RST-12, RST-21).
  - Dynamic clear conditions (`wgrant(N)(NS) = '1'` in `WRITE_LINGER`, `rgrant(N)(NS) = '1'` in `READ_LINGER`, `mwgrant(M) = '0'` / `mrgrant(M) = '0'` in slave outputs) stay synchronous inside `elsif rising_edge(S_AXI_ACLK)` (RST-13, RST-14).
  - Internal skid payload buffers (`r_bresp`, `r_rresp`, `r_rdata`) are read only when `r_bvalid`/`r_rvalid` is set and sit in clock-only `process (S_AXI_ACLK)` without async reset (RST-11, RST-12).
  - Output payload registers (`axi_awaddr/prot`, `axi_wdata/strb`, `axi_araddr/prot`, `axi_bresp`, `axi_rresp/rdata`) split into two generate branches: async reset to zero when `OPT_LOWPOWER` is true, and clock-only unreset datapath when `OPT_LOWPOWER` is false (RST-11, RST-12, RST-13).
  - No `:=` initial values on signals (RST-07).
- **Generic widths and derived constants:** VHDL-93 generics cannot depend on other generics, so `SLAVE_ADDR` and `SLAVE_MASK` are fixed 2048-bit `std_logic_vector` generics (supporting `NS * C_AXI_ADDR_WIDTH <= 2048`, low `NS * C_AXI_ADDR_WIDTH` bits used). Derived Verilog parameters (`LGLINGER`, `LGNM`, `LGNS`, `NMFULL`, `NSFULL`) are computed as architecture constants via VHDL-93 helper functions.
- **Not translated:** the ZipCPU `ifdef FORMAL` section stays in `hdl/v2005/interconnect/axilxbar.v`.

### Verification (`tests/test_axilxbar_vhdl.py`, `tests/test_interconnect_reset.py`)

Requires Yosys with the GHDL plugin (`yosys -m ghdl`):

- **V1:** `interconnect/verif/equiv_axilxbar.py` proves `ref/axilxbar.vhd` equivalent to the Verilog cycle by cycle (`equiv_make` / `equiv_simple` / `equiv_induct`, initial values included) for 9 parameter sets covering `defaults` (`NM=4, NS=8, AW=32, DW=32`, gated under `AXIL_LONG_PROOFS=1`, 265.1s), `NM` in `(1, 2, 3, 4)`, `NS` in `(1, 2, 3, 4, 8)`, `C_AXI_ADDR_WIDTH` / `C_AXI_DATA_WIDTH` in `(8, 12, 16, 32)`, `OPT_LOWPOWER` in `(0, 1)`, `OPT_LINGER` in `(0, 1, 2, 3, 4)`, `LGMAXBURST` in `(2, 3, 4, 5)`, catch-all slave 0, and unmapped addresses. **9 / 9 proven**.
- **V2:** `interconnect/reports/sweep_axilxbar.log`, 36 seeded sets across `NM=1..4 x NS=1..4`, `C_AXI_ADDR_WIDTH` in `(8, 12, 16)`, `C_AXI_DATA_WIDTH` in `(8, 16, 32)`, `OPT_LOWPOWER` in `(0, 1)`, `OPT_LINGER` in `(0, 1, 2, 4, 8)`, `LGMAXBURST` in `(2, 3, 4, 5)`, disjoint, default-slave-0, and overlapping address maps. **36 / 36 proven** (worst PolarFire LUT difference `+4.2%`, `FF` counts identical on every set, `CARRY` differs in 26 sets due to counter carry-chain mapping).
- **V3:** `interconnect/verif/xbar_reset_v3.py` proves refactored `axilxbar.vhd` equal to `ref/axilxbar.vhd` after reset and around any later reset (>= 2 clocks). Full induction does not converge (length >= 20, ~960k SAT variables), so every set is a bounded proof from reset (roadmap principle 6): 10 clocks (`m1_s1_default_map`, `m1_s2_unmapped_lp`, `m2_s1_masked_linger`), 8 (`m2_s2_default_s0_nolp`), 7 (`m2_s3_unmapped_lp`, `m3_s2_nonpow2_m`), 6 (`m2_s4_wide_32b`, `m4_s4_nolp`) and 5 (`defaults`, `AXIL_LONG_PROOFS=1`, ~560 s; 6 clocks exceed the 900 s limit). **9 / 9 bounded, 0 failed.** With `OPT_LOWPOWER = 0` the unreset payload outputs (`M_AXI_AWADDR/AWPROT`, `M_AXI_WDATA/WSTRB`, `M_AXI_ARADDR/ARPROT`, `S_AXI_BRESP`, `S_AXI_RDATA/RRESP`) are compared per lane while their valid bit is 1 (`hdlproof.check_v3(qualify=...)`, valid vectors split into lanes).
- **Mutation:** removing the asynchronous reset of the `S_AXI_BVALID` register (`s_bvalid_proc`) fails V3 (`test_forgotten_reset_is_caught_axilxbar`).
- **Strict VHDL-93 / V4:** `tests/test_vhdl_rules.py` passes all static rules on refactored `axilxbar.vhd`; GHDL analyses `skidbuffer.vhd`, `addrdecode.vhd`, `axilxbar.vhd` and their `ref/` versions with `--std=93 -Wall` (no warnings) and elaborates (`ghdl --synth --std=93`) across multiple generic combinations.

### Resources, Verilog -> VHDL (Yosys)

Target families only: Microchip PolarFire (`synth_microchip`) and Intel Cyclone V (`synth_intel_alm`). There is no percentage tolerance; `tests/test_axilxbar_vhdl.py` checks the 1.5x guard on `LUT`, `FF`, `RAM`, and combined `LUT + CARRY` (Yosys maps GHDL's small burst/linger counters and comparators to `ARI1` / `MISTRAL_ALUT_ARITH` carry cells instead of LUTs, trading LUTs for CARRY while keeping `FF` 100% identical on every set). The 1:1 RTL shape is kept unchanged; final numbers come from Libero / Quartus (roadmap V8).

| Set | PolarFire LUT | PolarFire CARRY | Cyclone V LUT | Cyclone V CARRY | FF |
|---|---|---|---|---|---|
| `defaults` (NM 4, NS 8, AW 32, DW 32, LP 1, LINGER 4) | 5805 -> 6090 | 84 -> 124 | 4407 -> 4231 | 120 -> 164 | 2244 -> 2244 |
| `m1_s1_default_map` (NM 1, NS 1, AW 8, DW 8, LP 0, LINGER 0) | 108 -> 108 | 0 -> 0 | 109 -> 110 | 4 -> 6 | 139 -> 139 |
| `m1_s2_unmapped_lp` (NM 1, NS 2, AW 8, DW 8, LP 1, LINGER 1) | 241 -> 233 | 8 -> 14 | 225 -> 225 | 6 -> 19 | 192 -> 192 |
| `m2_s1_masked_linger` (NM 2, NS 1, AW 8, DW 8, LP 1, LINGER 2) | 425 -> 383 | 16 -> 28 | 370 -> 380 | 24 -> 50 | 274 -> 274 |
| `m2_s2_default_s0_nolp` (NM 2, NS 2, AW 8, DW 8, LP 0, LINGER 4) | 428 -> 424 | 36 -> 52 | 402 -> 401 | 52 -> 70 | 322 -> 322 |
| `m2_s3_unmapped_lp` (NM 2, NS 3, AW 12, DW 16, LP 1, LINGER 0) | 796 -> 827 | 30 -> 50 | 709 -> 670 | 44 -> 66 | 503 -> 503 |
| `m3_s2_nonpow2_m` (NM 3, NS 2, AW 8, DW 8, LP 1, LINGER 3) | 932 -> 859 | 24 -> 42 | 751 -> 707 | 36 -> 75 | 452 -> 452 |
| `m2_s4_wide_32b` (NM 2, NS 4, AW 32, DW 32, LP 1, LINGER 4) | 1676 -> 1447 | 42 -> 62 | 1408 -> 1333 | 60 -> 82 | 1078 -> 1078 |
| `m4_s4_nolp` (NM 4, NS 4, AW 8, DW 8, LP 0, LINGER 2) | 1618 -> 1526 | 32 -> 56 | 1155 -> 1125 | 48 -> 100 | 696 -> 696 |


**Reset refactor (`ref/axilxbar.vhd` -> `axilxbar.vhd`, Yosys, V3):** `defaults` is proven only with `AXIL_LONG_PROOFS=1` and is not in this table (its 1:1 numbers are above).

| Set | V3 | PolarFire LUT | PolarFire CARRY | PolarFire FF | PolarFire RAM | Cyclone V LUT | Cyclone V CARRY | Cyclone V FF | Cyclone V RAM |
|---|---|---|---|---|---|---|---|---|---|
| `m1_s1_default_map` | BOUNDED(10) | 108 -> 108 | 0 -> 0 | 139 -> 139 | 0 -> 0 | 110 -> 107 | 6 -> 6 | 139 -> 139 | 0 -> 0 |
| `m1_s2_unmapped_lp` | BOUNDED(10) | 233 -> 272 | 14 -> 14 | 192 -> 192 | 0 -> 0 | 225 -> 256 | 19 -> 19 | 192 -> 192 | 0 -> 0 |
| `m2_s1_masked_linger` | BOUNDED(10) | 383 -> 423 | 28 -> 28 | 274 -> 274 | 0 -> 0 | 380 -> 348 | 50 -> 50 | 274 -> 274 | 0 -> 0 |
| `m2_s2_default_s0_nolp` | BOUNDED(8) | 424 -> 412 | 52 -> 52 | 322 -> 322 | 0 -> 0 | 401 -> 389 | 70 -> 70 | 322 -> 322 | 0 -> 0 |
| `m2_s3_unmapped_lp` | BOUNDED(7) | 827 -> 777 | 50 -> 50 | 503 -> 503 | 0 -> 0 | 670 -> 651 | 66 -> 66 | 503 -> 503 | 0 -> 0 |
| `m3_s2_nonpow2_m` | BOUNDED(7) | 859 -> 861 | 42 -> 42 | 452 -> 452 | 0 -> 0 | 707 -> 656 | 75 -> 75 | 452 -> 452 | 0 -> 0 |
| `m2_s4_wide_32b` | BOUNDED(6) | 1447 -> 1652 | 62 -> 62 | 1078 -> 1078 | 0 -> 0 | 1333 -> 1293 | 82 -> 82 | 1078 -> 1078 | 0 -> 0 |
| `m4_s4_nolp` | BOUNDED(6) | 1526 -> 1484 | 56 -> 56 | 696 -> 696 | 0 -> 0 | 1125 -> 1070 | 100 -> 100 | 696 -> 696 | 0 -> 0 |

```bash
python3 hdl/vhdl/interconnect/verif/equiv_axilxbar.py
python3 hdl/vhdl/interconnect/verif/equiv_axilxbar.py --sweep hdl/vhdl/interconnect/reports/sweep_axilxbar.log --jobs 1
python3 hdl/vhdl/interconnect/verif/xbar_reset_v3.py axilxbar

## VHDL-93 — cmd_seq

`cmd_seq/cmd_seq_core.vhd`, `cmd_seq/cmd_seq.vhd`, and `cmd_seq/cmd_seq_axi4.vhd` are 1:1 hand translations of `hdl/cmd_seq/rtl/cmd_seq_core.v`, `cmd_seq.v`, and `cmd_seq_axi4.v` (roadmap step 3.4, part 1): identical entity, generic, and port names, cycle-by-cycle behaviour, synchronous reset, and `:=` signal initial values kept until the reset-refactor step.

- **Memories and write-port priority:** `imem` (`2^IMEM_AW x 64`), `dmem` (`2^(DMEM_AW+1) x 32`, dual-port read-first), and `stk` (`4 x IMEM_AW`) are inferred as VHDL array signals with `syn_ramstyle = "lsram"` and `ram_style = "block"` on `imem` / `dmem`. Inside `dmem_proc`, Port B (`b_we`) precedes Port A (`core_d_we`) so Port A wins on a same-address simultaneous write, matching Yosys's write-port priority for the two `always @(posedge clk)` blocks in `cmd_seq.v`.
- **No `skidbuffer`, no `` `ifdef FORMAL ``:** `cmd_seq` does not instantiate `skidbuffer`; ZipCPU `` `ifdef FORMAL `` blocks stay in `hdl/cmd_seq/rtl/`.

### Verification (`tests/test_cmdseq_vhdl.py`)

Requires Yosys with the GHDL plugin (`yosys -m ghdl`):

- **V1:** `cmd_seq/verif/equiv_cmdseq.py` proves 10 / 10 parameter sets unbounded (`0` unproven, identical FF initial values): `cmd_seq_core` directly via `hdlproof.check_v1`, and `cmd_seq` / `cmd_seq_axi4` compositionally across explicit cut-point boundaries (`u_core`, `u_cmd_seq`) on a single elaboration per side so generic propagation and all RAM contents are checked.
- **V2:** `cmd_seq/reports/sweep.log`, 48 seeded sets across `cmd_seq_core` (16 sets, `IMEM_AW` 1..16, `DMEM_AW` 1..13, `BUS_TIMEOUT` 0..65535), `cmd_seq` (24 sets, `IMEM_AW` 1..10, `DMEM_AW` 1..9, `ADDR_CHECK` 0/1, `PT_TIMEOUT` 1..65535, `BUS_TIMEOUT` 0..1024, MSB-set 32-bit `FWD_*` masks and empty-subsystem `FWD_BASE=1, FWD_MASK=0`), and `cmd_seq_axi4` (8 sets, `S_ID_WIDTH`/`M_ID_WIDTH` 1..16, including defaults). **48 / 48 proven**.
- **Mutations & Strict VHDL-93:** `tests/test_cmdseq_vhdl.py` catches 3 / 3 injected mutations (core ALU error, hardcoded `u_core` `SELF_ID` generic, swapped `dmem_proc` priority) and passes `ghdl -a --std=93 -Wall`, `ghdl -e --std=93`, and `ghdl --synth --std=93` across defaults and non-default generics.

### Resources, Verilog -> VHDL (Yosys)

On PolarFire (`synth_microchip`), `init` attributes are cleared after `map_ffram` (`-run :map_ffs; setattr -unset init w:*; -run map_ffs:`) so initialized `stk` / small arrays legalize cleanly. Yosys maps Verilog `R[0..15]` muxes to `MX4` cells (`489` on core defaults) and GHDL's flattened muxes to `CFG4` (`9 MX4`), so raw `CFG` counts are higher while `CFG + 2*MX4` is within `+12%` and `FF` / `RAM` counts match 1:1 on both PolarFire and Cyclone V:

| Set | PolarFire `CFG` | PolarFire `FF` | PolarFire `RAM` | Cyclone V `LUT` | Cyclone V `FF` | Cyclone V `RAM` |
|---|---|---|---|---|---|---|
| `core_defaults` (`cmd_seq_core`) | 1344 -> 2578 | 795 -> 795 | 0 -> 0 | 1665 -> 1987 | 795 -> 795 | 0 -> 0 |
| `seq_defaults` (`cmd_seq`, 9/8) | 2515 -> 3831 | 1420 -> 1420 | 4 -> 4 | 36681 -> 36677 | 17867 -> 17867 | 4 -> 4 |
| `seq_small` (`cmd_seq`, 3/2) | 2331 -> 3579 | 1406 -> 1406 | 8 -> 8 | 3298 -> 3345 | 2236 -> 2236 | 0 -> 0 |
| `seq_addr_check` (`cmd_seq`, 4/3) | 2354 -> 3606 | 1419 -> 1419 | 8 -> 8 | 3607 -> 3750 | 1930 -> 1930 | 2 -> 2 |
| `axi4_defaults` (`cmd_seq_axi4`, 9/8) | 2491 -> 3846 | 1422 -> 1422 | 4 -> 4 | 36575 -> 36760 | 17869 -> 17869 | 4 -> 4 |
| `axi4_ids_addr_check` (`cmd_seq_axi4`, 3/2) | 2345 -> 3528 | 1414 -> 1414 | 8 -> 8 | 3180 -> 3335 | 2244 -> 2244 | 0 -> 0 |

```bash
python3 hdl/vhdl/cmd_seq/verif/equiv_cmdseq.py
python3 hdl/vhdl/cmd_seq/verif/equiv_cmdseq.py --sweep hdl/vhdl/cmd_seq/reports/sweep.log --jobs 2
```

## VHDL-93 — hexbus

`hdl/vhdl/hexbus/ref/` holds the 1:1 hand translation of the AXI4-Lite hexbus Debug Bridge master (`hexbus_axil_top`, `hexbus_axil_top_pk`, and all 11 leaf modules it instantiates, V3 gold, not exported). `hdl/vhdl/hexbus/*.vhd` holds the reset-refactored versions following `docs/RESET_STANDARD.md` (roadmap step 3.5 part 2):

- **Translated & refactored (13 modules):** `hbdechex`, `hbpack`, `hbdeword`, `hbgenhex`, `hbidle`, `hbnewline`, `hbints`, `hbauto`, `hbexecaxi`, `rxuartlite`, `txuartlite`, `hexbus_axil_top`, `hexbus_axil_top_pk`.
- **Skipped (5 unused modules in `hdl/v2005/hexbus/`):** `hbbus` (Wishbone top), `hbexec` (Wishbone executor), `hbconsole` (Wishbone + console top), `console` (Wishbone console slave), and `hbaxil` (standalone UART-less AXI4-Lite wrapper without `S_AXI_ARESETN`, unused by `hexbus_axil_top`, export, and tests).
- **Reset refactor (`rst_n` / `S_AXI_ARESETN`, RST-01..RST-24):**
  - `hexbus_axil_top` drives `rst_n => S_AXI_ARESETN` directly into all 11 leaves with no combinational logic or inversion (RST-04, RST-21). Hexbus `'T'` (`dec_reset`) stays a strictly synchronous soft reset `i_reset` on the 8 protocol leaves (`hbpack`, `hbauto`, `hbexecaxi`, `hbints`, `hbidle`, `hbdeword`, `hbgenhex`, `hbnewline`; RST-14). `hexbus_axil_top_pk` is pure combinational wiring.
  - All control-path registers, handshake `*VALID` / `*READY` outputs (RST-21, AXV-05), and pin-driving TX registers (`txuartlite` `uart_tx_r` + `lcl_data` to idle `'1'`, RST-19) reset asynchronously on `rst_n = '0'` to compile-time constants (RST-08, RST-09, RST-12, RST-13).
  - Pure datapath registers (`hbdechex.r_dh_bits`, `hbpack.r_word`/`pck_word_r`, `hbdeword.r_word`/`dw_bits_r`, `hbgenhex.gx_char_r`, `hbnewline.nl_byte_r`, `hbints.int_word_r`, `hbauto.cmd_word_r`/`pend_word`/`period_val`, `hbexecaxi.axi_wdata_r` when `not OPT_LOWPOWER`, `rxuartlite.data_reg`/`data_r`) sit in unreset clock-only `process (i_clk)` blocks (RST-11, RST-12).
  - `hbauto.scan_mem` stays in a dedicated unreset single-write-port clock-only process (RST-10, RST-12), preserving distributed RAM inference (`RAM 3` PolarFire / `RAM 30` Cyclone V, `FF 202`).
  - `rxuartlite` carries side-by-side Quartus (`altera_attribute` with `SYNCHRONIZER_IDENTIFICATION FORCED` on `q_uart`) and Synplify Pro (`syn_preserve`) attributes on the 2-FF RX CDC synchronizer (RST-24).
  - No `:=` initial values on any signal (RST-07); every entity header documents every register's reset rule.
- **Translation notes:**
  - `hexbus_axil_top_pk` forwards `CLK_FREQ_HZ`, `BAUD_RATE`, and `C_AXI_ADDR_WIDTH` (range `8 to 32`) with defaults matching `hexbus_axil_top_pk.v` (`50 MHz`, `115200`, `32`), zero-extending narrow addresses to 32 bits inside `MASTER_AXI_REQ`.
  - `` `ifdef FORMAL `` and `` `ifdef VERIFIC_SVA `` blocks are not translated.

### Verification (`tests/test_hexbus_vhdl.py`, `tests/test_vhdl_rules.py`)

Requires SymbiYosys (`sby`) and Yosys with the GHDL plugin (`yosys -m ghdl`):

- **V1 (1:1 `ref/` vs Verilog, 13 / 13 passed, 0 failed):** `hbdechex`, `hbpack`, `hbdeword`, `hbgenhex`, `hbnewline`, `hbints`, `hbexecaxi`, `txuartlite` proven unbounded (`abc pdr`, 0.2–2.2 s); `hexbus_axil_top` (vs `.v`) and `hexbus_axil_top_pk` (vs `.v`) proven unbounded compositionally (`smtbmc yices`, 0.5 s); `hbidle` (`256`, 31.9 s, `btor btormc`), `rxuartlite` (`256`, 126.9 s, `btor btormc`), and `hbauto` (`32`, 241.5 s, `smtbmc bitwuzla`) bounded.
- **V2 (`hdl/vhdl/hexbus/sweep.log`, 1:1 `ref/` vs Verilog, 67 / 67 passed, 0 failed):** **43 proven**, **24 bounded** (`hbidle` 256, `rxuartlite` 9 / 12 at 128–256, `txuartlite` 7 / 12 at 256, `hbauto` 7 / 7 at 32 across `MAX_SCAN` 1..32).
- **V3 (`hdl/vhdl/hexbus/hexbus_reset_v3.py`, `ref/` vs refactored, 29 / 29 passed, 0 failed):**
  - **21 proven unbounded:** `hbdechex` (`abc pdr`, 0.3 s), `hbpack` (0.4 s), `hbdeword` (0.5 s), `hbgenhex` (0.2 s), `hbnewline` (0.2 s), `hbints` (0.3 s), `hbexecaxi` 4 / 4 (`AW=30/6 x LP=0/1`, 0.4–0.6 s), `rxuartlite` `TIMER_BITS=4, CPB=4` (2.8 s), `txuartlite` 3 / 4 (`defaults` 3.4 s, `TB=4, CPB=4` 1.4 s, `TB=8, CPB=16` 7.0 s), `hexbus_axil_top` 4 / 4 compositional (`smtbmc yices`, 0.5 s), and `hexbus_axil_top_pk` 3 / 3 compositional (`smtbmc yices`, 0.4 s).
  - **8 bounded:** `hbidle` (`512`, `btor btormc`, 57.7 s), `rxuartlite` (`defaults` `512` 128.6 s, `TB=8, CPB=16` `256` 704.9 s, `TB=24, CPB=434` `512` 251.5 s), `txuartlite` (`TB=24, CPB=434` `512` 254.6 s), and `hbauto` 3 / 3 (`defaults`, `MAX_SCAN=2`, `MAX_SCAN=4` at `32`, `smtbmc bitwuzla`, 783.8–891.5 s).
- **Mutations:** 6 / 6 V1 mutations caught against `ref/`; **5 / 5 V3 mutations caught** (`hbpack` `cmd_loaded` async reset drop, `hbexecaxi` `AWVALID` async reset drop, `txuartlite` `uart_tx_r` wrong reset level `'0'`, `hbints` `pending_interrupt` soft reset drop, and `hexbus_axil_top` gated `rst_n`, 0.1–0.3 s each).
- **Strict VHDL-93 / V4:** `tests/test_vhdl_rules.py` passes on all 13 refactored files (the 11 initialized `ref/` leaf files stay under the 1:1 exception); `ghdl -a --std=93 -Wall` (zero warnings), `ghdl -e --std=93`, and `ghdl --synth --std=93` pass across default and non-default generics and reject 4 / 4 out-of-range generics.

### Resources — hexbus (`ref/` -> refactored, Yosys)

PolarFire counts each `MX4` as 2 LUTs (`eff_LUT = LUT + 2 * MX4`). `FF` and `RAM` counts are **100% identical** across all 13 modules (`661` FF and `3` / `30` RAM on the top). Observed Yosys mapping artifacts (code intentionally not reshaped for Yosys):
- **`hbidle` LUT (`8 -> 70` PF, `15 -> 73` CV):** in `ref/hbidle.vhd`, `idl_word_r` (34 bits) had no async reset so Yosys mapped `elsif i_busy = '0' then idl_word_r <= IDLE_WORD` onto `SLE` sync load (`SLn` + `EN`, 0 mux LUTs); adding `rst_n = '0' => IDLE_WORD` prevents Yosys from matching sync-load+enable on `$adff`, expanding the 34-bit sync-load+enable into 66 mux LUTs (in `hexbus_axil_top`, total PF LUT is `869 -> 978` = `+12.5%`, CV `708 -> 731` = `+3.2%`, well under `1.5x + 4`).
- **`CARRY` shifts (`hbauto` PF `160 -> 162`, CV `198 -> 170`; `rxuartlite` CV `36 -> 35` despite identical `prep` arithmetic cells; `hexbus_axil_top` vs `hexbus_axil_top_pk` PF `338` vs `335`, CV `400 -> 375` / `404 -> 375`):** pure Yosys carry-extraction heuristic differences when control and datapath FFs split between `$adff` and `$dff`.

| Module | PF eff_LUT (`ref` -> new) | PF CARRY | CV LUT (`ref` -> new) | CV CARRY | FF | RAM (PF / CV) |
|---|---|---|---|---|---|---|
| `hbdechex` | 35 -> 32 | 0 -> 0 | 23 -> 21 | 0 -> 0 | 7 -> 7 | 0 / 0 |
| `hbpack` | 37 -> 5 | 0 -> 0 | 36 -> 4 | 0 -> 0 | 70 -> 70 | 0 / 0 |
| `hbdeword` | 46 -> 45 | 4 -> 4 | 43 -> 44 | 5 -> 5 | 42 -> 42 | 0 / 0 |
| `hbgenhex` | 31 -> 31 | 0 -> 0 | 10 -> 11 | 0 -> 0 | 8 -> 8 | 0 / 0 |
| `hbidle` | 8 -> 70 | 31 -> 31 | 15 -> 73 | 31 -> 31 | 66 -> 66 | 0 / 0 |
| `hbnewline` | 20 -> 22 | 0 -> 0 | 25 -> 18 | 0 -> 0 | 11 -> 11 | 0 / 0 |
| `hbints` | 13 -> 14 | 0 -> 0 | 17 -> 17 | 0 -> 0 | 39 -> 39 | 0 / 0 |
| `hbauto` | 462 -> 496 | 160 -> 162 | 331 -> 338 | 198 -> 170 | 202 -> 202 | 3->3 / 30->30 |
| `hbexecaxi` | 121 -> 151 | 60 -> 60 | 84 -> 85 | 62 -> 62 | 104 -> 104 | 0 / 0 |
| `rxuartlite` | 51 -> 48 | 24 -> 24 | 56 -> 57 | 36 -> 35 | 46 -> 46 | 0 / 0 |
| `txuartlite` | 36 -> 54 | 28 -> 28 | 38 -> 58 | 29 -> 29 | 39 -> 39 | 0 / 0 |
| `hexbus_axil_top` | 869 -> 978 | 335 -> 338 | 708 -> 731 | 400 -> 375 | 661 -> 661 | 3->3 / 30->30 |
| `hexbus_axil_top_pk` | 853 -> 964 | 335 -> 335 | 652 -> 720 | 404 -> 375 | 661 -> 661 | 3->3 / 30->30 |

```bash
python3 hdl/vhdl/hexbus/equiv_hexbus.py
python3 hdl/vhdl/hexbus/equiv_hexbus.py --sweep hdl/vhdl/hexbus/sweep.log --jobs 2
python3 hdl/vhdl/hexbus/equiv_hexbus.py --synth
python3 hdl/vhdl/hexbus/hexbus_reset_v3.py --jobs 2
python3 hdl/vhdl/hexbus/hexbus_reset_v3.py --mutations
python3 hdl/vhdl/hexbus/hexbus_reset_v3.py --synth
```
