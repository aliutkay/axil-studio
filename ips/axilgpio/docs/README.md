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
| `vhdl/axilgpio.vhd` | The same core in VHDL-93 (see *VHDL-93*); needs `ips/uart/vhdl/skidbuffer.vhd` |
| `vhdl/equiv.py` | Its equivalence proof against `hdl/axilgpio.v` (V1 sets and V2 sweep) |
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
`vhdl/axilgpio.vhd` is a hand translation of `hdl/axilgpio.v` (roadmap step 2.1): same entity, generic
and port names, the same synchronous reset and initial values (the reset refactor is step 2.2). It
uses the skid buffer already translated for the uart IP: compile `ips/uart/vhdl/skidbuffer.vhd`, then
`vhdl/axilgpio.vhd`. `DEFAULT_OUTPUT` is a 32-bit generic (VHDL-93 generics cannot depend on `NOUT`);
only its low `NOUT` bits are used. Not translated: the ZipCPU `FORMAL` section. The wrappers
(`_pk`, `_a32`, `_axi4`) are still Verilog (step 2.3).

How the translation is checked (`tests/test_gpio_vhdl.py`; needs Yosys with the GHDL plugin):
- V1: `vhdl/equiv.py` proves the VHDL equal to the Verilog, cycle by cycle (Yosys `equiv_make` /
  `equiv_simple` / `equiv_induct`, initial values included), for 6 parameter sets, and compares the
  resources for the target families (PolarFire with Yosys `synth_microchip`, Cyclone V with
  `synth_intel_alm`). With `OPT_LOWPOWER` and the write skid buffer, Yosys simplifies the upper bits
  of the skid buffer output that the GPIO never reads differently on the two sides; that one
  internal net is left unpaired (`hdlproof` `no_match`). Every output is still compared, and a
  deliberately wrong VHDL (SET of byte 3 as XOR) still fails with it.
- V2: `vhdl/sweep.log`, 88 sets: `NOUT` 1, 2, 7, 8, 9, 15, 16, 17, 24, 31, 32 times `NIN` 0, 1, 5, 8, 9,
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
python3 vhdl/equiv.py                                   # the 6 V1 sets
python3 vhdl/equiv.py --sweep vhdl/sweep.log --jobs 3   # V2 sweep, add --resume to continue
```

### Libero (V8)

Microchip Libero SoC 2026.1 / Synplify Pro `Y-2026.03M` (`PolarFire MPF100T FCG484 STD`, `VHDL_93`), from `ips/axilgpio/vhdl/libero.log` (0 errors on all runs):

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
