# Roadmap: IPs to the new reset architecture and from Verilog to VHDL-93

| | |
|---|---|
| Audience | A Claude Code session (or a designer) running on the owner's computer. This file is self-contained: read it fully before the first step. |
| Owner's goals | 1. System Builder and Register Map Editor stay as they are; only the HDL they emit changes. 2. Every IP follows `docs/RESET_STANDARD.md`. 3. All HDL moves from Verilog to VHDL-93. 4. IPs become parametric again (VHDL generics) and the HDL Generator edits those generics. |
| Status | Not started, except the UART 1:1 translation (see Phase 1, step 1.1). Update the status table at the end of this file as work lands. |
| Repository state when written | `main` at `d7e909e` (early-alpha 0.1.100), plus the commit that adds this file. |

---

## 0. Read first

### 0.1 Project rules (they apply to every commit)

- Talk to the owner in **Turkish**. Write code, comments and the documents under `docs/` in **English**
  (written originally in English, not translated). `CHANGELOG.md` entries are **Turkish**.
- Every commit:
  1. raises `APP_VERSION` by 0.0.1 **only** when it touches application paths (`axil_studio/`, `studio.py`,
     `ips/`, `hdl/`, `generators/`, `interfaces/`, `requirements.txt`) and excluding any `*.md` file anywhere;
     non-application paths (`docs/`, `tests/`, `.github/`, `.githooks/`, `scripts/`, `examples/`, `*.md`)
     do not bump. `.githooks/pre-commit` runs `python scripts/bump_version.py --hook` automatically
     (manual `python scripts/bump_version.py` still always bumps);
  2. adds a section above the previous section in `CHANGELOG.md`: `## early-alpha 0.1.xx — <title>` when
     `APP_VERSION` changed, or `## (sürüm değişmedi) — <title>` when it did not;
  3. passes the tests it touches (`python -m pytest tests/<file>.py -q`); run the full suite
     (`python -m pytest -q`, about 10 minutes) before pushing.
- Branches: work on a feature branch. Push to `main` **only** when the owner says so ("maine gönder").
  Do not open pull requests unless asked.
- No backward compatibility during early-alpha: no conversion code for old projects or old files.
- **UI changes:** design the change, show it to the owner as screenshots, and change the application only
  after the owner approves ("pythonda tasarla, görsel olarak ilet, onaylamadan sisteme geçirme"). Use the
  application's theme colours. This applies to the HDL Generator generic editor (Phase 1, step 1.5) and
  to every other window that changes.
- Standards (`docs/*_STANDARD.md`) contain only sourced facts; code goes into separate template files.
- Code that comes from a vendor or from a published project is taken from the official source and its
  licence header is kept. ZipCPU files are GPL-3.0 / LGPL: the VHDL translations are derived works and
  keep the original copyright lines.

### 0.2 Documents this plan depends on

| File | Why |
|---|---|
| `docs/RESET_STANDARD.md` | The reset rules (RST-01 … RST-24). Key rules for IPs: RST-01, RST-07, RST-09, RST-11, RST-12, RST-13, RST-21. |
| `docs/RESET_TEMPLATES.md`, `docs/reset_templates/reset_bridge.vhd` | The reset bridge (T2) and its proof (`tests/test_reset_templates.py`). |
| `docs/AXI_VERIFICATION_STANDARD.md`, `docs/AXI_VERIFICATION_TEMPLATES.md` | AXI verification rules (AXV-xx) and the wb2axip formal templates. |
| `ips/README.md` | IP package layout (`axil-ip.json`, `hdl/`, `generator/`, …). |
| `ips/uart/docs/README.md`, `ips/uart/docs/PLAN.md` | UART IP, its VHDL translation and the later multi-channel plan. |
| `axil_studio/core/generators.py` | Generator protocol (`--in/--out/--batch`, `params`, `<instance>_pk.v`). |
| `axil_studio/core/axilpack.py` | Writes `_pk` wrappers. Its header explains why parameters were removed (see 0.4). |

### 0.3 Tools on the owner's computer

| Tool | Used for | Note |
|---|---|---|
| Python 3.11+ and `pip install -r requirements.txt` | the application and the tests | |
| Yosys with the GHDL plugin (`yosys -m ghdl`) | equivalence proofs, resource counts | The proofs in this repository were run with Yosys 0.33 and GHDL 4.1.0. The YosysHQ **OSS CAD Suite** ships Yosys, GHDL, the GHDL plugin, Icarus Verilog and SymbiYosys for Windows, macOS and Linux. |
| GHDL | VHDL analysis (`--std=93`), simulation | |
| Icarus Verilog | the existing Verilog testbenches (reference until they are replaced) | |
| SymbiYosys (`sby`) | AXI formal checks with the wb2axip property sets | It could not be run in the cloud session that wrote this plan; on the owner's computer it can. `docs/AXI_VERIFICATION_TEMPLATES.md` is marked "not run" until then. |
| cocotb (optional, `pip install cocotb`) | Python testbenches on GHDL | Proposed in step 0.4; decide there. |
| Libero SoC, Quartus Prime | synthesis checks, board tests | Phase 4. |

Before step 0.1, check every tool: `yosys -V`, `yosys -m ghdl -p "help ghdl"`, `ghdl --version`,
`iverilog -V`, `sby --help`, then run `python -m pytest tests/test_reset_templates.py tests/test_uart_vhdl.py -q`.
If a tool is missing, tell the owner which one and stop.

### 0.4 Why the IPs lost their parameters, and why they can have them again

HDL Designer and Libero designs use a VHDL top level. A VHDL top passes Verilog parameters as
`integer` generics, and 32-bit values such as address masks (`32'hFFFF_F000`) overflow a VHDL
`integer`. So every `_pk` wrapper got its parameter values written in as numbers (0.1.42), and generator
blocks got a plain `<instance>_axi.v` with values built in (0.1.56).

When the IP itself is VHDL, there is no mixed-language boundary. 32-bit values travel as
`std_logic_vector` generics, so nothing overflows. The IP entity keeps its generics, the `_pk` wrapper
passes them through, and the generator writes a `generic map` instead of editing code.

### 0.5 What the current HDL looks like (survey at `d7e909e`)

- Every IP and Studio HDL file uses the ZipCPU style: synchronous reset (`always @(posedge clk)` with
  `if (!S_AXI_ARESETN)`) plus `initial` values. No file uses an asynchronous reset. This breaks RST-01 and
  RST-07.
- VHDL exists only for the UART: `ips/uart/vhdl/*.vhd`, a 1:1 translation proven equivalent
  (`ips/uart/vhdl/equiv.py`, `tests/test_uart_vhdl.py`). Its parameter sweep is 268 / 288 sets done.
- Still Verilog only:
  - IP `axilgpio` (`ips/axilgpio/hdl/`);
  - Studio blocks: `hdl/v2005/common/skidbuffer.v`, `hdl/v2005/interconnect/{addrdecode,axilxbar}.v`,
    `hdl/v2005/wbuart32/*.v`, `hdl/v2005/hexbus/*.v`, `hdl/cmd_seq/rtl/*.v`;
  - generators that emit Verilog: `axil_studio/core/axilgen.py` (register-map slave),
    `axil_studio/core/xbargen.py` (interconnect), `axil_studio/core/axilpack.py` (`_pk`),
    `axil_studio/core/cmdseq.py`, and the IP generators under `ips/*/generator/`.
- The ARINC 429 IP (separate repository `a429`) is already VHDL with a reset synchronizer
  (`a429_rst_sync.vhd`) and record generics, but its modules use synchronous reset (`process (clk)`).

---

## 1. Principles

1. **Translate first, then change the reset; never both in one step.** A 1:1 translation is proven
   equivalent to the Verilog. The reset change is then made in VHDL and proven against the 1:1 VHDL. If
   both changed at once, a difference could not be traced to either cause.
2. **The Verilog stays untouched until its VHDL replacement is proven and tested on the board.** Then
   the Verilog moves to an archive folder (or is deleted; ask the owner) and is no longer exported.
3. **Every step leaves a proof in `tests/`.** Any later change to the VHDL is proven again
   automatically.
4. **One clock domain per IP needs no bridge inside the IP.** The IP's reset input (`S_AXI_ARESETN`)
   comes from the bridge of its clock domain, which belongs to the system level (RST-02). An IP that has a
   second clock domain inside carries a bridge for that domain only.
5. **Generators compute generic values; they do not write logic.** The only exceptions stay as today:
   the register-map slave (`axilgen`) and the interconnect (`xbargen`) are generated code. With D9 the
   register-map slave becomes the bus side of every IP (principle 8).
6. **Verification is phased (owner decision, 2026-12-16).** Each block first gets working code that is
   largely tested and verified (V1 / V2 / V3 / V4 / V7, simulation), so the flow moves forward quickly.
   Where a full proof does not finish in reasonable time, a bounded proof is accepted for now and marked
   *bounded* in the README and in section 7 (first case: the `ufifo` V3, whose induction does not
   converge because the FIFO memory is not reset). Closing every remaining case (unbounded proofs, the
   deferred sweep sets, deeper V5 / V6 checks) is a later stage per block, listed in section 7, not a
   blocker for the next step.
7. **Every IP ships its board test tool.** The owner runs the board tests, so each IP has an IP
   interface (`ips/<id>/interface/`, see `interfaces/README.md`) that drives the IP through the Debug
   Bridge and checks it on the board, like the UART interface (line settings, terminal, hardware
   validation). An IP without one gets it before its export-and-board step.
8. **The bus side of an IP is generated (owner decision D9, 2026-12-16).** An IP is delivered as a
   *core* with plain register ports (control outputs, status inputs, write / read strobes); AXIL Studio
   generates its AXI4-Lite register wrapper from the IP's register map with `axilgen`. The AXI protocol
   is then implemented and verified (V5) in one place instead of in every IP; the register map is the
   single source of the wrapper, the C header, the documents, the Debug Bridge view and the IP's board
   test tool; another bus (APB, Wishbone, AXI4) later means another wrapper generator, not new IPs.
   The core keeps the IP's behaviour; the wrapper may differ in handshake timing, so the
   core + wrapper pair is proven equal to the IP's previous AXI top at the transaction level (every
   read returns the same data, every write has the same effect), not clock by clock. Rolled out IP by
   IP after the pilot (step 3.3b); new IPs are written this way from the start.
   Scope: IPs with a register slave (GPIO, UART, the register / memory side of `cmd_seq`, new IPs).
   Not in scope: bus managers (the hexbus bridge `hbexecaxi`, the manager side of `cmd_seq`) and the
   interconnect (`axilxbar`, `addrdecode`); they keep their AXI logic and are verified directly with the
   AXI property sets (V5 with `faxil_master` / `faxil_slave` on every port).

---

## 2. VHDL-93 coding rules for this project

Write these into `docs/VHDL_CODING_RULES.md` in step 0.1, with the RST / AXV rule each one implements.

| Topic | Rule |
|---|---|
| Language | VHDL-93 (`ghdl -a --std=93 -Wall` clean). No VHDL-2008 features: no `process(all)`, no reading `out` ports, no conditional assignment inside a process, no `?:`-style operators. ASCII only, even in comments (strict VHDL-93 rejects other characters). |
| Reset | Control registers: `process (clk, rst_n)` with `if rst_n = '0' then … elsif rising_edge(clk) then … end if;`. The reset branch tests only the reset (RST-13). Every register in one process is reset, or none is (RST-12). |
| Initial values | No `:=` initial value on any signal that is synthesised (RST-07). Constants and generics may have defaults. |
| What is reset | Control path: yes (RST-09). Pure datapath and RAM contents: no (RST-10, RST-11). Registers that drive pins: yes, asynchronously (RST-19). AXI `xVALID` outputs are low during reset (RST-21, AXV-05). |
| Generics | `integer` / `natural` / `positive` with a `range` for counts and widths; `boolean` for options; `std_logic_vector` for any value that can reach 32 bits (masks, addresses, register reset words). Ranges reject impossible values at elaboration, as `reset_bridge.vhd` does for `DEPTH`. |
| Names | Entity, generic and port names stay as in the Verilog original, so registers maps, constraints and documentation keep working. |
| Attributes | Tool attributes side by side (Quartus and Synplify Pro), as in `reset_bridge.vhd` (RST-24). Only on synchronizers and bridges. |
| Formal code | ZipCPU `ifdef FORMAL` blocks are not translated; the Verilog originals stay as the reference for them. |

---

## 3. Verification methods (used by every phase)

| ID | Proves | How |
|---|---|---|
| V1 | 1:1 translation: same outputs on every clock | Yosys + GHDL plugin. Read the Verilog (gold) and the VHDL (gate) with the same parameters, `prep -flatten; async2sync`, `miter -equiv -flatten -make_assert`, `sat -verify -tempinduct -prove-asserts -set-init-undef` with reset asserted on the first step. Module by module, then the top. `ips/uart/vhdl/verif/equiv.py` is the working example. |
| V2 | V1 for every parameter value that matters | A parameter matrix: every option combination, and seeded random values for wide words. Use representative sets for slow modules (big FIFOs take tens of minutes each). The sweep must resume after an interruption (`equiv.py --sweep LOG --resume`). |
| V3 | Reset change: after reset, behaviour is unchanged, and nothing depends on an initial value | Miter between the 1:1 VHDL (gold, synchronous reset, initial values kept) and the reset-refactored VHDL (gate, asynchronous reset, no initial values). The gate starts from an arbitrary state. Reset is held for at least two clocks at the start and may be asserted again later (at the same time in both designs). Outputs are compared on every clock where reset was released at this clock and the previous one. A control register the gate forgets to reset makes the proof fail: this checks RST-07 and RST-09 automatically. Registers that only had an initial value in the gold get that value as their reset value in the gate. |
| V4 | Coding rules | A static test over every `.vhd`: no `:=` on signals, reset branch tests only the reset, strict VHDL-93 analysis. |
| V5 | AXI protocol | wb2axip `faxil_slave` bound to the VHDL design (Yosys reads both), `F_OPT_ASYNC_RESET = 1`, `F_OPT_INITIAL = 0`, `async2sync`; run with SymbiYosys (`docs/AXI_VERIFICATION_TEMPLATES.md`, F1–F4). Proof and cover tasks for each parameter set. |
| V6 | Function | Simulation on GHDL: the scenarios of the existing Verilog testbenches (UART: 40-format loopback, parity, adapter defaults; GPIO; crossbar). |
| V7 | Resources | Yosys synthesis for the target families only (Microchip PolarFire with `synth_microchip`, Intel Cyclone V with `synth_intel_alm`; no Xilinx flow), LUT / FF / carry / RAM counts, Verilog vs VHDL. The aim is to stop a resource blow-up in the translation, not a percentage tolerance: tests fail only on a gross increase (1.5x), every difference is reported, not hidden. Code is not reshaped only to improve a Yosys count. Final numbers come from Libero (Synplify Pro) and Quartus (V8). |
| V8 | Vendor tools and hardware | Libero and Quartus: the export synthesises without errors and with the expected attributes; the board passes the Debug Bridge self-test. |

---

## 4. Phases

Each step lists what to do, what to deliver and when it is done. Do the steps in order unless a step says
otherwise. One commit per step is a good size.

### Phase 0 — Foundations

**0.1 VHDL coding rules.** Write `docs/VHDL_CODING_RULES.md` from section 2 (English, sourced to the RST
and AXV rules). *Done when* the owner has read it.

**0.2 Shared reset bridge.** Copy `docs/reset_templates/reset_bridge.vhd` to the Studio HDL tree (for
example `hdl/vhdl/common/reset_bridge.vhd`) so the export can ship it. Keep the template and the copy
identical (a test compares them). *Done when* `tests/test_reset_templates.py` covers the copy.

**0.3 Shared verification tool.** Turn `ips/uart/vhdl/equiv.py` into a reusable module (for example
`scripts/hdlproof.py`) offering V1, V2 (parallel, resumable, crash retry, log file) and V3. Keep the UART
proof working through it. *Done when* `tests/test_uart_vhdl.py` passes on the new tool and a V3 example
(a small module with one register changed from initial value to asynchronous reset) passes, and a
deliberately broken V3 example (a register left without reset) fails.

**0.4 Simulation harness.** Decide with the owner: cocotb on GHDL (Python testbenches, reuses the Python
models the tests already have) or plain VHDL testbenches. Port one existing UART testbench as the
example. *Done when* that testbench passes on the UART VHDL and is run by pytest.

**0.5 Static rule check (V4).** A pytest that scans every `.vhd` under `ips/` and `hdl/vhdl/`. During
the transition it lists files that are not converted yet as expected failures, so progress is visible.

### Phase 1 — UART (pilot: the whole flow end to end)

**1.1 Finish the 1:1 sweep (V2).** 268 of 288 parameter sets are proven; all 268 are functionally
equivalent; 24 of them show a resource-only difference (one FF more in the VHDL, LUT within ±1 %). The
remaining 20 sets all have `LGFLEN = 10` (the largest FIFO) and are slow (about 2 hours for 9 sets with
4 workers in the cloud session).

    cd ips/uart/vhdl
    python verif/equiv.py --sweep reports/sweep.log --resume --jobs 4

The log `ips/uart/vhdl/reports/sweep.log` is in the repository; the run appends to it. Lower `--jobs` if Yosys
runs out of memory (crashed sets, `0/-1`, are retried one at a time). *Done when* 288 / 288 sets are
proven; record the summary (proven sets, worst LUT difference, sets with resource differences and why) in
`ips/uart/docs/README.md`, section *VHDL-93*.

**1.2 Reset refactor (V3, V4).** In `ips/uart/vhdl/` only: asynchronous reset from `S_AXI_ARESETN`, no
initial values, datapath and FIFO memory not reset, line outputs (TX, DE, /RE, RTS) reset asynchronously
to their idle levels. Keep the 1:1 VHDL as the V3 gold (for example in `ips/uart/vhdl/ref/`, not
exported). *Done when* V3 passes for the top and every module, V4 passes, and V7 is reported.

**1.3 Generics on the UART entity.** `axiluart_phy` keeps `INITIAL_SETUP`, `LGFLEN`, `HAS_TX`, `HAS_RX`,
`HAS_DE`, `HAS_RE`, `HAS_FLOW`, `DEF_CTRL`, `DEF_TIMING` as generics with the types from section 2
(32-bit words as `std_logic_vector`, `LGFLEN` as a ranged integer). A VHDL `_pk` wrapper
(`axiluart_phy_pk.vhd`) passes them through. *Done when* the V2 matrix passes on the refactored design
against itself through the wrapper, and GHDL elaborates the wrapper with non-default generics.

**1.4 Generator writes generics.** The generator protocol (`axil_studio/core/generators.py`) gets VHDL
output: `params` become a `generic map` on the instance in the generated top / `_pk`, typed per
generic. Values must be written as VHDL literals of the right type (`x"0001B200"`, `true`, `10`). *Done
when* the UART generator's batch output elaborates in GHDL for the defaults and for a few non-default
settings, and `tests/test_ip_generator.py` / `tests/test_hdl_generator.py` cover it.

**1.5 HDL Generator: edit generics.** The owner's requirement: the HDL Generator application edits the
generic structure. Proposal to show the owner:
- the generator window keeps its meaningful fields (clock, baud, line type …) and computes generics as
  today;
- a *Generics* view lists every generic of the instance with type, range, default, computed value and
  an override cell; an override is validated against the generic's type and range, kept in the project
  (`hdl_gen`), and marked as overriding the computed value;
- generics are read from the VHDL entity (a small VHDL entity / generic parser in `axil_studio/core/`,
  next to `portparse.py`).
Design it, send screenshots, and implement only after approval. *Done when* approved, implemented, and
covered by tests (parser, validation, round trip through the project file).

**1.6 Export and board.** HDL export (`axil_studio/core/export.py`) ships the UART VHDL, its `_pk`, the
reset bridge and a `files.f` in compile order. Synthesise in Libero and Quartus (V8); run the Debug
Bridge UART self-test on the board. *Done when* both tools synthesise without errors and the self-test
passes. Quartus is not installed on the owner's computer yet: until it is, V8 runs in Libero only
(PolarFire, Synplify Pro) for every finished block, and the Quartus half stays open in section 7. Then archive the UART Verilog (ask the owner where) and drop it from the export.

### Phase 2 — GPIO (`ips/axilgpio`)

Same flow, smaller: **2.1** 1:1 VHDL with V1 / V2 (`NOUT`, `NIN`, `DEFAULT_OUTPUT`), **2.2** reset
refactor with V3 / V4, **2.3** generics and VHDL `_pk`, **2.4** generator writes generics, **2.5** V5 with
`faxil_slave`, **2.6** export and board. Before 2.6, **2.5b** the GPIO IP interface
(`ips/axilgpio/interface/`, principle 7): write the outputs (load / set / clear / toggle), read the
inputs, show change flags and the interrupt, and a hardware validation that checks the outputs and the
inputs on the board (loopback or the owner's wiring), like the UART interface.

### Phase 3 — Studio blocks and the generated HDL

System Builder and Register Map Editor keep their windows and project files; only their HDL output
changes.

**3.1 `skidbuffer`, `addrdecode`, `axilxbar`.** 1:1 VHDL with V1 / V2, then reset refactor with V3. The
crossbar parameter matrix: number of masters and slaves, address map, options; address and mask generics
as `std_logic_vector`.

**3.2 `xbargen` emits VHDL.** The interconnect wrapper and its `_pk` become VHDL with a `generic map`
(address map as generics). *Done when* the System Builder tests and the example projects generate VHDL
that elaborates in GHDL and V1 passes against the Verilog crossbar for the example projects' address maps.

**3.3 `axilgen` emits VHDL.** The register-map slave is generated directly in the new reset style (it
is generated code, so there is no 1:1 step). Per field type (RW, RO, constant, pulse, W1C / W1S, access
strobes) a template test, a V5 run and the AXV-24 checks. *Done when* the golden files under
`tests/golden/` are replaced by VHDL ones and V5 passes for a register map that has every field type.

**3.3b Generated bus side for IP cores (D9, principle 8), pilot GPIO.** Owner decisions D10 / D11:
the features are added to `axilgen` first (in its Verilog output, proven with the V5 harness of 3.3a,
`scripts/axilgen_v5.py`), and 3.3 carries them into the VHDL output with the same V5. Names and
behaviour follow SystemRDL 2.0 (Accellera) and, where SystemRDL has none, the PeakRDL-regblock
extensions; nothing is invented. Each feature: generator, reference model in the V5 harness, mutation
tests, Icarus testbench, register editor (the screens are shown to the owner first), regspec stays
backward compatible.
- Software access types (SystemRDL `onwrite` / `onread`): write 1 to set / toggle (`woset`, `wot`),
  write 0 to clear (`wzc`), clear / set on read (`rclr`, `rset`). A field with a read side effect is
  marked in the register map, and the Debug Bridge does not poll it (it reads it only on request).
- A write-pulse field (`singlepulse`) and a read-only field may share bits: the write side gives the
  pulse, the read side returns the core's value (GPIO SET / CLEAR / TOGGLE, UART RXREG / TXREG).
- Fields the core also writes (`hwset` / `hwclr`, `we` with a hardware value) and the core told about
  software access (`swmod`, `swacc`): GPIO LOAD, `cmd_seq` IMEM_PTR / DMEM_PTR.
- Event flags (`stickybit`) with their value as an output to the core, and interrupts (`intr`, level or
  edge, with `enable` / `mask` from another field): GPIO's per-input masked interrupt.
- Counters (`counter`, `incr` / `decr`, `saturate`, `threshold`, `overflow`).
- Registers wider than 32 bits (`regwidth` > `accesswidth`) with read buffering (a read of the lowest
  word latches the value) and write buffering (a write of the highest word commits it), PeakRDL
  `buffer_reads` / `buffer_writes`, optionally triggered by a hardware signal.
- Software write enable from hardware or another field (`swwe` / `swwel`, a write lock).
- External registers and memories (SystemRDL `external`, `mem`): a register or an address window
  answered by the core with its own latency (a read waits until the core gives the data): UART RXREG
  (a FIFO pop must refresh the data before the next read), `cmd_seq` D-mem / I-mem windows.
- Optional error response (AXI SLVERR) for an access to an unused offset; off by default.
Then the GPIO pilot, after 2.2:
- `ips/axilgpio` split into a core (outputs with load / set / clear / toggle, inputs with change
  detection and interrupt) and its register map; the generated wrapper + core is proven equal to
  today's `axilgpio` at the transaction level (a new hdlproof check: same read data and same output
  pins after every AXI transaction, any handshake timing), V5 on the wrapper, V4 / V7 / V8 as usual.
  The GPIO board test tool (2.5b) reads the same register map.
- The IP package format (`axil-ip.json`, the regspec) records that the IP is a core with a generated
  bus side; HDL export emits wrapper + core.
*Done when* the GPIO pilot passes and the owner approves rolling D9 out. Then UART, `cmd_seq` and the
hexbus blocks follow, one step each, before their export-and-board steps.

**3.3c AXI4-Lite clock-crossing bridge (D11; not urgent).** An IP whose core runs on another clock gets
its whole register wrapper on the core clock; `xbargen` puts an AXI4-Lite clock-crossing bridge (an
asynchronous FIFO per channel, after ZipCPU wb2axip `axixclk.v`, which does the same for full AXI) in
front of that slave. No clock crossing inside register logic. Proof: AXI property sets on both sides
with two asynchronous clocks; a reset bridge per clock domain (RST-03).

**3.4 `cmd_seq`.** 1:1 VHDL with V1 / V2, reset refactor with V3, `cmdseq.py` emits VHDL. Its existing
formal and simulation benches (`hdl/cmd_seq/formal`, `hdl/cmd_seq/verif`) are ported or rerun against
the VHDL.

**3.5 hexbus Debug Bridge master and wbuart32.** 1:1 VHDL with V1 / V2, reset refactor with V3. The
Debug Bridge must keep working with the PC application unchanged (the example projects' simulations).

### Phase 4 — Integration

**4.1** The whole export is VHDL: `files.f`, every `_pk`, the system top of the examples
(`hdl/v2005/example/` becomes VHDL). **4.2** Libero and Quartus synthesis of every example project (V8).
**4.3** Board tests of the example projects (`examples/`). **4.4** Remove the Verilog from the export and
from the IP packages' `sources` lists; update `ips/README.md`, the IP READMEs and the Studio docs. **4.5**
Re-check `docs/RESET_STANDARD.md` checklist (section 7) for every IP.

### Phase 5 — Exchange formats (D12)

**5.1** SystemRDL import and export of a register map (regspec <-> `.rdl`), for the features of 3.3b.
**5.2** IP-XACT (IEEE 1685) export of an IP package (ports, bus interfaces, parameters, files, register
map), then import. AXIL Studio keeps its own formats (regspec, `axil-ip.json`) as the source.

### Separate track — ARINC 429 (`a429` repository)

Already VHDL with generics. Work: change the modules from synchronous to asynchronous reset (V3 against
the current VHDL), remove initial values (V4), and decide with the owner how the HDL Generator edits its
**record** generics (`G_PRESET_HS`, `G_PRESET_LS`): flatten them into scalar generics at the top, or teach
the generic editor records. Do this after Phase 1, when the generic editor exists.

---

## 5. Decisions to take with the owner

| ID | Question | Recommendation |
|---|---|---|
| D1 | Where are the reset bridges instantiated? | At system level, one per clock domain (RST-02): the export ships `reset_bridge.vhd` and the example tops instantiate it. IPs with one clock domain contain no bridge. |
| D2 | Simulation harness | **Decided: both** cocotb on GHDL and plain VHDL-93 self-checking testbenches (owner chose both for double verification, step 0.4). |
| D3 | What happens to the Verilog after a block is converted? | Keep it in an archive folder as the V1 reference until Phase 4, then delete it from the IP packages. |
| D4 | VHDL file location in IP packages | `ips/<id>/hdl/` holds the VHDL (the folder the package manifest names); the 1:1 reference goes to `ips/<id>/hdl/ref/` and is not exported. |
| D5 | How far does the V2 matrix go for slow modules? | Every option combination at small sizes, plus the largest size for a few seeded sets. |
| D6 | V3 for blocks whose induction does not converge (`ufifo`) | **Decided: bounded proof for now** (principle 6); an unbounded method (register correspondence, invariants) is a later stage. |
| D7 | Board tests | **Decided:** the owner runs them; every IP ships a board test tool (principle 7). |
| D8 | V8 without Quartus | **Decided:** Libero reports for every finished block now; Quartus when it is installed. |
| D9 | Where does the AXI register logic of an IP live? | **Decided:** in a wrapper AXIL Studio generates from the IP's register map (`axilgen`); the IP is a core with plain register ports (principle 8, step 3.3b, pilot GPIO). |
| D10 | Which register features, by which names? | **Decided:** those of 3.3b, named and behaving as in SystemRDL 2.0 / PeakRDL-regblock; added to `axilgen` and proven with V5 before the GPIO pilot. Not added: a 64-bit snapshot of its own (wide registers cover it), a full-FIFO write flag (the core's job). |
| D11 | Core clock different from the bus clock | **Decided:** solved on the bus: an AXI4-Lite clock-crossing bridge in the interconnect (3.3c), not inside register logic. Not urgent. |
| D12 | SystemRDL / IP-XACT | **Decided:** import / export in a later phase (Phase 5); own formats stay the source. |
| D13 | Language and the HDL Generator (2026-12-17) | **Decided:** VHDL only, no language choice in the application (a block without VHDL yet ships its Verilog automatically). The HDL Generator does two things per IP instance: the VHDL AXI wrapper from the IP's register map (`axilgen`), and the core's generics from the instance's configuration (generic map, types and ranges read from the entity, `vhdlparse.py`). A generator script only computes values (baud + clock -> `INITIAL_SETUP` ...), it never writes HDL. A register map that depends on the configuration (channels, widths) is a template with parameters (SystemRDL parameterized components), elaborated per instance (`regtemplate.py`); the same values go to the core's generics. |
| D14 | Where do the wires between register block and core live? (2026-12-17) | **Decided:** in a separate generated top per instance (`<inst>`: register block + core, wires only), shown to the user as one "AXI wrapper"; the register block generator stays unchanged (its proofs hold). One core entity per IP; any logic (inverting, joining bits) goes into the core. The whole IP is set in the register editor and saved as an IP, with no Python; the screens are shown to the owner before they are built. |

---

## 6. Risks

- **GHDL internal errors** on large FIFOs ("GHDL Bug occurred"): `equiv.py` already retries such runs; a
  retry cannot make a proof pass.
- **Memory:** several large-FIFO proofs at once can exhaust memory; lower the number of workers.
- **`std_logic_vector` generics in Libero / Synplify:** confirm in step 1.6 on the UART before other
  blocks depend on it.
- **Resource changes from the reset refactor:** asynchronous reset and no initial values can change LUT
  and FF counts (for example, SRL / shift-register inference is blocked on reset registers). Report V7 at
  every V3 step.

---

## 7. Status

| Step | State | Commit / note |
|---|---|---|
| 0.1 | written, awaiting owner review | `docs/VHDL_CODING_RULES.md` |
| 0.2 | done | `hdl/vhdl/common/reset_bridge.vhd` |
| 0.3 | done | `scripts/hdlproof.py` |
| 0.4 | done | `ips/uart/sim/{cocotb,vhdl}`, `tests/test_uart_sim.py` |
| 0.5 | done | `tests/test_vhdl_rules.py` |
| 1.1 | 272 / 288 proven, 0 failed; 16 LGFLEN=10 sets deferred (long run, low risk); 24 sets with one extra VHDL FF (HAS_TX=0, LGFLEN>=9) reported | `ips/uart/vhdl/reports/sweep.log`, `ips/uart/docs/README.md` |
| 1.2 | done: V3 skidbuffer 8 / 8 proven; txuart_v2, uart_phy_adapter, rxuart, ufifo, axiluart_v2, axiluart_phy bounded (40 / 24 / 24 / <=20 / 16 / 16 clocks), 0 failed; mutation caught; V4 clean; FF equal, rxuart LUT +23 % in Libero | `ips/uart/vhdl/verif/reset_v3.py`, `tests/test_uart_reset.py`, `ips/uart/docs/README.md` |
| 1.3 | done: `LGFLEN` ranged `integer range 2 to 10` on `axiluart_phy`; VHDL-93 `axiluart_phy_pk` forwards all 9 generics with packed `SLAVE_AXI_REQ`/`RSP` (pure wiring); SBY + GHDL miter (`mode prove`) 6 / 6 sets proven (defaults + 5 non-default), 3 / 3 mutations caught; GHDL `--std=93 -Wall` elaborates 6 / 6 and rejects `LGFLEN` `1`/`11`; Yosys FF count equal to core (`496` FF on PolarFire / Cyclone V); V4 clean | `ips/uart/vhdl/axiluart_phy.vhd`, `ips/uart/vhdl/axiluart_phy_pk.vhd`, `ips/uart/vhdl/verif/pk_equiv.py`, `tests/test_uart_pk_vhdl.py`, `tests/test_uart_vhdl.py`, `ips/uart/docs/README.md` |
| 1.4 | done: VHDL-93 entity/generic parser (`vhdlparse.py`), Verilog-to-VHDL literal conversion with width/range checks, typed `generic map` / direct instantiation / `_pk.vhd` wrapper output in `generators.py`, UART manifest `vhdl_*` entries; GHDL `--std=93 -Wall` elaboration + AXI4-Lite generic readback passes on defaults + 4 non-default sets (5/5) | `axil_studio/core/vhdlparse.py`, `axil_studio/core/generators.py`, `axil_studio/i18n/tr.json`, `ips/uart/generator/axil-generator.json`, `tests/test_vhdlparse.py`, `tests/test_hdl_generator.py`, `tests/test_ip_generator.py` |
| 1.5 – 1.6 | not started | |
| 2.1 | done: V1 6 / 6, V2 88 / 88 proven | `ips/axilgpio/vhdl/`, `tests/test_gpio_vhdl.py` |
| 2.2 | done: V3 6 / 6 bounded from reset (12 / 8 / 16 / 16 / 10 / 16 clocks), 0 failed; mutation caught; V4 clean; FF equal, no blow-up (1.5x + 4) | `ips/axilgpio/vhdl/verif/gpio_reset_v3.py`, `tests/test_gpio_reset.py`, `ips/axilgpio/docs/README.md` |
| 2.3 | done: generics audited (7 / 7 on `axilgpio.vhd`, unchanged); VHDL `_pk` wrapper (`axilgpio_pk.vhd`, 6 generics passed through, `C_AXI_DATA_WIDTH` fixed at 32); SBY (`abc pdr`) + GHDL miter 6 / 6 proven + wiring/generic mutations caught; GHDL `--std=93 -Wall` & elaboration across 6 sets + out-of-range rejected; V4 clean; Yosys FF equal (131) on PolarFire & Cyclone V | `ips/axilgpio/vhdl/axilgpio_pk.vhd`, `ips/axilgpio/vhdl/verif/pk_equiv.py`, `tests/test_gpio_pk_vhdl.py`, `tests/test_vhdl_rules.py`, `ips/axilgpio/docs/README.md` |
| 2.5 V5 GPIO VHDL | done: SBY (`smtbmc yices`, `F_OPT_ASYNC_RESET=1`, `F_OPT_INITIAL=0`, `async2sync`) + GHDL plugin + `faxil_slave` 6 / 6 proven (k-induction depth 10: defaults 1.4 s, NOUT=32/NIN=32 3.2 s, NIN=0 0.8 s, NOUT=1/NIN=1/SKID=0 0.8 s, LP=1 1.5 s, AW=8/SKID=0/LP=1 1.2 s), 6 / 6 cover reached (depth 30, 0.8–1.4 s: B/R completions, `o_gpio` update, `o_int` rise/fall for `NIN>0`, 4-beat bursts), 6 / 6 mutations caught (`bvalid_early`, `rresp_slverr`, `set_as_load`, `read_wrong_reg`, `int_unmasked`, `lowpower_rdata_not_cleared`), `tests/test_gpio_v5_vhdl.py` 14 / 14 passed (WSL) / 14 skipped without `sby` (Windows) | `ips/axilgpio/vhdl/verif/v5_gpio_vhdl.py`, `tests/test_gpio_v5_vhdl.py` |
| 2.4, 2.5b, 2.6 | not started | |
| 3.1 addrdecode | done: V1 8 / 8, V2 48 / 48 proven | `hdl/vhdl/interconnect/addrdecode.vhd`, `tests/test_addrdecode_vhdl.py` |
| 3.1 axilxbar | done: V1 9 / 9 (incl. defaults), V2 36 / 36 proven | `hdl/vhdl/interconnect/axilxbar.vhd`, `tests/test_axilxbar_vhdl.py` |
| 3.1 reset refactor | done: V3 addrdecode 8 / 8 proven; axilxbar 9 / 9 bounded from reset (10 / 8 / 7 / 6 / 5 clocks, defaults 5), 0 failed; mutation caught; V4 clean; FF equal, no blow-up (1.5x + 4) | `hdl/vhdl/interconnect/verif/xbar_reset_v3.py`, `tests/test_interconnect_reset.py`, `hdl/vhdl/README.md` |
| 3.2 xbargen VHDL | done: `gen_xbar_vhdl` + `gen_xbar_pk_vhdl` (`std_logic_vector(31 downto 0)` address generics, `hdl="verilog"\|"vhdl"` option); V4 static rules clean (11 / 11 specs); GHDL `--std=93 -Wall` & `--synth` clean (11 / 11); Yosys `-m ghdl` PolarFire synth clean (6 / 6); V1 SymbiYosys BMC (depth 12, `smtbmc bitwuzla`) 9 / 9 passed (5 example crossbars + 2 `_pk` + 2x2 multi-master + `_pk`), mutation caught; Verilog goldens untouched | `axil_studio/core/xbargen.py`, `axil_studio/core/hdlspec.py`, `axil_studio/core/axilgen.py`, `scripts/xbargen_vhdl_eq.py`, `tests/test_xbargen_vhdl.py` |
| V8 Libero | done for finished blocks (30 / 30 runs, 0 errors, no >1.5x blow-ups; wide `std_logic_vector` generics work in Synplify; Quartus open / not installed). Findings: `VHDL_93` project mode required (`VHDL2008` rejected `uart_phy_adapter.vhd:93` `CD371`; fixed in 1.2 with a typed constant); `axilgpio.v:467` rejects `NIN=32` (`CS101`) while `axilgpio.vhd` passes. | `scripts/libero_report.py`, `tests/test_libero_report.py`, `ips/uart/vhdl/reports/libero*.log`, `ips/axilgpio/vhdl/reports/libero.log`, `hdl/vhdl/interconnect/reports/libero_addrdecode.log` |
| 3.3a axilgen V5 (Verilog output) | done: 16 / 16 proven (k-induction), 11 / 11 mutations caught | `scripts/axilgen_v5.py`, `verif/axil/`, `tests/test_axilgen_v5.py` |
| 3.3 batch 2: axilgen VHDL output (counters, wide / buffered registers, triggers, external registers, memory windows) | done: every axilgen feature now has VHDL output; equal to the V5-proven Verilog output clock by clock after reset (bounded) for all 15 maps x 4 `(OPT_SKIDBUFFER, OPT_LOWPOWER)` combos = 60 / 60 (16 clocks; `sparse` 16 / 12, `wide` 16 / 8, `trig` 10 / 8 without / with skid buffer, where 16 clocks take over 30 minutes); 10 / 10 mutations caught; V4 and `ghdl --std=93 -Wall` clean. The miter assumes 2-FF synchronizer inputs idle around reset (the VHDL synchronizers reset to 0, the Verilog ones do not) and compares RDATA only while RVALID when OPT_LOWPOWER is off | `axil_studio/core/axilgen_vhdl.py`, `scripts/axilgen_vhdl_eq.py`, `tests/test_axilgen_vhdl*.py` |
| 3.3 batch 1: axilgen VHDL output (regular registers) | done: 18 / 18 batch-1 maps V4-clean, `ghdl --std=93 -Wall` clean, elaborated in 4 `(OPT_SKIDBUFFER, OPT_LOWPOWER)` combos + min AW, synthesized with `yosys -m ghdl`, GHDL sim sanity green; equal to the V5-proven Verilog output clock by clock after reset (bounded, 16 clocks, `sparse` 12): 8 maps x 4 = 32 / 32, 5 / 5 mutations caught. Known, intended difference: the VHDL 2-FF input synchronizers reset to 0, the Verilog ones do not, so a read accepted in the first two clocks after reset may return different synchronizer data (not compared). Batch 2 (counters, wide/buffered, triggers, external, mem) pending | `axil_studio/core/axilgen_vhdl.py`, `hdl/vhdl/common/skidbuffer.vhd`, `scripts/axilgen_vhdl_eq.py`, `tests/test_axilgen_vhdl.py`, `tests/test_axilgen_vhdl_eq.py` |
| 3.3b IP AXI wrapper (D13) | started: `ipwrap.py` builds an IP instance from its definition (in the register map template: parameters, derived values, checks, core entity + generics, pins, connections; no Python): the register block `<inst>_regs` and the AXI wrapper `<inst>` that holds it and the core, wires only (a source driving a whole port goes straight into the port map, so clocks get no delta delay). Rules checked with a message each: every core / register block input and output pin driven, each bit once; directions, widths, names, constants, generic ranges; unused outputs warned. GPIO defined this way: the generated VHDL wrapper equals the GPIO pilot's top (proven equal to axilgpio.v) clock by clock after reset, 5 / 5 sets bounded 12 clocks, 4 / 4 wiring mutations caught; generated VHDL strict VHDL-93 (GHDL). GPIO core in VHDL (new reset style) proven equal to the Verilog core (k-induction, NIN 1 / 5 / 32). Register Map Editor screens (owner-approved): step list Core -> Parameters -> Registers -> Connections -> Check and save with ok / warning marks; core entity read from the VHDL (generics with range / default, ports) and generic map; parameter / derived / check tables; connections in a table with endpoint drop-downs, name-based suggestions (clock / reset, `i_`/`o_<reg>_<field>`, else a pin) and a live read-only wrapper diagram; check builds for preview values and shows errors / warnings and both generated files; 'Save as IP' writes the definition; 'Add core…' turns a plain map into an IP; plain maps unchanged. Not yet: editing formula-given registers in the editor (read-only with a note), saving a definition into a project / library. Next: HDL Generator / export use | `axil_studio/core/ipwrap.py`, `axil_studio/tools/ip_editor.py`, `tests/test_ip_editor.py`, `ips/axilgpio/core/{axilgpio_regs.regspec.json,axilgpio_core.vhd,verif/top_eq.py,verif/core_eq.py}`, `tests/test_ipwrap.py`, `tests/test_gpio_core_vhdl.py` |
| 3.3b register map templates (D13) | started: `regtemplate.py` (parameters with range / default / bool, `if`, register arrays with `count` / `stride` and `{i}`, expressions in numbers and names, restricted evaluator); GPIO map as template `ips/axilgpio/core/axilgpio_regs.regspec.json`, identical to the pilot's map (and its generated HDL) for 125 configurations incl. the proof sets, so the pilot's proofs hold; `gpio_regspec.gpio_spec` elaborates it. Next: HDL Generator per instance (wrapper + generic map), VHDL-only export, register editor for templates (screens to the owner first) | `axil_studio/core/regtemplate.py`, `tests/test_regtemplate.py` |
| 3.3b GPIO pilot, part 1: core + generated wrapper | transaction-level equivalence with axilgpio.v bounded (24 clocks) 5 / 5, cover reached, 5 / 5 mutations caught; V5 on the wrappers 16 / 16 proven; package format and HDL export not yet | `ips/axilgpio/core/`, `tests/test_gpio_d9.py` |
| 3.3b batch F2: memory windows (mem, mementries) | in Verilog output: maps `mem`, `memonly` 4 / 4 proven, 7 / 7 mutations caught by V5 and by Icarus | `axilgen.py`, `tests/data/hdl/mem_win.hdlspec.json` |
| 3.3b batch F1: external registers, err_if_bad_addr / err_if_bad_rw | in Verilog output: maps `ext`, `ext2`, `err` 4 / 4 proven, 18 / 18 mutations caught by V5, 15 / 18 by Icarus (a write while an external write waits, an external read and write together and the turn taking only by the proof) | `axilgen.py`, `tests/data/hdl/ext_regs.hdlspec.json` |
| 3.3b batch D: buffer triggers (wbuffer_trigger / rbuffer_trigger) | in Verilog output: map `trig` 4 / 4 proven, 10 / 10 mutations caught by V5, 8 / 10 by Icarus (a write in the trigger clock and a sync trigger's delay only by the proof) | `axilgen.py`, `tests/data/hdl/trig_bufs.hdlspec.json` |
| 3.3b batch E: swwe / swwel (bus write enables) | in Verilog output: map `swe` 4 / 4 proven, 9 / 9 mutations caught by V5, 8 / 9 by Icarus (a blocked write in the IP's hwset clock only by the proof) | `axilgen.py`, `tests/data/hdl/swe_fields.hdlspec.json` |
| 3.3b batch D: wide registers (regwidth 64 / 128), buffer_writes, buffer_reads | in Verilog output: map `wide` 4 / 4 proven, 10 / 10 mutations caught by V5 and by Icarus | `axilgen.py`, `tests/data/hdl/wide_regs.hdlspec.json` |
| 3.3b batch C: counter (incr / decr values, saturate, thresholds, overflow / underflow) | in Verilog output: map `cnt` 4 / 4 proven, 11 / 11 mutations caught by V5, 9 / 11 by Icarus (bus write in the counting clock only by the proof) | `axilgen.py`, `tests/data/hdl/cnt_fields.hdlspec.json` |
| 3.3b batch B: hwset / hwclr / we, swmod / swacc, hw = rw flags, edge intr, enable / mask | in Verilog output: map `hwb` 4 / 4 proven, 13 / 13 mutations caught by V5, 12 / 13 by Icarus (same-clock bus write + we only by the proof) | `axilgen.py`, `tests/data/hdl/hwb_props.hdlspec.json` |
| 3.3b batch A: woset / wot / wzc / rclr / rset, alias, pulse + RO | in Verilog output: map `rdl` 4 / 4 proven, 10 / 10 mutations caught (V5 and Icarus); Debug Bridge skips rclr / rset registers in Read all and live watch; register editor offers them after the owner sees the screens | `axilgen.py`, `tests/data/hdl/rdl_kinds.hdlspec.json` |
| 3.4 cmd_seq 1:1 | done: V1 10 / 10, V2 48 / 48 proven (unbounded compositional: `cmd_seq_core`, `cmd_seq`, `cmd_seq_axi4`); 3 / 3 mutations caught; `ghdl --std=93 -Wall` clean; FF and RAM equal on PolarFire and Cyclone V (PolarFire raw CFG higher because Verilog `R[0..15]` muxes map to `MX4` and VHDL's to `CFG4`; `CFG+2*MX4` +11.8% on core defaults; owner decision: the Yosys guard counts an MX4 as 2 LUTs, Libero decides). V8 Libero (Synplify Pro, MPF100T, defaults; synthesis numbers, the standalone compile then stops at I/O placement because the block has more ports than the package): LUT4 Verilog / VHDL core 4214 / 4256, cmd_seq 4867 / 4800, cmd_seq_axi4 4931 / 4811; DFF 1123 / 1082, 1387 / 1389, 1389 / 1391; RAM equal; ARI1 897 / 900, 1269 / 1520, 1261 / 1558 (VHDL +20 % ARI1 in the cmd_seq wrapper: all 288 extra cells are Synplify's wide-mux use of ARI1 for the CSR read `core_reg_arr(sr_ridx)`, which Verilog's `core_regs[32*sr_ridx +: 32]` maps to LUTs; LUT4 is lower in VHDL, arithmetic equal; left as is, no tool-shaping) | `hdl/vhdl/cmd_seq/`, `hdl/vhdl/cmd_seq/verif/equiv_cmdseq.py`, `hdl/vhdl/cmd_seq/reports/sweep.log`, `tests/test_cmdseq_vhdl.py`, `hdl/vhdl/cmd_seq/reports/libero.log` |
| 3.5 hexbus 1:1 | done (1:1 step, V3 reset refactor later): 13 / 13 modules hand-translated to strict VHDL-93 (`hbdechex`, `hbpack`, `hbdeword`, `hbgenhex`, `hbidle`, `hbnewline`, `hbints`, `hbauto`, `hbexecaxi`, `rxuartlite`, `txuartlite`, `hexbus_axil_top`, `hexbus_axil_top_pk`; 5 Wishbone/unused skipped: `hbbus`, `hbexec`, `hbconsole`, `console`, `hbaxil`); V1 13 / 13 (10 proven, 3 bounded: `hbidle` 256, `rxuartlite` 256, `hbauto` 32, 0 failed); V2 67 / 67 (43 proven, 24 bounded: `hbidle` 256, `rxuartlite` 128–256, `txuartlite` 256, `hbauto` 32, 0 failed); 6 / 6 mutations caught; GHDL `--std=93 -Wall` & `--synth` clean + 4 / 4 out-of-range generics rejected; PolarFire (MX4=2 LUT) and Cyclone V synth equal FF/RAM across all 13 modules, 0 blow-ups (1.5x + 4) | `hdl/vhdl/hexbus/`, `hdl/vhdl/hexbus/equiv_hexbus.py`, `hdl/vhdl/hexbus/sweep.log`, `tests/test_hexbus_vhdl.py`, `tests/test_vhdl_rules.py`, `hdl/vhdl/README.md` |
| 3.4b cmd_seq reset refactor | V3 8 / 10 BOUNDED(12-16) (`core_*` 12, `seq_defaults`/`seq_large_tmo65535`/`axi4_defaults` 14, `seq_small` 16), 2 timeout at 30 min without counterexample (`seq_min_tmo`, `axi4_small_ids` reached `k=15` UNSAT); 4 / 4 mutations caught; V4 and `ghdl --std=93 -Wall` clean; zero RTL register/RAM diffs (`prep -flatten`: `cmd_seq_core` 815=815 FF bits; `cmd_seq`/`cmd_seq_axi4` -128 bits are RAM read registers absorbed into `$mem_v2` after dropping `:=`). With Yosys `fsm_encoding="none"` (avoiding Yosys 0.72 `fsm_extract` `consteval.h:136` crash on `cmd_seq.sw_state` and one-hot recoding of async `$adff` FSMs that caused default-flow PolarFire +10..+13 FF), PolarFire `cmd_seq_core` matches 1:1 (FF 795->795, CARRY 278->278, RAM 0->0), `defaults`/`large` drop 2 vestigial init-bypass SLEs (FF 1420->1418 / 1422->1420, RAM 4->4), and `small` absorbs `core_imem_data` into LSRAM (FF 1406->1340, RAM 8->4); Cyclone V infers uninitialized `stk` (and small `imem`) as `MISTRAL_MLAB` instead of `MISTRAL_FF` (`axi4_defaults` RAM 4->13, FF 17869->17832, default-flow 17847). Libero V8 (Synplify Pro, MPF100T, defaults): RAM equal (RAM1K20 4 + RAM64x12 1 both), ARI1 `cmd_seq` 1520->1521, `cmd_seq_axi4` 1558->1555, DFF 1389->1357 / 1391->1359; the whole DFF difference is Synplify pushing the reset-less ref `pc` (9 bits) forward into 41 `pc_ret` SLEs, which an asynchronously reset `pc` does not allow (`sr_state` 5+1 vs 6 is encoding only), so the design's register set is equal; place fails only on I/O count (block alone, 325 / 385 > 244 pins), synthesis numbers valid. Logs `hdl/vhdl/cmd_seq/reports/libero.log` | `hdl/vhdl/cmd_seq/`, `hdl/vhdl/cmd_seq/ref/`, `hdl/vhdl/cmd_seq/verif/cmdseq_reset_v3.py`, `hdl/vhdl/cmd_seq/reports/v3_run.log` |
| 3.5 hexbus reset refactor | done: 1:1 files moved to `ref/` (equiv_hexbus.py V1/V2 gold preserved); all 13 modules hand-refactored to RST-01..RST-24 (`rst_n` / `S_AXI_ARESETN` async active-low reset, `i_reset` sync `'T'` soft reset, unreset datapath & `scan_mem`, RST-24 attributes on `rxuartlite`, RST-19 `o_uart_tx` idle `'1'`, no `:=` on signals); V3 29 / 29 passed (21 proven: 6 parameterless leaves, `hbexecaxi` 4/4, `rxuartlite` `TB=4`, `txuartlite` 3/4, `hexbus_axil_top` 4/4 compositional, `hexbus_axil_top_pk` 3/3 compositional; 8 bounded: `hbidle` 512, `rxuartlite` 256–512, `txuartlite` `TB=24` 512, `hbauto` 3/3 32; 0 failed); 5 / 5 V3 mutations caught; V4 clean (`ref/` under 1:1 exception); GHDL `--std=93 -Wall` & `--synth` clean + 4 / 4 out-of-range generics rejected; PolarFire & Cyclone V FF/RAM equal across all 13 modules (`661` FF, `3`/`30` RAM on top); Yosys `hbidle` LUT `8->70` PF / `15->73` CV and `hbauto`/`rxuartlite` `CARRY` shifts documented as pure Yosys mapping artifacts (top PF LUT `+12.5%`, CV `+3.2%`, 0 blow-ups on tested modules) Libero V8 after two hand fixes (hbidle: separate 30-bit increment, LUT 36 -> 8 vs 1:1 7; hbauto: one shared period decrementer `period_src` / `period_dec`, top ARI1 254 -> 222): hbauto / hbidle / rxuartlite alone FF, ARI1, RAM equal; `hexbus_axil_top` RAM equal, DFF 661 -> 660 and ARI1 219 -> 222 are Synplify mapping only (constant top bit of txuartlite `baud_counter`, a compare and a mux on ARI1), same logic; V3 after the fixes: top 4 / 4 proven, hbidle BOUNDED(512), hbauto 3 / 3 BOUNDED(32), 5 / 5 mutations caught (`hdl/vhdl/hexbus/libero.log`). | `hdl/vhdl/hexbus/*.vhd`, `hdl/vhdl/hexbus/ref/`, `hdl/vhdl/hexbus/hexbus_reset_v3.py`, `hdl/vhdl/hexbus/equiv_hexbus.py`, `tests/test_hexbus_vhdl.py`, `tests/test_vhdl_rules.py`, `hdl/vhdl/README.md` |
| 3.x | not started | |
| 4.x | not started | |
| a429 | not started | |
| VHDL-only export | done | All app-facing paths (`export.py`, `hdlspec.py`, `xbargen.py`, `axilgen.py`, `generators.py`, `ipwrap.py`, `sources.py`, UI tools & manifests for `uart`, `axilgpio`, interconnect, and examples) emit VHDL-93 only with zero language selector in the app; `reset_bridge.vhd` added alongside `skidbuffer.vhd` in `common`; stem-clash check blocks `skidbuffer.v` vs `skidbuffer.vhd`. `cmd_seq` (3.4b) and `hexbus` (3.5b) ship as Verilog until their reset refactors merge. Verilog gold generators (`axilgen.gen_verilog`, `xbargen.gen_xbar*`, `hdlspec.verilog`, `axilpack`) kept only for non-app tests/proofs. Windows pytest: 898 passed, 717 skipped, 22 xfailed (0 failed); WSL GHDL (`GHDL 7.0.0-dev` on export, generators, xbargen, axilgen, ipwrap, vhdlparse, rules, part2/hdl): 451 passed, 1 skipped, 5 Qt deselected, 22 xfailed (0 failed); `i18n_check.py`: 0 missing. | `axil_studio/core/{export,hdlspec,xbargen,axilgen,axilgen_vhdl,generators,ipwrap,vhdlparse,sources,filecheck}.py`, `axil_studio/tools/{hdl_generator,regmap,ip_library}.py`, `axil_studio/i18n/tr.json`, `ips/{uart,axilgpio}/`, `examples/` |
