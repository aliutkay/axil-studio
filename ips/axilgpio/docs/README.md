# axilgpio — AXI4-Lite GPIO

ZipCPU `axilgpio` (wb2axip, Apache-2.0): outputs with load / set / clear / toggle registers, inputs with
change detection and an interrupt.

This folder is an AXIL Studio **IP package** (see `ips/README.md`): the library `axilgpio.axlib.json`,
the RTL in `hdl/` and the HDL generator in `generator/`.

## Files
| Path | Content |
|---|---|
| `hdl/axilgpio.v` | The core (Verilog-2005, no `localparam`); needs `@studio/hdl/v2005/common/skidbuffer.v` |
| `hdl/axilgpio_pk.v` | HDL Designer wrapper with packed `SLAVE_AXI_REQ/RSP` ports |
| `hdl/axilgpio_a32.v` | Wrapper with a 32-bit AXI address (the core uses `[4:0]`) |
| `hdl/axilgpio_axi4.v` | Full AXI4 slave wrapper (IDs, one transfer at a time in each direction) |
| `vhdl/axilgpio.vhd` | Reset-refactored VHDL-93 core (`S_AXI_ARESETN` async reset, no initial values; see *Reset*); needs `hdl/vhdl/common/skidbuffer.vhd` |
| `vhdl/axilgpio_pk.vhd` | VHDL-93 HDL Designer packed wrapper (`SLAVE_AXI_REQ/RSP` + generics passed through to `axilgpio`) |
| `vhdl/ref/axilgpio.vhd` | 1:1 VHDL-93 translation of `hdl/axilgpio.v` (V3 gold, not exported); needs `ips/uart/vhdl/ref/skidbuffer.vhd` |
| `vhdl/verif/equiv.py` | Equivalence proof of `vhdl/ref/axilgpio.vhd` against `hdl/axilgpio.v` (V1 sets and V2 sweep) |
| `vhdl/verif/gpio_reset_v3.py` | V3 equivalence proof (`vhdl/ref/axilgpio.vhd` vs reset-refactored `vhdl/axilgpio.vhd`) |
| `vhdl/verif/pk_equiv.py` | SymbiYosys + GHDL miter proof and Yosys FF comparison for `vhdl/axilgpio_pk.vhd` |
| `generator/` | HDL generator: number of outputs and inputs, outputs after reset, skid buffer → `NOUT`, `NIN`, `DEFAULT_OUTPUT`, `OPT_SKIDBUFFER` |

## Registers
| Offset | Name | Access | |
|---|---|---|---|
| `0x00` | LOAD | RW | Output data: a write replaces all outputs; a read returns them |
| `0x04` | SET | WO | Outputs where a 1 is written are set (a read returns the outputs) |
| `0x08` | CLEAR | WO | Outputs where a 1 is written are cleared (a read returns the outputs) |
| `0x0C` | TOGGLE | WO | Outputs where a 1 is written are inverted (a read returns the outputs) |
| `0x10` | IN_DATA | RO | Inputs after a 2-flip-flop synchroniser |
| `0x14` | CHANGED | RW | An input changed since it was cleared; write 1 to clear (W1C) |
| `0x18` | INT_MASK | RW | 1 = a change of this input raises o_int. The RTL is `o_int = \|(MASK & CHANGED)`; its header comment says the opposite |
| `0x1C` | INT_ACTIVE | RO | CHANGED & INT_MASK: the inputs that raise o_int |

In AXIL Studio the register map, the value meanings and the descriptions are in the library; the
register structure is fixed (it is the core's), so the Register Map Editor keeps it locked.

## VHDL-93
`vhdl/ref/axilgpio.vhd` is the 1:1 hand translation of `hdl/axilgpio.v` (roadmap step 2.1, V3 gold, not
exported): same entity, generic and port names, synchronous reset and initial values. `vhdl/axilgpio.vhd`
is the reset-refactored version (step 2.2, see *Reset*); compile `hdl/vhdl/common/skidbuffer.vhd`, then
`vhdl/axilgpio.vhd`. `DEFAULT_OUTPUT` is a 32-bit generic (VHDL-93 generics cannot depend on `NOUT`);
only its low `NOUT` bits are used. Not translated: the ZipCPU `FORMAL` section. The `_pk` wrapper
now has a VHDL-93 version (`vhdl/axilgpio_pk.vhd`, step 2.3); `_a32` and `_axi4` are still Verilog.

How the 1:1 translation is checked (`tests/test_gpio_vhdl.py`; needs Yosys with the GHDL plugin):
- V1: `vhdl/verif/equiv.py` proves `vhdl/ref/axilgpio.vhd` equal to the Verilog, cycle by cycle (Yosys `equiv_make` /
  `equiv_simple` / `equiv_induct`, initial values included), for 6 parameter sets, and compares the
  resources for the target families (PolarFire with Yosys `synth_microchip`, Cyclone V with
  `synth_intel_alm`). With `OPT_LOWPOWER` and the write skid buffer, Yosys simplifies the upper bits
  of the skid buffer output that the GPIO never reads differently on the two sides; that one
  internal net is left unpaired (`hdlproof` `no_match`). Every output is still compared, and a
  deliberately wrong VHDL (SET of byte 3 as XOR) still fails with it.
- V2: `vhdl/reports/sweep.log`, 88 sets: `NOUT` 1, 2, 7, 8, 9, 15, 16, 17, 24, 31, 32 times `NIN` 0, 1, 5, 8, 9,
  16, 31, 32, every `OPT_SKIDBUFFER` x `OPT_LOWPOWER` pair in turn, address widths 5 / 6 / 12 and a
  random `DEFAULT_OUTPUT` per set. **88 / 88 proven** (about 3 minutes with 3 jobs). Its resource
  columns were recorded with an earlier Yosys flow; the proofs are what counts.
- GHDL analyses the file with `--std=93 -Wall` (no warnings) and elaborates it with several generics.

Resources, Verilog -> VHDL (Yosys; FF counts are equal in every set). The read data multiplexer is
kept as the 1:1 translation of the Verilog `casez`; the two mappers disagree on it (PolarFire +21 %,
Cyclone V -1 % for the defaults), so it is not reshaped for a Yosys count. The test only stops a
gross blow-up; final numbers come from Libero / Quartus (roadmap V8).

| Set | PolarFire LUT | Cyclone V LUT | FF |
|---|---|---|---|
| defaults (NOUT 30, NIN 5) | 183 -> 222 | 143 -> 141 | 131 |
| NOUT 32, NIN 32 | 416 -> 391 | 276 -> 302 | 272 |
| NOUT 8, NIN 0 | 37 -> 37 | 42 -> 39 | 32 |
| NOUT 1, NIN 1, no skid buffer | 20 -> 21 | 16 -> 16 | 11 |
| NOUT 12, NIN 9, OPT_LOWPOWER | 160 -> 171 | 125 -> 125 | 95 |
| NOUT 17, NIN 20, no skid buffer, OPT_LOWPOWER, 8-bit address | 218 -> 208 | 144 -> 150 | 141 |

```
python3 vhdl/verif/equiv.py                                   # the 6 V1 sets
python3 vhdl/verif/equiv.py --sweep vhdl/reports/sweep.log --jobs 3   # V2 sweep, add --resume to continue
```

### Libero (V8)

Microchip Libero SoC 2026.1 / Synplify Pro `Y-2026.03M` (`PolarFire MPF100T FCG484 STD`, `VHDL_93`), from `ips/axilgpio/vhdl/reports/libero.log` (0 errors on all runs):

| Set | LUT4 (Verilog -> VHDL) | DFF (Verilog -> VHDL) | ARI1 (V -> H) | RAM | MACC |
|---|---|---|---|---|---|
| `defaults` (NOUT 30, NIN 5) | 187 -> 187 | 131 -> 131 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `nout8_nin0` (NOUT 8, NIN 0) | 48 -> 48 | 32 -> 32 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `nout12_nin9_lp` (NOUT 12, NIN 9, OPT_LOWPOWER 1) | 166 -> 165 | 95 -> 95 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `nout17_nin20_noskid_lp` (NOUT 17, NIN 20, no skid buffer, OPT_LOWPOWER 1, AW 8) | 205 -> 200 | 141 -> 141 | 12 -> 12 | 0 -> 0 | 0 -> 0 |

- **`NOUT=32, NIN=32` Synplify finding on Verilog**: Probed separately with `NOUT=32, NIN=32, DEFAULT_OUTPUT=0xA5C30F81`. The original Verilog (`ips/axilgpio/hdl/axilgpio.v:467`, `assign unused_inputs = &{ 1'b0, wstrb_mask[31:NIN] };`) fails Synplify with `@E: CS101 | Index 32 is out of range for variable wstrb_mask` (`wstrb_mask[31:32]`), while the VHDL translation (`ips/axilgpio/vhdl/axilgpio.vhd`) synthesizes cleanly (`LUT4=385, DFF=272, ARI1=42, errors=0`). No HDL was modified.

```bash
python scripts/libero_report.py --block gpio
```

## Reset (roadmap step 2.2)

`vhdl/axilgpio.vhd` is converted by hand, process by process, from `vhdl/ref/axilgpio.vhd` following
`docs/RESET_STANDARD.md` and `docs/VHDL_CODING_RULES.md`. It instantiates the reset-refactored
`hdl/vhdl/common/skidbuffer.vhd` (step 1.2) and drives `rst_n => S_AXI_ARESETN` directly without an
inverted `i_reset` signal (RST-04, RST-21). No signal carries a `:=` initial value (RST-07).

- **Control-path and pin-driving registers (async active-low reset on `S_AXI_ARESETN = '0'`, RST-09, RST-19, RST-21):**
  - `axil_awready` (when `not OPT_SKIDBUFFER`), `axil_bvalid`, `axil_read_valid`: reset to `'0'`.
  - `r_gpio`: drives output pins `o_gpio`; reset to constant `C_DEFAULT_GPIO` (`DEFAULT_OUTPUT(NOUT-1 downto 0)` zero-extended to 32 bits, RST-08), keeping bits `31 downto NOUT` at `'0'` when `NOUT < 32`.
  - `r_int` (when `NIN > 0`): drives interrupt output pin `o_int`; reset to `'0'`.
  - `q_gpio`, `qq_gpio`, `last_gpio` (when `NIN > 0`): 2-FF input CDC synchronizer and edge-detection history feeding `IN_DATA` and `toggled`; reset to `'0'`.
  - `toggled`, `r_mask` (when `NIN > 0`): change-detection W1C flags (W1C clear stays synchronous inside the clocked branch, RST-14) and interrupt mask register; reset to `'0'`.
- **Datapath register (`axil_read_data`):** split into two `OPT_LOWPOWER` generate branches (the reset branch tests only `S_AXI_ARESETN`, RST-13). When `OPT_LOWPOWER` is true, `axil_read_data` resets asynchronously to zero; when `OPT_LOWPOWER` is false, it sits in a clock-only `process (S_AXI_ACLK)` without reset (RST-11, RST-12).

### V3, mutation, and V4 (`vhdl/verif/gpio_reset_v3.py`, `tests/test_gpio_reset.py`, `tests/test_vhdl_rules.py`)

- **V3:** proves `vhdl/axilgpio.vhd` equal to `vhdl/ref/axilgpio.vhd` after a hard reset (>= 2 clocks, RST-03) and around any later reset. Full temporal induction does not converge (`axilwskid.r_data` with `OPT_SKIDBUFFER` and `r_mask` with `NIN > 0` can stay unobserved for arbitrarily many cycles), so bounded proofs from reset are used (roadmap principle 6, decision D6): **6 / 6** sets pass (12 / 8 / 16 / 16 / 10 / 16 clocks, 0 failed). When `not OPT_LOWPOWER`, `S_AXI_RDATA` is compared while `S_AXI_RVALID` is high (`hdlproof` `qualify`).
- **Mutation:** removing the asynchronous reset of `axil_bvalid` (`bvalid_proc`) fails V3 (`test_forgotten_reset_is_caught`).
- **V4 / strict VHDL-93:** `tests/test_vhdl_rules.py` passes all static rules on `vhdl/axilgpio.vhd` (`vhdl/ref/axilgpio.vhd` sits in `PENDING_CONVERSION` and `DEP_OVERRIDE`), and GHDL analyses both `vhdl/axilgpio.vhd` and `vhdl/ref/axilgpio.vhd` with `--std=93 -Wall` (0 warnings) and elaborates across generics including `OPT_LOWPOWER=true`.

**Resources (`vhdl/ref/axilgpio.vhd` -> `vhdl/axilgpio.vhd`, Yosys, V3):** FF counts are equal across all 6 sets (`CARRY = 0`, `RAM = 0` everywhere), and `tests/test_gpio_reset.py` enforces the 1.5x + 4 blow-up guard on both target families.

| Set | V3 | Time | PolarFire LUT | PolarFire FF | Cyclone V LUT | Cyclone V FF |
|---|---|---|---|---|---|---|
| `defaults` (NOUT 30, NIN 5) | BOUNDED(12) | 24.5 s | 222 -> 190 | 131 -> 131 | 141 -> 146 | 131 -> 131 |
| `NOUT=32, NIN=32` | BOUNDED(8) | 59.0 s | 391 -> 379 | 272 -> 272 | 302 -> 299 | 272 -> 272 |
| `NOUT=8, NIN=0` | BOUNDED(16) | 6.3 s | 37 -> 35 | 32 -> 32 | 39 -> 49 | 32 -> 32 |
| `NOUT=1, NIN=1, OPT_SKIDBUFFER=0` | BOUNDED(16) | 4.6 s | 21 -> 22 | 11 -> 11 | 16 -> 16 | 11 -> 11 |
| `NOUT=12, NIN=9, OPT_LOWPOWER=1` | BOUNDED(10) | 12.7 s | 171 -> 171 | 95 -> 95 | 125 -> 112 | 95 -> 95 |
| `NOUT=17, NIN=20, no skid, LP, AW=8` | BOUNDED(16) | 49.2 s | 208 -> 189 | 141 -> 141 | 150 -> 134 | 141 -> 141 |

```bash
python3 vhdl/verif/gpio_reset_v3.py
```

## Generics and packed wrapper (roadmap step 2.3)

`vhdl/axilgpio.vhd` exposes `C_AXI_ADDR_WIDTH` (`positive range 5 to 32 := 5`),
`C_AXI_DATA_WIDTH` (`positive range 32 to 32 := 32`), `OPT_SKIDBUFFER` (`boolean := true`),
`OPT_LOWPOWER` (`boolean := false`), `NOUT` (`positive range 1 to 32 := 30`), `NIN`
(`natural range 0 to 32 := 5`), and `DEFAULT_OUTPUT` (`std_logic_vector(31 downto 0) := (others => '0')`).
`vhdl/axilgpio_pk.vhd` is a pure-wiring VHDL-93 wrapper with the same packed `SLAVE_AXI_REQ`
(111-bit) and `SLAVE_AXI_RSP` (41-bit) layout as `hdl/axilgpio_pk.v`, passing `C_AXI_ADDR_WIDTH`,
`OPT_SKIDBUFFER`, `OPT_LOWPOWER`, `NOUT`, `NIN`, and `DEFAULT_OUTPUT` through to `entity work.axilgpio`
with `C_AXI_DATA_WIDTH => 32` fixed by the 32-bit packed bus, and sizing `o_gpio`/`i_gpio` from
`NOUT`/`NIN`.

- **Proof (`vhdl/verif/pk_equiv.py`, `tests/test_gpio_pk_vhdl.py`):** SymbiYosys (`mode prove`, `abc pdr`)
  + GHDL plugin proves a miter between `axilgpio` directly and `axilgpio_pk` (packing/unpacking
  `SLAVE_AXI_REQ`/`RSP` in the miter) across **6 / 6** parameter sets (defaults, `NOUT=32/NIN=32`,
  `NOUT=8/NIN=0`, `NOUT=1/NIN=1/OPT_SKIDBUFFER=0`, `NOUT=12/NIN=9/OPT_LOWPOWER=1`, and
  `NOUT=17/NIN=20/OPT_SKIDBUFFER=0/OPT_LOWPOWER=1/C_AXI_ADDR_WIDTH=8`, with non-zero
  `DEFAULT_OUTPUT`), and catches both response-bit wiring and `DEFAULT_OUTPUT` generic mutations.
- **V4 / elaboration / resources:** `tests/test_vhdl_rules.py` passes all static rules on
  `vhdl/axilgpio_pk.vhd`, GHDL analyses with `--std=93 -Wall` (0 warnings) and elaborates all 6
  generic sets while rejecting out-of-range overrides, and Yosys synthesis for defaults preserves
  the exact FF count of `axilgpio` (`131` FFs on both PolarFire and Cyclone V; LUTs `190 -> 193`
  and `146 -> 149`, `CARRY = 0`, `RAM = 0`).

