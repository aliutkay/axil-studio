# uart (axiluart_phy) — AXI4-Lite UART with a configurable line interface

In AXIL Studio the IP is called `uart` (package `ips/uart`); its Verilog top module stays
`axiluart_phy`.

ZipCPU `axiluart` (patched as `axiluart_v2`) behind a line interface adapter: DE / /RE sequencing
for RS-422 / RS-485 transceivers, half duplex, echo, polarity and TX / RX enable.

This folder is an AXIL Studio **IP package** (`ips/uart`, see `ips/README.md`): the library
`uart.axlib.json`, the RTL in `hdl/`, the HDL generator in `generator/`, the interface in
`interface/`, testbenches in `tests/tb`, example project and line presets in `examples/`. Its register map
names the **UART interface** (`"panel": "uart"`, the application in `interface/`):
select the IP in the UART-to-AXI Debug Bridge and open it for line settings, a terminal and hardware
validation.

## Files
Paths are relative to the package folder. The RTL is Verilog-2005, without `localparam`.

| Path | Content |
|---|---|
| `hdl/axiluart_phy.v` | Top level: AXI4-Lite split (UART 0x00–0x0C, PHY 0x10–0x18) |
| `hdl/uart_phy_adapter.v` | DE / RE sequencing, duplex, echo, polarity, TX/RX enable |
| `hdl/axiluart_v2.v` | Module `axiluart_v2`: ZipCPU axiluart with `hdl/patches/axiluart_v2.patch` applied |
| `hdl/txuart_v2.v` | Module `txuart_v2`: ZipCPU txuart with corrected parity polarity (`hdl/patches/txuart_v2.patch`) |
| `hdl/axiluart_phy_pk.v` | HDL Designer wrapper with packed `SLAVE_AXI_REQ/RSP` ports |
| `vhdl/*.vhd` | The same RTL in VHDL-93 (see *VHDL-93*), `vhdl/equiv.py` its equivalence proof |
| `sim/cocotb/cocotb_formats_loopback.py` | cocotb on GHDL testbench (6-format loopback, reuses `interface/uart_phy.py`) |
| `sim/vhdl/tb_formats_loopback.vhd` | Plain VHDL-93 self-checking testbench for the same 6-format loopback scenario |
| `tests/tb/tb_axiluart_phy.v` | Self-checking testbench (Icarus Verilog) |
| `tests/tb/tb_formats_loopback.v` | Gapless 100-byte TX→RX bursts in 5E1, 6O2, 7N1, 8N2, 8E1, 7O1 |
| `tests/tb/tb_tx_parity.v` | Decodes the TX waveform and checks the parity bit against the standard |
| `tests/tb/tb_adapter_defaults.v` | PHY_CTRL after reset follows the HAS_* generics and can be written back (adapter only) |
| `examples/*.axcfg.json` | Line presets (RS-232, RS-422, RS-485 2/4-wire) for the Debug Bridge config list |

Also required, from ZipCPU/wbuart32 (shipped with AXIL Studio, no `localparam`, shared with the hexbus
Debug Bridge): `@studio/hdl/v2005/wbuart32/rxuart.v`, `ufifo.v`, `rxuartlite.v`, `txuartlite.v` and
`@studio/hdl/v2005/common/skidbuffer.v` (`txuart.v` is replaced by `txuart_v2.v`).
The patches give the `hdl/v2005` files from wbuart32 commit `f43a6b8` (`patch -p1`-style `a/` `b/` names).

## 4-wire link from two IPs
Two axiluart_phy instances, each with its own 2-wire RS-485 transceiver, make one 4-wire link: one
IP sends (PHY_CTRL: DE high or DE while transmitting, TX on, RX off) and the other receives (DE low,
TX off, RX on). The directions are swapped by writing PHY_CTRL (the receiver first). The UART
interface pairs two instances, swaps the directions and validates both directions.

## axiluart_v2 changes
- Module and file renamed to `axiluart_v2` so it cannot clash with the original
- Instantiates `txuart_v2`: the original txuart sends odd parity when even is selected and vice
  versa (SETUP bit 24 used as the parity seed), while rxuart and the spec use 1 = even. Mark/space
  parity was not affected.
- `i_tx_go` input gates the start of each byte (DE lead time without a delay line)
- `o_tx_active` output = TX FIFO not empty or transmitter busy
- RX FIFO is 10 bits wide: each byte carries its own parity / frame error bits (RXREG bits 13 and 14)
- RXREG bit 9 (parity), bit 10 (frame) and bit 12 (FIFO overflow) are sticky and captured whenever
  rxuart reports them (the original misses parity and frame errors with one stop bit)
- SETUP is reset to INITIAL_SETUP on S_AXI_ARESETN (original relies on `initial` only)

## uart_phy_adapter reset value
`DEF_CTRL` is limited to the hardware before it is used as the reset value of PHY_CTRL: DE_MODE low
without `HAS_DE` (and DE_MODE 3 never), no TX_EN without `HAS_TX`, no RX_EN without `HAS_RX`, ECHO
only with HALF. The value read after reset can therefore always be written back without CFG_ERR.

## Register map
| Offset | Name | Notes |
|---|---|---|
| 0x00 | SETUP | `[23:0]` ACLK/baud, `[26:24]` parity, `[27]` 2 stop, `[29:28]` data bits, `[30]` no flow |
| 0x04 | FIFO | RX status `[15:0]`, TX status `[31:16]` |
| 0x08 | RXREG | `[7:0]` data, `[8]` empty, `[9]` PERR (sticky), `[10]` FERR (sticky), `[11]` break, `[12]` OVFL (sticky), `[13]` parity error of this byte, `[14]` frame error of this byte; write 1 to bit 9/10 clears, bit 12 resets RX |
| 0x0C | TXREG | `[7:0]` data, `[9]` break, `[12]` TX reset |
| 0x10 | PHY_CTRL | `[1:0]` DE mode, `[2]` half, `[3]` echo, `[4]` TX inv, `[5]` RX inv, `[6]` TX en, `[7]` RX en, `[31]` apply now |
| 0x14 | PHY_TIMING | `[15:0]` lead, `[31:16]` tail (ACLK cycles) |
| 0x18 | PHY_STATUS | `[4:0]` capabilities, `[8]` driving, `[9]` DE, `[10]` /RE, `[11]` pending, `[12]` CFG_ERR (W1C) |

## Line presets (PHY_CTRL)
| Line | PHY_CTRL | PHY_TIMING |
|---|---|---|
| TTL / RS-232 | `0xC0` | `0` |
| RS-422 point-to-point | `0xC1` | `0` |
| RS-422 multidrop / RS-485 4-wire slave | `0xC2` | lead/tail |
| RS-485 2-wire | `0xC6` | lead/tail |
| RS-485 2-wire with echo | `0xCE` | lead/tail |
| LIN / tri-state buffer single-wire | `0xCE` (DE_MODE 0 if no enable pin) | tail ≥ 1 bit |

## Simulation
Verilog (Icarus Verilog):
```
# in ips/uart; V = <AXIL Studio>/hdl/v2005
iverilog -g2012 -o sim tests/tb/tb_axiluart_phy.v hdl/{axiluart_phy,axiluart_v2,txuart_v2,uart_phy_adapter}.v \
    $V/wbuart32/{rxuart,ufifo}.v $V/common/skidbuffer.v
vvp sim
```

VHDL-93 dual verification (GHDL + cocotb): `tests/test_uart_sim.py` runs both
`sim/vhdl/tb_formats_loopback.vhd` (strict `--std=93` self-checking testbench) and
`sim/cocotb/cocotb_formats_loopback.py` (cocotb on GHDL reusing `interface/uart_phy.py`)
against `vhdl/*.vhd`. Both check the same gapless 100-byte loopback scenario across
`5E1`, `6O2`, `7N1`, `8N2`, `8E1`, and `7O1`.

## VHDL-93
`vhdl/` holds the same hardware in VHDL-93, translated by hand from the Verilog above (same entity,
generic and signal names; comments and license headers kept): `skidbuffer.vhd`, `ufifo.vhd`,
`rxuart.vhd`, `txuart_v2.vhd`, `axiluart_v2.vhd`, `uart_phy_adapter.vhd`, `axiluart_phy.vhd`
(compile in this order). Boolean generics stand for the Verilog `[0:0]` flags, `std_logic_vector`
generics for the vector parameters. Not translated: the ZipCPU `FORMAL` sections and the
`USE_LITE_UART` variant. The `_pk` wrapper is still written in Verilog by AXIL Studio.

How the translation is checked (`tests/test_uart_vhdl.py`; needs Yosys with the GHDL plugin):
- `vhdl/equiv.py` proves every module equal to its Verilog original, cycle by cycle, with several
  parameter sets (Yosys `equiv_make` / `equiv_simple` / `equiv_induct`, initial values included)
  and prints the resources of both side by side for the target families (PolarFire with Yosys
  `synth_microchip`, Cyclone V with `synth_intel_alm`). Counts differ by a few cells either way,
  since the mappers do not get the same netlist shape; the test only stops a gross blow-up (1.5x).
  Final numbers come from Libero / Quartus (roadmap V8).
- GHDL analyses the files with `--std=93 -Wall`.
- The netlist GHDL makes from the VHDL passes the Verilog testbenches of `tests/tb`.
```
python3 vhdl/equiv.py                 # all modules
python3 vhdl/equiv.py axiluart_phy    # one module
python3 vhdl/equiv.py --sweep vhdl/sweep.log --resume --jobs 2   # parameter sweep, resumable
```

### Parameter sweep (`axiluart_phy`, roadmap step 1.1)
`vhdl/sweep.log` holds one line per set: every FIFO depth `LGFLEN` 2 .. 10 times every pin set
(`HAS_TX`, `HAS_RX`, `HAS_DE`, `HAS_RE`, `HAS_FLOW`; 32 combinations), with random `INITIAL_SETUP`,
`DEF_CTRL` and `DEF_TIMING` = 288 sets. Yosys 0.72 + GHDL 7.0.

- **272 / 288 proven, 0 failed.** LGFLEN 2 .. 9 complete (256 sets), LGFLEN = 10: 16 of 32.
  The other 16 LGFLEN = 10 sets are deferred: about 17 minutes each, same code as the 16 proven
  ones with other pin sets. Run them later with the command above (`--resume` skips proven sets).
- The resource columns of `sweep.log` were recorded with Yosys `synth_xilinx` (before the switch to
  the Microchip / Intel flows); they are kept as a record of the run, the proofs are what counts.
- LUT difference VHDL vs Verilog: -11.8 % .. +8.3 %, mean -1.3 % (42 sets above +5 %; largest
  +8.3 %, LGFLEN = 8, HAS_TX = 0). This is the LUT mapper (ABC) getting a different netlist shape;
  equal FF and CARRY4 counts show the structure is the same.
- FF difference: 24 sets, all with `HAS_TX = 0` and `LGFLEN` >= 9, have **one more FF in the VHDL**
  (e.g. 480 -> 481). The logic is still proven equivalent, so the extra flip-flop does not change
  behaviour; Yosys keeps one redundant flip-flop on the VHDL side. Not yet traced to a signal (open
  item). Every other set has equal FF counts.

## Hardware validation
Without a PC: `examples/selftest/uart_selftest.s` is a loopback self-test for the command sequencer
(cmd_seq) that tests one UART (TX looped to RX) or two UARTs on its own bus and leaves the result in
its D-mem (see `examples/selftest/README.md`).

The *Validation* tab of the UART interface runs the board tests (register access, data in every
baud × format, bursts, parity / frame / break / overflow injection, DE timing, 2-wire echo, DE
lead / tail sweep) through the Debug Bridge connection, with an optional PC adapter on the UART line.

## Libero
- Create the HDL+ core from `axiluart_phy`; bus interface AXI4 slave, prefix `S_AXI_`.
- Connect interconnect address bits `[4:0]` only.
- Add a pull-up on the transceiver RO pin (RO is tri-stated while /RE is high).

### Libero (V8)

Microchip Libero SoC 2026.1 / Synplify Pro `Y-2026.03M` (`PolarFire MPF100T FCG484 STD`), comparing Verilog original vs the 1:1 VHDL-93 translation on this branch (0 errors on all runs):

**`axiluart_phy`** (`ips/uart/vhdl/libero.log`):

| Set | LUT4 (Verilog -> VHDL) | DFF (Verilog -> VHDL) | ARI1 (V -> H) | RAM (`RAM64x12`) | MACC |
|---|---|---|---|---|---|
| `defaults` (LGFLEN 4, both, RS485) | 626 -> 557 | 472 -> 472 | 175 -> 183 | 2 -> 2 | 0 -> 0 |
| `lgflen5_flow` (HAS_FLOW 1) | 624 -> 586 | 486 -> 486 | 195 -> 196 | 2 -> 2 | 0 -> 0 |
| `rx_only_lgflen2` (HAS_TX 0, no DE/RE) | 588 -> 460 | 454 -> 428 | 218 -> 218 | 1 -> 1 | 0 -> 0 |
| `tx_only_lgflen6_flow` (HAS_RX 0, HAS_FLOW 1) | 622 -> 595 | 490 -> 490 | 211 -> 197 | 2 -> 2 | 0 -> 0 |

**`skidbuffer`** (`ips/uart/vhdl/libero_skidbuffer.log`, `hdl/v2005/common/skidbuffer.v` vs `ips/uart/vhdl/skidbuffer.vhd`):

| Set | LUT4 (Verilog -> VHDL) | DFF (Verilog -> VHDL) | ARI1 | RAM | MACC |
|---|---|---|---|---|---|
| `defaults` (DW 8, OPT_OUTREG 1, OPT_LOWPOWER 0) | 13 -> 13 | 18 -> 18 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `no_outreg` (OPT_OUTREG 0) | 11 -> 11 | 9 -> 9 | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| `lowpower` (OPT_LOWPOWER 1, OPT_OUTREG 1) | 17 -> 17 | 18 -> 18 | 0 -> 0 | 0 -> 0 | 0 -> 0 |

- **VHDL-93 project mode required**: Libero 2026.1 defaults to `VHDL2008`, under which Synplify rejects `ips/uart/vhdl/uart_phy_adapter.vhd:93` (`@E: CD371 | No matching overload for "and"` on `not x"000000CB"`). Configuring `project_settings -vhdl_mode {VHDL_93}` compiles all VHDL cleanly with zero HDL edits.
- Both FIFOs (`ufifo`) infer `RAM64x12` in both languages (`2 -> 2` with both TX and RX, `1 -> 1` when `HAS_TX=false`). VHDL stays at or below Verilog `LUT4` and `DFF` counts on every tested set.

```bash
python scripts/libero_report.py --block uart
python scripts/libero_report.py --block skidbuffer
```

## License
`axiluart_v2.v`, `txuart_v2.v`, the patches and the wbuart32 files are GPLv3
(Gisselquist Technology, ZipCPU). A design that includes them is subject to the GPLv3.
