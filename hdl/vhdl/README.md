# hdl/vhdl: VHDL-93 Studio Blocks

VHDL-93 RTL translations and shared infrastructure blocks for AXIL Studio (`docs/ROADMAP_VHDL.md`, Phase 0 and Phase 3).

| Path | Content | Status |
|---|---|---|
| `common/reset_bridge.vhd` | Reset bridge (T2, async assert / sync deassert) | Step 0.2 done |
| `interconnect/addrdecode.vhd` | 1:1 VHDL-93 translation of `hdl/v2005/interconnect/addrdecode.v` | Step 3.1 done |
| `interconnect/equiv_addrdecode.py` | V1 equivalence sets and V2 sweep for `addrdecode` | Step 3.1 done |
| `interconnect/sweep_addrdecode.log` | V2 sweep proof log (48 / 48 proven) | Step 3.1 done |

## VHDL-93 — addrdecode

`interconnect/addrdecode.vhd` is a 1:1 hand translation of `hdl/v2005/interconnect/addrdecode.v` (roadmap step 3.1): same entity, generic and port names, cycle-by-cycle behaviour, and synchronous reset + initial values kept until the reset refactor step.

- **Generic widths:** VHDL-93 generics cannot depend on other generics, so `SLAVE_ADDR` and `SLAVE_MASK` are fixed 2048-bit `std_logic_vector` generics (supporting `NS * AW <= 2048`, low `NS * AW` bits used) and `ACCESS_ALLOWED` is a fixed 64-bit `std_logic_vector` (low `NS` bits used).
- **Not translated:** the ZipCPU `ifdef FORMAL` section stays in `hdl/v2005/interconnect/addrdecode.v`.

### Verification (`tests/test_addrdecode_vhdl.py`)

Requires Yosys with the GHDL plugin (`yosys -m ghdl`):

- **V1:** `interconnect/equiv_addrdecode.py` proves the VHDL equivalent to the Verilog cycle by cycle (`equiv_make` / `equiv_simple` / `equiv_induct`, initial values included) for 8 parameter sets covering `NS` = 1, 4, 8, 16, `AW` = 12, 16, 32, `OPT_REGISTERED` x `OPT_LOWPOWER`, `OPT_NONESEL = 0` (`SINGLE_SLAVE` and `GENERAL_CASE` default slave 0), partial `ACCESS_ALLOWED`, overlapping slave windows, and 32-bit MSB-set masks.
- **V2:** `interconnect/sweep_addrdecode.log`, 48 seeded sets across `NS` in `(1, 2, 3, 4, 6, 8, 12, 16)`, `AW` in `(8, 12, 16, 20, 24, 32)`, `DW` in `(1, 3, 8, 16, 32, 38)`, all `(OPT_REGISTERED, OPT_LOWPOWER)` pairs, catch-all default slave 0, disabled slave 0, partial `ACCESS_ALLOWED`, overlapping regions, and MSB-set masks. **48 / 48 proven**.
- **Strict VHDL-93:** GHDL analyses `addrdecode.vhd` with `--std=93 -Wall` (no warnings) and elaborates (`ghdl --synth --std=93`) across multiple generic combinations.

### Resources, Verilog -> VHDL (Yosys)

Target families only: Microchip PolarFire (`synth_microchip`) and Intel Cyclone V (`synth_intel_alm`). There is no percentage tolerance; `tests/test_addrdecode_vhdl.py` only guards against a gross blow-up (1.5x). The 1:1 RTL shape is kept unchanged; final numbers come from Libero / Quartus (roadmap V8).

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

```bash
python3 hdl/vhdl/interconnect/equiv_addrdecode.py
python3 hdl/vhdl/interconnect/equiv_addrdecode.py --sweep hdl/vhdl/interconnect/sweep_addrdecode.log --jobs 4
```

### Libero (V8)

Microchip Libero SoC 2026.1 / Synplify Pro `Y-2026.03M` (`PolarFire MPF100T FCG484 STD`, `VHDL_93`), from `hdl/vhdl/interconnect/libero_addrdecode.log` (0 errors on all runs):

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
