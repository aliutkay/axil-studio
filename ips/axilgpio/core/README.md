# GPIO as core + generated bus side (roadmap 3.3b, D9 pilot)

The GPIO IP split the way principle 8 asks: the registers live in an AXI4-Lite wrapper `axilgen`
generates from the register map, and the core keeps only what is not a register.

| File | What it is |
|---|---|
| `gpio_regspec.py` | the register map (`gpio_spec`) and the IP files: generated wrapper `<module>_regs.v`, top `<module>.v` with axilgpio.v's ports, and the core. `python gpio_regspec.py -o out --nout 30 --nin 5 --default-output 0x1234` |
| `axilgpio_core.v` | the core: two-clock input synchronizer, ACTIVE = MASK & CHANGED, the interrupt pin registered one clock after the wrapper's `o_irq` |
| `verif/teq_gpio.py` | transaction-level equivalence with ZipCPU's `../hdl/axilgpio.v` (formal miter, bounded) |
| `verif/v5_gpio.py` | V5 (`scripts/axilgen_v5.py`) on the generated wrappers |

## Register map

Same offsets and behaviour as `axilgpio.v`, written with SystemRDL features of 3.3b:

| Offset | Register | Fields |
|---|---|---|
| 0x00 | LOAD | GPIO[NOUT-1:0] RW, reset DEFAULT_OUTPUT, drives `o_gpio` |
| 0x04 | SET | alias of LOAD, GPIO `woset` (W1S) |
| 0x08 | CLEAR | alias of LOAD, GPIO `woclr` (W1C) |
| 0x0C | TOGGLE | alias of LOAD, GPIO `wot` (W1T) |
| 0x10 | INDATA | PINS[NIN-1:0] RO, from the core's synchronizer |
| 0x14 | CHANGED | TGL[NIN-1:0] W1C, `intr bothedge` on the synchronized inputs, `hw = rw`, `enable = MASK.EN` |
| 0x18 | MASK | EN[NIN-1:0] RW, reset 0 |
| 0x1C | ACTIVE | ACT[NIN-1:0] RO, from the core |

With NIN = 0, 0x10-0x1C are four more aliases of LOAD (RW, W1S, W1C, W1T), as `axilgpio.v` repeats
its first four registers.

## Equivalence check (`verif/teq_gpio.py`)

One sequencer gives the same AXI4-Lite transactions (read or write, any address, data and byte
strobes) to `axilgpio.v` and to the new IP. Each IP has its own master with free valid / ready
timing, so the two see the same transactions with different handshakes, and each may have its own
OPT_SKIDBUFFER / OPT_LOWPOWER. The input pins change only while both IPs are idle, and the next
transaction waits 4 clocks after a change (the synchronizer and the edge flags have settled: an input
edge in the same clock as a clearing write is timing-dependent in any design).

Asserted: every read gives the same data and response from both; while both are idle the output
pins and the interrupt pin are equal. A cover checks that a non-zero CHANGED read is reached, and
mutation tests (`tests/test_gpio_d9.py`) check that faults in the core, the wrapper's reset value and
the top's wiring are found.

Bounded (depth 24: about 5 minutes a set; depth 28 takes about an hour, deeper runs are deferred) for five parameter sets: NOUT / NIN / DEFAULT_OUTPUT = 30 / 5 / 0x1234,
30 / 5 / 0, 32 / 0 / 0xA5A5A5A5, 8 / 32 / 0xA5, 1 / 1 / 1, with the skid / low-power options of the
two sides crossed.

The core is Verilog with the wrapper's synchronous reset for now; it moves to VHDL in the new reset
style with axilgen's VHDL output (step 3.3).
