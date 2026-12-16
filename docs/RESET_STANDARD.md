# FPGA / CPLD Reset Standard

| | |
|---|---|
| Scope | Synthesisable RTL (Verilog, SystemVerilog, VHDL) and tools that generate RTL. Independent of any project. |
| Primary targets | **Every** FPGA, CPLD and SPLD family from Altera (Intel) and Microchip, including product lines Microchip took over from Microsemi, Actel and Atmel: current, mature and discontinued. Section 5 lists the families and their extra rules. The rules follow what these two vendors publish. |
| Secondary targets | AMD / Xilinx, Lattice. Differences are in Section 5.3. |
| Audience | Mainly AI agents that write, modify or review RTL; also designers. |
| Keywords | **MUST**, **MUST NOT** and **SHOULD** carry their usual normative meaning. |
| Code templates | [`RESET_TEMPLATES.md`](RESET_TEMPLATES.md) and `reset_templates/`: vendor code, and a bridge derived from it whose equivalence is proven. This document contains no code. |

## Purpose and key decisions

**Why this document exists.** Reset faults (recovery / removal violations, partial reset, an undefined
state at power-up, glitches on the reset net) rarely show up in simulation. They appear on the board
as rare failures that cannot be reproduced [C1][N1]. An AI agent writing RTL builds the reset after
whatever example it last saw, and when examples disagree a single project ends up with several reset
styles. This document gives one rule set that is sourced and can be checked.

**Goal.** The same RTL must work on every Altera and Microchip family with as few changes and as
little extra logic as possible. That goal drives the following decisions:

1. **One structure: asynchronous assert, synchronous deassert (RST-01).** This is the structure both
   primary vendors publish [I1][M1][M2]. The alternatives were rejected for these reasons:
   - *Synchronous reset only:* it resets nothing while there is no clock (before the PLL locks) [M2].
     On Microchip flash families the flip-flops power up in an undefined state [M1][M5], so the pins
     stay undefined for that whole time.
   - *Unsynchronised asynchronous reset:* release lands at a random point relative to the clock. The
     result is a recovery / removal violation, which means metastability, and flip-flops leaving reset
     on different clock edges [I7][A1].
   - *Relying on initial values:* power-up values are undefined on Microchip flash families
     [M1][M5][M9], and Intel advises against relying on them [I3]. Not portable.

   On Intel the asynchronous clear is the highest-priority hardware input and costs no extra logic
   [I2]; on Microchip `ALn` holds the same place [M5]. The chosen structure is therefore free on both
   vendors.
2. **Family differences live at the edges, not in module RTL.** What changes between families is the
   input of the bridge: the vendor reset IP (Reset Release IP, `CORERESET_PF`, `CoreResetP`; RST-04,
   RST-06). Module RTL stays the same. Only two narrow groups have family rules that change the RTL:
   high-speed blocks on Hyperflex (RST-22) and product-term CPLDs / SPLDs (RST-23).
3. **Reset as little as possible (RST-10, RST-11, RST-12).** Cost grows with the size of the reset net.
   Only the control path is reset; the datapath and memories are not. This keeps memory-block
   inference [I4][I5], leaves Hyperflex retiming open [I13], keeps AMD RAM / DSP register inference
   intact [A1][A2], and makes moving to the secondary targets cheaper.
4. **Active-low polarity (RST-21).** The AMBA AXI reset `ARESETn` is active-low [R1]. Microchip
   flip-flop reset inputs (`ALn`, `SLn`) and the `CORERESET_PF` output (`FABRIC_RESET_N`) are active-low
   as well [M2][M5]. A single polarity avoids inverters and naming mistakes between blocks.
5. **Why AMD's preference for synchronous reset is not the base.** AMD brings every register to a known
   value at the end of configuration and recommends synchronous reset [A1][A4]. That assumption does
   not hold on Microchip flash families, which power up undefined. The primary targets are Altera and
   Microchip, so their structure is the base; portability to AMD is kept by decision 3.
6. **No rule without a source.** Every rule rests on a vendor document or on a widely accepted
   independent source (Section 8). Family details that could not be verified are marked "not verified"
   in Section 5, and an agent does not fill them in by guessing.

## 0. Procedure for agents

1. When writing or changing an RTL file, apply every rule in Section 2. Name the rule ID (`RST-xx`) in
   the change description, and in a code comment where it helps.
2. Find the target family in the tables of Section 5 and apply the extra rules in its row. If the
   family is unknown, write to the general rules of Section 2; they work on every FPGA family.
   Hyperflex families (RST-22) and product-term CPLDs / SPLDs (RST-23) have extra rules: do not skip
   them when the family is in one of those groups. If the family is in no table, apply the general
   rules and tell the user that the family is not listed.
3. If a rule cannot be met (third-party code, a family limit, timing), do not break it silently: write
   an exception as described in Section 6 and tell the user.
4. Moving an existing design to this standard changes behaviour (reset no longer waits for a clock).
   That is a design change, not a refactor: do not convert a design wholesale without the user's
   approval.
5. Run the checks in Section 7. The work is not done until tool warnings are cleared (Quartus Design
   Assistant `RES-*`, `RDC-*`; Libero / Synplify reset warnings).
6. Do not apply a hardware claim as a rule when this document gives no source for it; if in doubt, ask
   the user.

## 1. Terms

- **Reset bridge (reset synchronizer):** the chain that brings a reset from outside, or from another
  domain, into a clock domain. Its asynchronous input drives the asynchronous reset pin of every
  flip-flop in the chain; the head of the chain takes a constant; the output is the last flip-flop.
- **Asynchronous assert, synchronous deassert:** reset takes effect without waiting for a clock and is
  released in step with the clock. Intel calls this a "synchronized asynchronous reset" and names it
  the preferred reset type for FPGAs [I1].
- **Hard reset:** device or system reset (power, external pin, PLL lock, device ready).
- **Soft reset:** a reset the design produces itself (software bit, protocol command, FIFO flush).
- **Control path:** state machines, valid / ready, counters, pointers, flags, configuration registers,
  registers that drive pins.
- **Datapath:** pipeline registers that only carry data; RAM / FIFO arrays and RAM output registers.

## 2. Rules

Rule IDs are stable identifiers. The rules are grouped by topic, so the IDs are not in numerical order
(RST-24 sits with the synthesis rules, before RST-22 and RST-23).

### Reset structure

**RST-01 — Asynchronous assert, synchronous deassert. MUST.**
Every clock domain takes its reset from a reset bridge or from the vendor reset IP. Reset release is
synchronous to that domain's clock.
*Rationale:* Intel names this structure the preferred reset type for FPGAs [I1]. Microchip's
`CORERESET_PF` produces the same structure: assertion is asynchronous and release is synchronous to
the clock, which meets recovery time and takes every flip-flop out of reset on the same clock edge
[M1][M2]. An unsynchronised release causes recovery / removal violations, that is, metastability (AMD
[A1], Intel [I7]). The reset circuits in NASA's space-flight design guidelines follow the same
"assert asynchronously, remove synchronously" pattern [N1].

**RST-02 — Every clock domain has its own bridge. MUST.**
A reset synchronised in one domain is not carried straight into another; it is synchronised again in
the receiving domain.
*Rationale:* Intel recommends a separate reset synchronizer for each clock domain [I1]; Quartus Design
Assistant flags an unsynchronised cross-domain reset as `RES-30010` [I8]. Cummings et al. also
recommend one bridge and one distribution net per domain [C1].

**RST-03 — A bridge has at least two flip-flops and no fan-out inside the chain. MUST.**
The bridge's asynchronous input connects to the asynchronous reset pin of every flip-flop in the chain;
the head of the chain takes a constant; nothing is tapped from the intermediate nodes. If the reset
pulse must last at least `n` clocks, the chain has `n + 1` flip-flops.
*Rationale:* Intel Design Assistant rule `RES-50001` [I9] and Intel's synchronized asynchronous reset
section [I1].

**RST-04 — Reset sources meet at the bridge's asynchronous input; no logic after the bridge output.
MUST.**
- There is no combinational logic between the bridge output and the asynchronous reset pins of the
  flip-flops.
- Several hard-reset sources (external reset, PLL lock, device ready) are combined at the bridge
  **input**. Only static sources, which change rarely and in one direction, enter this gate. Dynamic
  signals the design produces (soft reset, state machine outputs) must not enter it (RST-14).
- If a vendor reset IP is used, the combining happens inside it (RST-06); the IP's inputs follow the
  same condition.
*Rationale:* Intel requires an asynchronous reset to be driven from a single flip-flop with no
combinational logic in between [I7], because a combinational output can glitch on an asynchronous input
[I10]. A glitch at the bridge output leaves flip-flops out of step, and the bridge cannot prevent that;
only this rule does. The gate at the bridge input also drives asynchronous pins, so a glitch there can
start an unwanted reset. Release is still synchronous, so the outcome is on the safe side, but this is
why the input is limited to static sources. Microchip `CORERESET_PF` combines the same sources (GPIO
reset, PLL lock, `PF_INIT_MONITOR`) at its own input [M1][M2]. On waiting for PLL lock: domains clocked
from a PLL are held in reset until the PLL locks and the clock is stable [I1].

**RST-05 — The external reset pin is filtered. SHOULD.**
A reset coming from a push button or a long cable is debounced or filtered before it enters the device.
*Rationale:* asynchronous assertion is immediate, which makes it sensitive to noise and short pulses
[I1].

**RST-06 — Use the vendor reset IP where one exists. SHOULD (MUST on Microchip and Hyperflex).**
- PolarFire / PolarFire SoC: `CORERESET_PF`. It combines the external GPIO reset, PLL lock and the
  `PF_INIT_MONITOR` signals and produces `FABRIC_RESET_N` [M1][M2]. No separate bridge is needed for the
  same domain.
- SmartFusion2 / IGLOO2: Microchip recommends `CoreResetP` for initialising the user design.
  `CoreResetP` sequences reset together with the MSS, MDDR / FDDR and SERDES blocks [M3]. If any of
  these blocks is used, `CoreResetP` is MUST. In a fabric-only design, the `POWER_ON_RESET_N` output of
  the `SYSRESET` macro and the PLL lock go to a bridge as in RST-04 [M8]; Microchip's documents do not
  spell out this split, so it is a choice of this standard. The `DEVRST_N` pin is not used to reset user
  logic [M4].
- Intel families with an SDM (Stratix 10, Agilex 3 / 5 / 7 / 9): user logic is held in reset while the
  `nINIT_DONE` output of the Reset Release IP is high; `nINIT_DONE` goes to the bridge's asynchronous
  input as in RST-04. This is MUST on these families, because parts of the fabric can start running
  before configuration has finished [I11][I21].
- In Intel Platform Designer systems, reset synchronisation can be left to Platform Designer; inside
  IPs, reset assertion may be asynchronous but release must be synchronous [I12].

### Reset value and initial value

**RST-07 — Synthesisable RTL does not rely on initial values. MUST.**
Every control-path register gets its value from reset. Verilog `initial` assignments and VHDL signal
initial values (`:=`) are not written on control registers (they may appear only under a simulation /
formal guard).
*Rationale:* PolarFire fabric flip-flops power up in an undefined state, and a reset pulse is needed for
a known value [M1]. Intel also recommends not using initial values in RTL and always bringing the design
to a known state with reset [I3]. Without initial values, a missing reset shows up in simulation as
`X` / `U`.

**RST-08 — The reset value is a compile-time constant. MUST.**
The value assigned in the reset branch is a constant, parameter or generic; a signal value cannot be an
asynchronous reset value.
*Rationale:* flip-flops take their asynchronous load value statically (Microchip SLE: while `ALn` is
active the output goes to the inverse of the static `ADn` input, `Q = !ADn` [M5]). On Intel a dynamic
asynchronous load is built either with dedicated hardware or with combinational logic that can glitch,
and Intel recommends avoiding it [I10]. A constant `1` reset value costs nothing extra on Intel thanks
to "NOT gate push-back" [I3].

### What is reset and what is not

**RST-09 — The control path is reset. MUST.**
State machines, valid / ready, counters, FIFO pointers and fill counters, interrupt / status flags,
configuration registers and registers that drive device pins are reset asynchronously.

**RST-10 — Memory contents are not reset. MUST.**
No reset is written to RAM / FIFO arrays.
*Rationale:* Intel lists a reset that clears RAM contents as a structure the architecture does not
support; such a RAM falls out of the memory block into logic cells [I4]. The clear inputs of Intel
memory blocks do not clear the contents, they act only on the block output; on Stratix 10 and Agilex
M20K / MLAB blocks, asynchronous and synchronous clear exist only on the output latch and the output
register [I5][I35][I36].

**RST-11 — Pure datapath registers and RAM output registers are not reset. SHOULD.**
Data registers whose reset value is never used (data next to a valid that is reset) are left without
reset.
*Rationale:* on AMD, a RAM output register can only be absorbed into the RAM primitive if its reset is
synchronous; an asynchronous reset prevents this inference, and DSP and block RAM registers only have a
synchronous reset [A1][A2]. On Hyperflex, reset blocks register retiming, and Intel recommends not
using reset unless needed [I13]. The fan-out of the reset net also shrinks.

**RST-12 — In one always / process block, either every register is reset or none is. MUST.**
Registers without reset are not written inside an asynchronously reset block; they go into a separate
block with only a clock.
*Rationale:* to hold an unreset register steady during reset inside a reset block, synthesis adds the
reset condition to its clock enable: extra logic and more control sets. This also defeats the purpose of
RST-11.

**RST-13 — The asynchronous reset branch tests only the reset. MUST.**
The asynchronous reset branch tests a single reset signal; no condition combined with another signal or
parameter is written. Parameter-dependent behaviour belongs in the clocked branch.
*Rationale:* a combined condition becomes the combinational reset path that RST-04 forbids.

### Soft reset and priority

**RST-14 — Soft reset is synchronous. MUST.**
Resets the design produces itself are not gated with the hard reset and driven onto the asynchronous
reset pin; they are handled as a synchronous condition in the clocked branch.
*Rationale:* RST-04 [I7]. A reset produced in one domain and used in another must also be synchronised
[I8].

**RST-15 — Write reset and clock-enable priority to match the hardware. SHOULD.**
The priority order of an Intel flip-flop is fixed: asynchronous clear (`clrn`) > clock enable (`ena`) >
synchronous clear (`sclr`), and the order is the same on every Intel FPGA family [I2]. An asynchronous
reset comes before the enable, so no extra logic is needed. A synchronous (soft) reset that stays
**inside** the enable maps straight onto `sclr`; if it has to override the enable, Intel builds extra
logic (area and delay) [I2]. On a Microchip SLE, the asynchronous load (`ALn`) comes before every other
input [M5].

**RST-16 — Outputs of different bridges do not meet in one logic cone. SHOULD.**
Every register in a fan-out cone is reset from the same bridge output.
*Rationale:* Intel `RDC-50001` flags reconvergence of bridges from different reset domains [I14].

### Timing and distribution

**RST-17 — Only the bridge's asynchronous input is excluded from timing. MUST.**
The paths into the asynchronous clear inputs of the bridge flip-flops are false paths (their relation to
the clock is unknown). This covers every static source combined at the bridge input (RST-04), not only
the external reset pin. The data path inside the chain and the net from the bridge output to the
flip-flops of the domain are analysed: recovery / removal is checked on that net.
*Rationale:* Intel recommends excluding the external reset input with `set_false_path` [I6]; recovery /
removal analysis in [I15]. Intel's published constraint for a reset synchronizer cuts the paths through
the `clrn` pins of the chain registers (`RESET_TEMPLATES.md`, T3) [I37]. Intel `RES-50101` separately
flags a false path inside a bridge [I16].

**RST-18 — The reset net uses global routing; duplicate the bridge if needed. SHOULD.**
A high-fan-out reset net goes on global routing (Quartus and Libero do this by themselves). If a single
global reset causes recovery / removal problems, an extra bridge is placed per partition or large block;
this adds reset latency [I17][I18].

### System and board level

**RST-19 — Registers that drive pins are reset asynchronously. MUST.**
Before there is a clock (before the PLL locks), a synchronous reset resets nothing [M2]; asynchronous
reset is what keeps pin-driving registers at a safe value during reset.

**RST-20 — Pin state during configuration is set on the board. MUST.**
Before configuration completes and reset is applied, the FPGA pins are not under RTL control. Outputs
that could hold a line busy or have a safety effect (for example RS-485 driver enable, motor or power
driver enables) are pulled to a safe level by resistors on the board. RTL does not replace this rule.

**RST-21 — Apply the bus protocol's reset rule. MUST.**
On AMBA AXI / AXI4-Lite interfaces the reset is the active-low `ARESETn`; during reset a manager drives
its `*VALID` outputs low and a subordinate drives `BVALID` / `RVALID` low [R1]. Active-low is therefore
the standard polarity, and internal blocks use the same polarity (`*_n` names).

### Synthesis and tool settings

**RST-24 — Bridge flip-flops are preserved and identified as a synchronizer. MUST.**
- Synthesis must not merge the bridge chain, turn it into a shift register (SRL / MLAB) or retime it.
  Use the tool's preservation attribute: `preserve` in Quartus (Quartus also accepts `syn_preserve`),
  `syn_preserve` in Synplify Pro (Libero), `ASYNC_REG` on AMD [I34][M15][M17][A1]. Synplify Pro does not
  retime flip-flops that carry `syn_preserve` [M17].
- Vendor-independent RTL carries the attribute of every target tool side by side on the same registers;
  each tool reads its own (`RESET_TEMPLATES.md`, T1 and T2).
- In Quartus the chain is identified to timing analysis as a synchronizer: the
  `SYNCHRONIZER_IDENTIFICATION` assignment is given either to the chain's flip-flops with the value
  `FORCED IF ASYNCHRONOUS`, or only to the first flip-flop of the chain with the value `FORCED`. Intel's
  published reset synchronizer does the second (see `RESET_TEMPLATES.md`, T1). `FORCED` is never applied
  to the whole design [I33].
- The preservation attribute goes only on the bridge and on real synchronizers; applying it design-wide
  breaks memory and DSP inference. Synplify Pro can add preservation to clock domain crossings by
  itself; `syn_safe_cdc` turns that behaviour off [M15].
- The false-path rule for the asynchronous inputs of the bridge is RST-17.
*Rationale:* without preservation, synthesis can merge chain flip-flops that share an input or turn them
into a shift register, and the chain length and its MTBF are lost. Synchronizer identification lets the
Quartus metastability analysis measure the chain correctly [I33][I34].

### Rules for specific family groups

**RST-22 — On Hyperflex families, high-speed blocks use synchronous reset. SHOULD (only Stratix 10,
Agilex 3 / 5 / 7 / 9).**
On these families reset is still produced as in RST-01 (Reset Release IP + bridge). The bridge output:
- drives the asynchronous reset pin of the flip-flops in slow blocks with relaxed timing (RST-01
  unchanged);
- is used as a **synchronous** reset condition in the clocked branch of blocks with a high fmax target.
  Where needed, an unreset pipeline is added after the bridge output (reset tree pipelining) so the
  reset net can be retimed as well.
The asynchronous reset branch still tests only this bridge output (RST-13); the synchronous use can be
written in the same branch as the soft reset of RST-14. On these families RST-11 counts as MUST (no
reset on the datapath). Pin-driving registers stay asynchronous under RST-19.
*Rationale:* Hyper-Registers have no asynchronous reset, and a register with an asynchronous reset
cannot be retimed. For Hyperflex families Intel recommends minimising resets and using synchronous reset
and reset pipelining on high-speed clocks; slow blocks may keep an asynchronous reset [I13][I20]. On
these families and within this rule, deviating from RST-01 is not an exception and needs no Section 6
entry.

**RST-23 — On product-term CPLDs and SPLDs, the reset source is chosen explicitly. MUST (only the MAX
7000 / MAX 3000A / MAX 9000 class, Microchip ATF15xx, and the ATF16V8 / ATF22V10 / ATF750 class).**
- On these devices a register reset comes from one of three paths: the dedicated global clear pin
  (active-low), the macrocell's product term (active-high, uses one product term), or (on ATF15xx) the
  OR of the two [X1][M12]. The chosen path is written in the design description.
- Wherever synchronous release is needed (RST-01), the bridge output drives the product-term clear. The
  global clear pin cannot be driven from a bridge output (it is an external pin); only the external
  reset can use it.
- Connecting the external reset straight to the global clear pin (unsynchronised release) is done only
  where it can be shown that the clock is stopped while reset is released, or that the moment of release
  does not affect function, and it is recorded as an exception under Section 6.
- These devices clear their registers in hardware at power-up (MAX 7000 / MAX 3000A, ATF22V10)
  [X2][M13]. RST-07 still applies: power-up clearing does not replace the control-path reset, because it
  does not cover a board-level reset pulse or a brown-out.
- The two macrocells and the product term of a bridge count against the resource budget; on small
  devices with several clock domains, the number of bridges (RST-02) can drive the device choice.
*Rationale:* MAX 7000 `GCLRn` and product-term clear / preset [X1]; ATF15xx macrocell asynchronous reset
selection (`GCLEAR`, product term, or their OR) and the VCC power-up reset option [M12]; ATF22V10 common
asynchronous reset product term, synchronous preset, and all registers low at power-up [M13].

## 3. Why asynchronous reset: what the primary targets share

| | Intel / Altera | Microchip |
|---|---|---|
| Structure the vendor publishes | synchronized asynchronous reset [I1] | `CORERESET_PF` / `CoreResetP`: asynchronous assert, synchronous release [M1][M2][M3] |
| Power-up state | core registers power up at 0 (Hyper-Registers: 1 on Agilex, 0 or 1 on Stratix 10) [I3][I23]; Intel still advises against relying on it [I3] | undefined on flash families; a reset pulse is required [M1][M5][M9] |
| Flip-flop reset inputs | `clrn` (asynchronous), `sclr` (synchronous) [I2] | `ALn` (asynchronous), `SLn` (synchronous), both active-low [M5] |
| Priority of asynchronous reset | highest (`clrn` > `ena` > `sclr`) [I2] | highest (`ALn`) [M5] |

On Microchip, power-up is undefined, so reset is mandatory and must work before a clock is present. On
Intel, the asynchronous clear comes before the clock enable and needs no extra logic. Both vendors
publish the same structure: asynchronous assert, synchronous deassert.

## 4. Industry practice

- **Vendor documents:** Intel names the synchronized asynchronous reset as the preferred type [I1];
  Microchip produces reset with `CORERESET_PF` / `CoreResetP` [M1][M3]. AMD takes a different line: no
  reset where possible, and synchronous reset where one is needed ("think local, not global") [A1][A3].
- **Independent sources:** the SNUG 2003 paper by Cummings, Mills and Golson weighs synchronous against
  asynchronous reset and recommends the reset bridge and one bridge per domain [C1]. NASA's space-flight
  digital electronics guidelines cover assert-asynchronously / remove-synchronously circuits and the risk
  of runt pulses [N1].
- **Automatic checks:** vendor tools check reset structure as rules. Quartus Design Assistant flags an
  unsynchronised asynchronous reset (`RES-50001`), an unsynchronised cross-domain reset (`RES-30010`), a
  false path inside a bridge (`RES-50101`), reconvergence of bridges (`RDC-50001`) and RAM control signals
  driven by registers with asynchronous clears (`RES-50005`) [I9][I8][I16][I14][I19].

## 5. Family coverage

Each row gives the family, its architecture class, the hardware facts that matter for reset, and the
rules applied on top of Section 2. Rows that say "general rules" apply Section 2 unchanged. Hardware
details that could not be verified at the source are left out of the table; for those families, consult
the family data sheet (Section 0, item 6). The status in the Class column (current / mature /
discontinued) is the vendor's classification on its product pages; where none is given, the status was
not verified [I31][M14]. Altera has extended support for Agilex, MAX 10 and Cyclone V to 2045, except
Agilex 7 devices with integrated HBM2E [I32].

### 5.1 Altera (Intel)

| Family | Class | Reset-related hardware | Extra rules | Source |
|---|---|---|---|---|
| Agilex 9, Agilex 7 (F / I / M series), Agilex 5 (D / E series), Agilex 3 | FPGA, Hyperflex, SDM; current | Hyper-Registers have no asynchronous reset and power up at 1 after configuration. Agilex 5 has two asynchronous clears and one synchronous clear per LAB; the clock enable has priority over the synchronous clear. A register with an asynchronous clear that drives RAM control can corrupt the RAM (`RES-50005`). | RST-06 (Reset Release IP MUST), RST-22, RST-11 MUST | [I11][I13][I19][I20][I21][I22][I23] |
| Stratix 10 (GX / SX / MX / TX / DX / AX) | FPGA, Hyperflex, SDM; current | Same Hyperflex and SDM rules as Agilex. One difference: Stratix 10 Hyper-Registers can power up at 0 or 1 (1 on Agilex). | RST-06 (Reset Release IP MUST), RST-22, RST-11 MUST | [I11][I13][I19][I20][I23] |
| Arria 10 (GX / GT / SX), Cyclone 10 GX | FPGA, ALM; current | LAB control signals include asynchronous and synchronous clear; Cyclone 10 GX core registers power up at 0. | general rules | [I24][I30] |
| Stratix V, Arria V (GX / GT / GZ / SX / ST), Cyclone V (E / GX / GT / SE / SX / ST) | FPGA, ALM; Stratix V mature, Arria V / Cyclone V current | Stratix V has up to two clears per LAB and a device-wide reset pin; Arria V / Cyclone V LAB control signals include clear inputs. The device-wide reset pin does not release synchronously: even if it is used, the RST-01 bridge is still needed. | general rules | [I25][I26][I27] |
| Cyclone 10 LP, MAX 10, Cyclone IV (E / GX) | FPGA, LE; current | Cyclone 10 LP and MAX 10 have two asynchronous clears and one synchronous clear per LAB. MAX 10 configures instantly from internal flash; fast power-up does not remove the need for reset (RST-07). | general rules | [I28][I29] |
| Stratix IV, Stratix III, Arria II (GX / GZ), Cyclone III / III LS | FPGA; mature | Details not verified in this document; the rule that core registers power up at 0 is published for all Intel FPGAs. | general rules | [I3] |
| Stratix II / II GX, Stratix / Stratix GX, Arria GX, Cyclone II, Cyclone, HardCopy, APEX, FLEX, ACEX, Mercury, Excalibur | FPGA / structured ASIC; discontinued | Details not verified. Older Quartus versions lack some of the Design Assistant `RES-*` / `RDC-*` rules; the static checks of Section 7 are done by hand. | general rules | — |
| MAX V, MAX II / MAX IIZ | LUT-based CPLD, internal flash; current / mature | MAX II registers power up at 0 by default. The LAB structure is FPGA-like, not product-term based, so RST-23 does not apply. | general rules | [X2] |
| MAX 7000 (S / AE / B), MAX 3000A, MAX 9000 | product-term CPLD; discontinued | Active-low global clear pin `GCLRn`; product-term clear / preset is active-high; registers are cleared at power-up. | RST-23 | [X1][X2] |

### 5.2 Microchip (Microsemi, Actel, Atmel)

| Family | Class | Reset-related hardware | Extra rules | Source |
|---|---|---|---|---|
| PolarFire, PolarFire SoC, PolarFire Core, RT PolarFire, RT PolarFire SoC | FPGA, SONOS flash; current | Fabric flip-flops power up undefined; a reset pulse is required. `CORERESET_PF` builds `FABRIC_RESET_N` from the GPIO reset, PLL lock and `PF_INIT_MONITOR` signals. SLE: `ALn` asynchronous (value from static `ADn`), `SLn` synchronous, `EN`. PolarFire Core is the transceiver-less, cost-optimised version of PolarFire; the same fabric rules apply. | RST-06 (`CORERESET_PF` MUST) | [M1][M2][M5][M7] |
| SmartFusion2, IGLOO2 | FPGA / SoC FPGA, flash; current | Flip-flops do not power up in a known state (0, 1 or metastable); setting them with reset is recommended. `CoreResetP` is recommended; the `POWER_ON_RESET_N` output of the `SYSRESET` macro can serve as the fabric reset; `DEVRST_N` is not a user reset. | RST-06 (`CoreResetP` MUST when MSS / MDDR / FDDR / SERDES is used) | [M3][M4][M5][M8] |
| RTG4 | radiation-tolerant FPGA, flash; current | Register reset pins are reached asynchronously only through dedicated reset resources (`RGRESET`); there is no direct path from the fabric. The `RGRESET` input is triplicated: its three inputs are driven from three separate logic cones that replicate the paths from the source registers. Details: AN4829 (formerly AC463). | RST-18 MUST (reset net on the `RGRESET` resource) | [M6][M16] |
| ProASIC3 (ProASIC3, ProASIC3 nano, ProASIC3L, ProASIC3E, RT ProASIC3), IGLOO (IGLOO, IGLOO nano, IGLOO PLUS, IGLOOe), Fusion, SmartFusion | FPGA / mixed-signal, flash, VersaTile | Flip-flops are not designed to power up in a particular state; a reset mechanism is recommended. VersaTile flip-flops have asynchronous clear / preset; on a flip-flop with enable, SET / CLR can come only from the global VersaNet network. | RST-18 MUST (reset net on the global network) | [M9][M10] |
| ProASIC PLUS (APA), ProASIC (A500K) | FPGA, flash; older generation | Details not verified. | general rules | — |
| Axcelerator, RTAX-S / SL / DSP, RTSX-SU, SX-A, eX, MX (40MX / 42MX), ACT 1 / 2 / 3 | antifuse FPGA (RTAX / RTSX-SU space grade) | Register (R-cell) clear / preset is asynchronous and active-low. On RTAX, `GCLR` / `GPSET` clear / set the R-cells at power-up; power-up behaviour depends on the supply ramp and the internal charge pump, so no exact power-up value is assumed. | RST-07 unchanged (power-up value is not relied on) | [M11] |
| ATF1502 / ATF1504 / ATF1508 (AS / ASL / ASV / ASVL / BE versions) | product-term CPLD (Atmel); current | Macrocell asynchronous reset: `GCLEAR`, product term, or their OR; `GCLR` pin is an active-low global reset; a "VCC power-up reset" option. | RST-23 | [M12] |
| ATF16V8, ATF22V10 / ATF22LV10, ATF750 | SPLD (Atmel); current | ATF22V10: a common asynchronous reset product term and a synchronous preset for all registers; all registers low at power-up. ATF16V8 / ATF750 details not verified. | RST-23 | [M13] |
| AT40K, AT6000, FPSLIC (AT94K) | SRAM FPGA (Atmel); discontinued | Details not verified. | general rules | — |

### 5.3 Other vendors (secondary targets)

**AMD / Xilinx.** AMD prefers synchronous reset; DSP and block RAM registers only have a synchronous
reset, and an asynchronous reset prevents their inference [A1][A2]. Every register has a known value at
the end of configuration, so no global reset is needed just for power-up [A4]. Thanks to RST-11 (no reset
on the datapath and RAM output) this standard also works on AMD; the cost is asynchronous reset on the
control path.

**Lattice ECP5 / MachXO2.** The set / reset logic in a slice can be programmed as synchronous or
asynchronous [L1][L2]; this standard applies at no extra cost.

## 6. Exceptions

If a rule cannot be met, the exception is written in the code and in the change description:

- rule ID,
- reason (family limit, third-party code, timing result),
- scope (which modules / registers),
- how the risk is closed.

Typical exceptions: third-party IP used unmodified; primitives that require synchronous reset (DSP, RAM
output register); an external reset connected straight to the global clear pin of a product-term CPLD
(RST-23). Blocks reset synchronously on Hyperflex families under RST-22 are not exceptions.

## 7. Checklist

Static (on RTL or the synthesis netlist):

- [ ] Every asynchronous reset pin comes from a bridge output, a vendor reset IP or the top-level reset
      port, with no combinational logic in between (RST-04, RST-13, RST-14).
- [ ] Every clock domain has its own bridge; resets crossing domains are synchronised again (RST-02).
- [ ] Bridge ≥ 2 flip-flops, no fan-out in the chain, constant head (RST-03).
- [ ] No initial values on control registers; reset values are constants (RST-07, RST-08).
- [ ] No reset on RAM arrays (RST-10); no unreset register inside an asynchronously reset block (RST-12).
- [ ] One bridge output per fan-out cone (RST-16).
- [ ] Bridge flip-flops preserved and identified as a synchronizer in Quartus (RST-24).

Tools:

- [ ] Quartus Design Assistant: `RES-50001`, `RES-30007`, `RES-30010`, `RES-50101`, `RDC-50001` clean or
      covered by a justified exception (on Hyperflex also `RES-50005`).
- [ ] Target family found in Section 5 and the extra rules of its row applied (Reset Release IP on SDM
      families, `CORERESET_PF` / `CoreResetP` on Microchip flash families, global reset net on RTG4 /
      ProASIC3 families, RST-23 choice recorded on CPLDs / SPLDs).
- [ ] Libero / Synplify: initial-value and reset warnings clean.
- [ ] Timing: false path only on the asynchronous clear inputs of the bridge; recovery / removal report clean (RST-17).

Simulation:

- [ ] Reset is active at the start, held for the bridge length plus a few clocks, then released.
- [ ] After reset is released, no control signal is `X` / `U` (evidence for RST-07).

Board:

- [ ] Dangerous outputs have a safe pull resistor on the board for the configuration period (RST-20).

## 8. References

Links point to the vendors' online documentation. Version numbers change; search the same title in the
current version. Section numbers are not given for that reason.

**Intel / Altera**
- [I1] Quartus Prime Pro Edition User Guide: Design Recommendations, *Use Synchronized Asynchronous Reset*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/23-1/use-synchronized-asynchronous-reset.html
  (Standard Edition: https://www.intel.com/content/www/us/en/docs/programmable/683323/18-1/use-synchronized-asynchronous-reset.html)
- [I2] Design Recommendations, *Secondary Register Control Signals Such as Clear and Clock Enable*.
  https://intel.com/content/www/us/en/docs/programmable/683082/21-3/secondary-register-control-signals-such.html
- [I3] Design Recommendations, *Specifying a Power-Up Value* / *Register Power-Up Values*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/specifying-a-power-up-value.html
  https://intel.com/content/www/us/en/docs/programmable/683082/21-3/register-power-up-values.html
- [I4] Design Recommendations, *Avoid Unsupported Reset and Control Conditions*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/avoid-unsupported-reset-and-control.html
- [I5] Embedded Memory User Guide, *Asynchronous Clear*.
  https://www.intel.com/content/www/us/en/docs/programmable/683240/17-0/asynchronous-clear.html
- [I6] Design Recommendations, *Using Asynchronous Resets*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/using-asynchronous-resets.html
- [I7] Quartus Prime Pro Edition User Guide: Timing Analyzer, *RDC Timing Overview*.
  https://www.intel.com/content/www/us/en/docs/programmable/683243/25-3/rdc-timing-overview.html
- [I8] Design Assistant, *RES-30010: Reset Signal That is Generated in One Clock Domain and Used in Another Clock Domain is Not Synchronized*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/19.3/da_rules/res_30010.htm
  (related: *RES-30007: External Reset Signals Not Synchronized Using Two Cascaded Registers*,
  https://www.intel.com/content/www/us/en/programmable/quartushelp/19.3/da_rules/res_30007.htm)
- [I9] Design Assistant, *RES-50001: Asynchronous Reset Is Not Synchronized*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/21.4/da_rules/res_50001.htm
- [I10] Design Recommendations, *Avoid Asynchronous Register Control Signals*; *Register Combinational Logic Outputs*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/25-1/avoid-asynchronous-register-control-signals.html
  https://www.intel.com/content/www/us/en/docs/programmable/683082/25-1/register-combinational-logic-outputs.html
- [I11] Stratix 10 Configuration User Guide, *Understanding the Reset Release IP*; Agilex Configuration User Guide.
  https://www.intel.com/content/www/us/en/docs/programmable/683762/25-1/understanding-the-reset-release-ip-.html
  https://intel.com/content/www/us/en/docs/programmable/683673/21-4/understanding-the-reset-release-ip-.html
- [I12] Quartus Prime Pro Edition User Guide: Platform Designer, *Reset Polarity and Synchronization*.
  https://www.intel.com/content/www/us/en/docs/programmable/683609/22-4/reset-polarity-and-synchronization-in.html
- [I13] Hyperflex Architecture High-Performance Design Handbook, *Reset Strategies*.
  https://www.intel.com/content/www/us/en/docs/programmable/683353/24-3/reset-strategies.html
- [I14] Design Assistant, *RDC-50001: Reconvergence of Multiple Asynchronous Reset Synchronizers in Different Reset Domains*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/24.3/da_rules/rdc_50001.htm
- [I15] Quartus Prime Standard Edition User Guide: Timing Analyzer, *Recovery and Removal Analysis*.
  https://www.intel.com/content/www/us/en/docs/programmable/683068/18-1/recovery-and-removal-analysis.html
- [I16] Design Assistant, *RES-50101: Intra-Clock False Path Reset Synchronizer*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/current/da_rules/res_50101.htm
- [I17] Design Recommendations, *Use Global Reset Resources*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/22-3/use-global-reset-resources.html
- [I18] Quartus Prime Standard Edition User Guide: Design Compilation, *Consider a Cascaded Reset Structure*.
  https://www.intel.com/content/www/us/en/docs/programmable/683283/18-1/consider-a-cascaded-reset-structure.html
- [I19] Design Assistant, *RES-50005: RAM Control Signals Driven by Flip-Flops with Asynchronous Clears*.
  https://www.intel.com/content/www/us/en/programmable/quartushelp/current/da_rules/res_50005.htm
- [I20] AN 917: Reset Design Techniques for Intel Hyperflex Architecture FPGAs.
  https://www.intel.com/content/www/us/en/docs/programmable/683539/25-1-1.html
- [I21] Agilex 3 Configuration User Guide, *Understanding the Reset Release IP*.
  https://www.intel.com/content/www/us/en/docs/programmable/847422/25-1/understanding-the-reset-release-ip-.html
- [I22] Agilex 5 Logic Array Blocks and Adaptive Logic Modules User Guide, *Clear Logic Control*.
  https://www.intel.com/content/www/us/en/docs/programmable/813159/current/clear-logic-control.html
- [I23] Hyperflex Architecture High-Performance Design Handbook, *Initial Conditions and Hyper-Registers*.
  https://www.intel.com/content/www/us/en/docs/programmable/683353/24-3/initial-conditions-and-hyper-registers.html
- [I24] Arria 10 Core Fabric and General Purpose I/Os Handbook, *LAB Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683461/current/lab-control-signals.html
- [I25] Stratix V Device Handbook, *LAB Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683665/current/lab-control-signals.html
- [I26] Arria V Device Handbook, *LAB Control Signals*.
  https://intel.com/content/www/us/en/docs/programmable/683213/current/lab-control-signals.html
- [I27] Cyclone V Device Handbook, *LAB Control Signals*.
  https://intel.com/content/www/us/en/docs/programmable/683375/current/lab-control-signals.html
- [I28] Cyclone 10 LP Core Fabric and General Purpose I/Os Handbook, *LAB Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683777/current/lab-control-signals.html
- [I29] MAX 10 FPGA Device Architecture, *LAB Control Signals*.
  https://intel.com/content/www/us/en/docs/programmable/683105/current/lab-control-signals.html
- [I30] Cyclone 10 GX Device Design Guidelines, *Register Power-Up Levels and Control Signals*.
  https://www.intel.com/content/www/us/en/docs/programmable/683703/17-1/register-power-up-levels-and-control-signals.html
- [I31] Altera, *Device Documentation and Resources* (current / mature / discontinued family list).
  https://www.altera.com/design/devices/resources
- [I32] Altera, *Altera Extends FPGA Product Lifecycle Support to 2045*.
  https://www.altera.com/newsroom/news/press-release/altera-extends-fpga-product-lifecycle-support-2045
- [I33] Design Recommendations, *Identifying Synchronizers for Metastability Analysis*.
  https://www.intel.com/content/www/us/en/docs/programmable/683082/24-2/identifying-synchronizers-for-metastability.html
- [I34] Quartus Prime Pro Edition User Guide: Design Compilation, *Preserving Registers During Synthesis*.
  https://www.intel.com/content/www/us/en/docs/programmable/683236/24-1/preserving-registers-during-synthesis.html
- [I35] Stratix 10 Embedded Memory User Guide, *Asynchronous Clear and Synchronous Clear*.
  https://intel.com/content/www/us/en/docs/programmable/683423/24-2/asynchronous-clear-and-synchronous-clear.html
- [I36] Agilex 7 Embedded Memory User Guide, *Asynchronous Clear and Synchronous Clear*.
  https://intel.com/content/www/us/en/docs/programmable/683241/24-3/asynchronous-clear-and-synchronous-clear.html
- [I37] Altera / Intel, OFS `ofs-fim-common` (MIT), commit `147cae890b7d1245301cf5cde229f761b287b70d`,
  `src/common/mem_tg/tg_axi_mem/mem_ss_tg/mem_ss_tg_axi_100/src/mem_ss_tg_axi.sdc`.
  https://github.com/OFS/ofs-fim-common

**Microchip**
- [M1] PolarFire Family Power-Up and Resets User Guide, *User Reset Generation Scheme*.
  https://onlinedocs.microchip.com/oxy/GUID-6B69C1E4-1100-489D-9E27-D277F569B7B8-en-US-15/GUID-F9153718-5394-4B38-9E78-254996CCB08D.html
- [M2] CORERESET_PF.
  https://www.microchip.com/en-us/products/fpgas-and-plds/ip-core-tools/corereset-pf
  https://onlinedocs.microchip.com/oxy/GUID-6B69C1E4-1100-489D-9E27-D277F569B7B8-en-US-15/GUID-E805AD5A-375D-42BE-894C-299D888CDA52.html
- [M3] CoreResetP (SmartFusion2 / IGLOO2).
  https://www.microchip.com/en-us/products/fpgas-and-plds/ip-core-tools/coreresetp
  https://onlinedocs.microchip.com/oxy/GUID-199548F4-607C-436B-80C7-E4F280C1CAD2-en-US-1/GUID-0EEAE046-F236-4D79-A6B0-FF2DEBCD798F.html
- [M4] SmartFusion2 / IGLOO2, *Reset Circuit* (`DEVRST_N`).
  https://onlinedocs.microchip.com/oxy/GUID-2952C8AA-A592-489E-8058-3FD06065EDDB-en-US-7/GUID-267DA90D-4B0C-4029-91C8-990267D84EDC.html
- [M5] Libero Macro Library User Guide, *Sequential Logic* sections (SLE: `ALn`, `ADn`, `SLn`, `SD`, `EN`; note that SmartFusion2 / IGLOO2 flip-flops do not power up in a known state); PolarFire Fabric User Guide, *Logic Element*.
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-385D2758-AD2F-4D6B-AA94-F811A52ADE0D.html
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-385D2758-AD2F-4D6B-AA94-F811A52ADE0D_2.html
  https://onlinedocs.microchip.com/oxy/GUID-A24E5843-5F7D-4E27-982B-8490F03A92EB-en-US-8/GUID-5C066C4C-7B48-468A-A652-BA1BFB619243.html
- [M6] Microchip blog, *Make the Most of Rad-Hard RTG4 FPGAs with the Right Approach to Timing and Resets*.
  https://www.microchip.com/en-us/about/media-center/blog/2022/rad-hard-rtg4-fpgas
- [M7] Microchip, *Cost-Optimized PolarFire Core FPGAs and SoCs*.
  https://www.microchip.com/en-us/about/news-releases/products/cost-optimized-polarfire-core-fpgas-and-socs-from-microchip
- [M8] SmartFusion2 / IGLOO2, *Power-Up to Functional Time Sequence* (`POWER_ON_RESET_N`).
  https://onlinedocs.microchip.com/oxy/GUID-199548F4-607C-436B-80C7-E4F280C1CAD2-en-US-1/GUID-42278260-586C-4758-AFC8-526F8D11A76F.html
- [M9] Microchip application note AC380 (ProASIC3 / IGLOO flip-flop power-up state).
  https://www.microchip.com/content/dam/mchp/documents/FPGA/ApplicationNotes/ApplicationNotes/lpf_ac380_an.pdf
- [M10] ProASIC3 / IGLOO Fabric, *VersaTile* (asynchronous clear / preset, VersaNet).
  https://onlinedocs.microchip.com/oxy/GUID-D4B0B980-06B2-4775-9723-AB191BC4A430-en-US-1/GUID-0FBCD891-5925-4E55-AC49-7D16BB28D6EC.html
- [M11] RTAX-S / SL / DSP, *Power-On Reset and Brown-Out FAQs*.
  https://www.microchip.com/content/dam/mchp/documents/FPGA/ProductDocuments/SupportingCollateral/rtax_power_on_reset_brown_out_faqs_v2.pdf
- [M12] ATF15xx CPLD, *Macrocell* (asynchronous reset selection, `GCLR`, VCC power-up reset).
  https://onlinedocs.microchip.com/oxy/GUID-F1454631-FFF9-4807-A296-41526776DBA8-en-US-1/GUID-D393E747-3A6A-425F-94F1-952EA7BEEF92.html
- [M13] ATF22V10C / ATF22V10C(Q)Z Data Sheets (asynchronous reset product term, synchronous preset, power-up reset).
  https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/doc0735.pdf
  https://www.microchip.com/content/dam/mchp/documents/OTH/ProductDocuments/DataSheets/doc0778.pdf
- [M14] Microchip, *FPGA and PLD Product Overview*.
  https://onlinedocs.microchip.com/oxy/GUID-A4E7650B-AAE4-440A-A626-D12A92072872-en-US-2/GUID-63B3B976-E4DF-4457-975E-4662AB6CD7B2.html
- [M15] Microchip, *SynplifyPro and Identify* (`syn_preserve`, `syn_safe_cdc`).
  https://onlinedocs.microchip.com/oxy/GUID-6D5A3EB1-09CD-431F-A7E9-7BD72B0D029B-en-US-4/GUID-931ED28B-B7E9-4CC9-B8A1-7D5326B9A9E0.html
- [M16] AN4829, *RTG4 Radiation Mitigated Clock and Reset Network Usage* (formerly AC463).
  https://microchip.com/en-us/application-notes/an4829
- [M17] Synopsys, *Synplify Pro for Microchip Edition User Guide*, October 2021, published by Microchip
  (attribute syntax pp. 93–96; retiming p. 411; preservation p. 413).
  https://ww1.microchip.com/downloads/aemdocuments/documents/FPGA/core-docs/synnplifypro-me/synplify_pro_me_2021-03sp1/fpga_user_guide_Synplify_Pro_ME_2021.03SP1.pdf

**AMD / Xilinx**
- [A1] UltraFast Design Methodology Guide (UG949), *Synchronous Reset vs. Asynchronous Reset*.
  https://docs.amd.com/r/2023.1-English/ug949-vivado-design-methodology/Synchronous-Reset-vs.-Asynchronous-Reset
- [A2] UG949, *Checking for Reset Signals on the Address/Read Data Registers*.
  https://docs.amd.com/r/en-US/ug949-vivado-design-methodology/Checking-for-Reset-Signals-on-the-Address/Read-Data-Registers
- [A3] WP272, *Get Smart About Reset: Think Local, Not Global* (K. Chapman).
  https://docs.amd.com/v/u/en-US/wp272
- [A4] UG1387, *When and Where to Use a Reset*.
  https://docs.amd.com/r/2023.2-English/ug1387-acap-hardware-ip-platform-dev-methodology/When-and-Where-to-Use-a-Reset

**Lattice**
- [L1] ECP5 / ECP5-5G Family Data Sheet (DS1044). https://www.latticesemi.com/ECP5
- [L2] MachXO2 Family Data Sheet (slice set / reset, LSR). https://www.latticesemi.com/MachXO2

**Other**
- [X1] Altera MAX 7000 Programmable Logic Device Family Data Sheet (`GCLRn`, product-term clear / preset).
  https://www.digikey.co.uk/en/datasheets/intel-fpgasaltera/intel-fpgasaltera-m7000
- [X2] Intel support article, MAX II / MAX 7000 register power-up state.
  https://intel.com/content/www/us/en/support/programmable/articles/000077577.html
- [R1] Arm, AMBA AXI and ACE Protocol Specification (IHI 0022), Issue H.c, *Reset* (`ARESETn`).
  https://documentation-service.arm.com/static/602a9df190ee6824a1e02b98
- [C1] C. E. Cummings, D. Mills, S. Golson, *Asynchronous & Synchronous Reset Design Techniques — Part Deux*, SNUG Boston 2003.
  https://docenti.ing.unipi.it/~a011468/didattica/SE/Ppt/CummingsSNUG2003Boston_Resets.pdf
- [N1] NASA Office of Logic Design, *Design Guidelines and Criteria for Space Flight Digital Electronics: Reset*.
  https://klabs.org/DEI/References/design_guidelines/nasa_guidelines/reset/reset.htm
