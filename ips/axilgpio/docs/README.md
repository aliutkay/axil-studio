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
