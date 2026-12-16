# AMBA AXI Verification Standard

| | |
|---|---|
| Scope | Synthesisable RTL with AXI4, AXI4-Lite or AXI4-Stream interfaces: managers, subordinates, interconnects / crossbars, bridges (CDC, width, protocol) and register (CSR) blocks. Independent of any project. |
| Primary targets | Altera (Intel) and Microchip FPGA flows; Verilog, SystemVerilog and VHDL. Tool recommendations follow these two vendors' flows (Section 5). |
| Secondary targets | AMD / Xilinx flows and ASIC. |
| Audience | Mainly AI agents that write, modify or verify AXI RTL; also design and verification engineers. |
| Keywords | **MUST**, **MUST NOT** and **SHOULD** carry their usual normative meaning. |
| Related documents | `RESET_STANDARD.md` (reset structure; the reset rules here agree with it). `AXI_VERIFICATION_TEMPLATES.md` (formal set-up taken from published property sets). |

## Purpose and key decisions

**Why this document exists.** Most AXI bugs only appear under a particular ordering or under
backpressure: `AW` and `W` arriving on different clocks, payload changing while `READY` is held low,
`VALID` waiting for `READY` (deadlock), one write taking effect twice. An ideal testbench where
everything arrives on the same clock shows none of these. This document defines the minimum work
needed before an AXI block can be called "verified".

**Key decisions:**

1. **The Arm specification is the single source for the protocol.** Rules come from Arm's AXI and
   AXI4-Stream specifications and from Arm's official protocol assertion library [ARM1][ARM2][ARM3].
   Tools (AMD, Altera, open source) implement these rules; they are not their source.
2. **The specification issue is fixed.** AXI4 / AXI4-Lite rules come from IHI 0022 **Issue H.c**. Issue J
   (March 2023) removed the AXI3, AXI4, AXI4-Lite, ACE and ACE5 content and kept the AXI5 family, so Issue
   J and later (K, L) are not used as the source for AXI4 verification [ARM1][ARM4]. AXI4-Stream rules
   come from IHI 0051 Issue B, which covers AXI4-Stream and AXI5-Stream [ARM2].
3. **Two methods together: formal and simulation.** Formal proof for the control path (handshakes,
   counters, FSMs, skid buffers); constrained-random simulation with a scoreboard for the datapath and
   end-to-end data integrity. Neither replaces the other (Section 4).
4. **It can be completed with free tools.** Because the primary targets are FPGA flows, every mandatory
   step has a free tool (Section 5), with one gap stated openly: there is no free, complete formal
   property set for AXI4 (full) (Section 4.2). Commercial tools speed the same steps up; they are not
   required.
5. **The testbench is tested too.** Known bugs are inserted into the design on purpose and the
   verification is shown to catch them (AXV-26). A verification environment that finds no bugs may be
   one that cannot find bugs.
6. **No rule without a source.** Protocol rules rest on the specification and tool facts rest on vendor
   documents. Behaviours the specification leaves open and this standard chooses are marked "choice of
   this standard".

## 0. Procedure for agents

1. When writing or changing an AXI interface, apply the protocol rules in Section 2, and derive the
   verification requirements in Section 3 from the interface type (AXI4, AXI4-Lite, AXI4-Stream) and the
   component role (manager, subordinate, interconnect, bridge, CSR).
2. Name the rule ID (`AXV-xx`) in the change description, assertion name or test name.
3. Choose verification tools for the target vendor from Section 5. If a tool is not installed, tell the
   user; do not report results as if the tool had run.
4. Before reporting a verification as "passed", check the closure criteria in Section 6. A test that
   passes only with ideal traffic (`READY` always 1, `AW` and `W` on the same clock) does not count as
   passed.
5. If a formal proof is bounded (BMC), report it as "no failure up to N steps", not as a proof. State
   how many parameter sets were tried.
6. If a rule cannot be met, write an exception as described in Section 7 and tell the user.

## 1. Terms

- **Manager / Subordinate:** the side that starts a request / the side that answers it. Arm switched to
  these names from master / slave in IHI 0022 Issue H.b (January 2021) [ARM1][ARM5]. For AXI-Stream Arm
  uses Transmitter / Receiver [ARM5]. Old names may remain in code and signal names (`S_AXI_*`,
  `M_AXI_*`).
- **Transfer (handshake):** `VALID` and `READY` both seen high on the same rising clock edge of a
  channel.
- **Payload:** every channel signal other than `VALID` / `READY` (address, data, strobe, response, ID,
  burst information, `LAST`, `USER`, stream qualifiers).
- **Outstanding:** a transaction whose request has been accepted and whose response has not yet been
  given.
- **Backpressure:** the receiver holding `READY` low.
- **BMC / prove / cover:** the three modes of formal verification (Section 4.2).

## 2. Protocol rules

The rules in this section are the protocol itself; each is checked by an assertion or a checker. Arm's
assertion names (`AXI_ERRM_*`: manager error, `AXI_ERRS_*`: subordinate error, `AXI_REC*`:
recommendation, `AXI_AUX*`: auxiliary) are in Arm DUI 0534 [ARM3]; AMD's protocol checker is a
synthesisable form of the same assertions [AMD1].

### 2.1 All channels (AXI4, AXI4-Lite, AXI4-Stream)

**AXV-01 — A transfer happens only when `VALID && READY`. MUST.**
A transfer takes place on the rising clock edge where `VALID` and `READY` are both high [ARM1][ARM2].

**AXV-02 — `VALID` must not depend on `READY`. MUST.**
A source must not wait for `READY` before raising `VALID`; there is no combinational or sequential
dependency from `READY` to `VALID`. A receiver may wait for `VALID` before raising `READY` [ARM1][ARM2].
*Rationale:* if both sides wait for each other, the interface deadlocks.

**AXV-03 — `VALID` stays high until the handshake. MUST.**
Once raised, `VALID` stays high until the transfer happens [ARM1][ARM2].

**AXV-04 — Payload is stable until the handshake. MUST.**
On every clock where `VALID == 1 && READY == 0`, all payload signals of the channel hold their value
[ARM1][ARM3].

**AXV-05 — `VALID`s are low during reset. MUST.**
While `ARESETn` is low, a manager drives `ARVALID`, `AWVALID` and `WVALID` low and a subordinate drives
`RVALID` and `BVALID` low (`TVALID` on AXI4-Stream). The earliest a manager may raise `ARVALID`,
`AWVALID` or `WVALID` is "at a rising `ACLK` edge after `ARESETn` is HIGH" [ARM1]: in Figure A3-1 of
[ARM1], `ARESETn` goes high after one rising edge and `VALID` goes high only after the next one, so a
`VALID` never rises on the same edge that releases reset. On AXI4-Stream, a
transmitter may begin driving `TVALID` only at a rising `ACLK` edge following a rising edge at which
`ARESETn` is high [ARM2]. `ARESETn` may be asserted asynchronously; its deassertion must be synchronous to
`ACLK` [ARM1][ARM2]. All other signals may take any value during reset. This rule matches
`RESET_STANDARD.md` RST-21.

**AXV-06 — Waiting time is bounded. SHOULD.**
After `VALID` rises, `READY` arrives within an upper bound. The bound is written in the design's
documentation and used in the assertion. Arm gives this as a recommendation rule (`AXI_RECS_*` /
`AXI_RECM_*`) [ARM3]. Formal tools need such a bound to prove the absence of deadlock.

### 2.2 Dependencies between channels (AXI4, AXI4-Lite)

**AXV-07 — The order of the write channels is free. MUST.**
A manager may raise `AWVALID` before, after or on the same clock as `WVALID`; a subordinate accepts all
three orders. A subordinate may wait for `AWVALID`, `WVALID` or both before raising `AWREADY` or
`WREADY`. A manager must not wait for `AWREADY` or `WREADY` before raising `AWVALID` or `WVALID` [ARM1].

**AXV-08 — The write response follows both handshakes. MUST.**
A subordinate raises `BVALID` only after both the `AW` handshake and the last `W` handshake (the beat
with `WLAST` on AXI4) have completed [ARM1].

**AXV-09 — Read data follows the address handshake. MUST.**
A subordinate raises `RVALID` only after the `AR` handshake has completed [ARM1].

**AXV-10 — Reads and writes are independent. MUST.**
The protocol defines no ordering between the read and write channels. If an order is needed between a
read and a write, the manager provides it (by waiting for the response of the earlier transaction)
[ARM1].

### 2.3 AXI4-Lite

**AXV-11 — AXI4-Lite constraints. MUST.**
- The data bus is 32 or 64 bits wide, and every transaction is the width of the bus; the burst length
  is 1 [ARM1].
- There are no IDs: all transactions use one fixed ID, so writes complete in order among themselves and
  reads complete in order among themselves. A subordinate may optionally carry ID signals so it can be
  connected to a full AXI interface unchanged [ARM1].
- There is no exclusive access: `BRESP` / `RRESP` is never `EXOKAY` (`2'b01`) [ARM1].

**AXV-12 — Write strobes are applied per byte. MUST (choice of this standard).**
A subordinate applies each bit of `WSTRB` to its byte. A write with `WSTRB == 0` completes normally
(`BVALID` is returned), changes no byte and has no side effect.
*Rationale:* the specification requires every manager and interconnect to drive correct strobes, and
requires a subordinate that provides memory access to support strobes fully. Other subordinates may
use all strobes, ignore them and treat every write as full width, or reply with an error to strobe
combinations they do not support [ARM1]. This standard picks full strobe support for every
subordinate, because it is the most compatible option: a bridge from full AXI to AXI4-Lite may produce
partial writes and writes with all strobes low, and the specification permits but does not require such
writes to be suppressed [ARM1].

### 2.4 AXI4 (full)

**AXV-13 — Burst rules. MUST.**
- A burst must not cross a 4 KB address boundary.
- `AxBURST = 2'b11` is reserved and not used.
- `INCR` is at most 256 beats (`AxLEN` 0..255); `FIXED` at most 16 beats; `WRAP` only 2, 4, 8 or 16 beats,
  with a start address aligned to the transfer size.
- `2^AxSIZE` must not exceed the data bus width in bytes; on narrow and unaligned transfers, `WSTRB` may
  be high only on the valid byte lanes.
- The number of `W` beats is `AWLEN + 1` and the number of `R` beats is `ARLEN + 1`; `WLAST` / `RLAST` is
  high exactly on the last beat [ARM1].

**AXV-14 — IDs, ordering and interleaving. MUST.**
- Responses to transactions with the same ID return in request order; transactions with different IDs
  may complete out of order [ARM1].
- Write data must not be interleaved: AXI4 has no `WID`, and `W` data follows the `AW` order. Write data
  interleaving existed in AXI3 and is deprecated from AXI4 onwards [ARM1].
- **Read data may be interleaved.** Beats of read transactions with different `ARID` values can be
  interleaved within the AXI ordering model. A manager that issues reads with different IDs must accept
  interleaved read data, unless the interface declares the `Read_Interleaving_Disabled` property and the
  attached subordinate guarantees not to interleave. If the property is not declared, it is taken as
  false, that is, interleaving is possible [ARM1].

**AXV-15 — Exclusive access. MUST (in designs that support exclusive access).**
The total number of bytes is a power of 2 and at most 128; the address is aligned to the total size; the
burst length is at most 16 beats. `EXOKAY` is returned only for an exclusive transaction [ARM1].

### 2.5 AXI4-Stream

**AXV-16 — Stream rules. MUST.**
- While `TVALID && !TREADY`, `TDATA`, `TSTRB`, `TKEEP`, `TLAST`, `TID`, `TDEST` and `TUSER` are stable
  [ARM2][ARM3].
- `(TKEEP, TSTRB)` pairs: `(1,1)` data byte, `(1,0)` position byte, `(0,0)` null byte. `(0,1)` is reserved
  and must not be used [ARM2][INT3].
- Width converters and switches merge only transfers with matching `TID` and `TDEST`, and never merge a
  transfer that carries `TLAST` with a following transfer [ARM2].
- A one-beat packet (`TLAST` on the first beat), a transfer whose bytes are all null, and packets sent
  back to back without gaps are handled correctly (choice of this standard: verification exercises these
  cases explicitly).

## 3. Verification requirements

### 3.1 All components

**AXV-17 — A protocol checker is on in every test. MUST.**
The rules of Section 2 are checked in every simulation by an independent protocol checker or assertion
set, and in formal verification by a property set. The checker must not come from the author of the
design (use one of the libraries in Section 5).

**AXV-18 — Every test runs under four backpressure profiles. MUST (choice of this standard).**
On every channel of the receiving side (`AWREADY`, `WREADY`, `BREADY`, `ARREADY`, `RREADY`, `TREADY`):
1. **P0 — no backpressure:** `READY` held at 1 (back-to-back transfers, full bandwidth).
2. **P1 — after `VALID`:** `READY` rises only 0..N clocks after `VALID` is seen. This profile catches an
   AXV-02 violation (a source that waits for `READY`).
3. **P2 — oscillating / random:** `READY` toggles between 0 and 1 with fixed or random durations.
4. **P3 — long stall:** `READY` stays low for tens of clocks (queues filling, timeouts, fairness).
On the source side, `VALID` gaps (back to back, randomly spaced) are varied in the same way.
*Rationale:* the `READY` generation policies of the AMD AXI VIP (`GEN_OSC` / `RAND_OSC`, `GEN_EVENTS` /
`RAND_EVENTS`, `GEN_AFTER_VALID_*`) serve the same purpose [AMD2]; this standard defines four
tool-independent profiles.

**AXV-19 — Reset in mid-operation is exercised. MUST.**
`ARESETn` is applied while transactions are outstanding, bursts are half done and backpressure is
present; after reset is released the block starts clean and its first transactions complete correctly.
The reset structure itself is checked against `RESET_STANDARD.md`.

### 3.2 Subordinate

**AXV-20 — Subordinate scenarios. MUST.**
- `AW` first (`W` 1..N clocks later), `W` first (`AW` 1..N clocks later), both on the same clock.
- `BREADY = 0` and `RREADY = 0` held for a long time, while new requests do not corrupt the pending
  response.
- `WSTRB` patterns: all 0, single byte, partial, all 1 (AXV-12).
- A read and a write to the same address on the same clock.
- Access to undefined or unaligned offsets: documented response (`OKAY` or `SLVERR`), no side effect,
  no deadlock.

### 3.3 Manager

**AXV-21 — Manager scenarios. MUST.**
- The manager raises `VALID` while the subordinate holds `READY = 0` (especially the first transaction
  after reset; profile P1).
- Payload stays stable during long `READY = 0` periods on every channel.
- `SLVERR` and `DECERR` are injected and the manager's error path (status bit, interrupt, retry) works.
- No queue overflow or ID clash at the maximum number of outstanding transactions.
- AXI4 managers that issue reads with different IDs: read data interleaved between those IDs is
  accepted and reassembled correctly (AXV-14).

### 3.4 Interconnect / crossbar

**AXV-22 — Interconnect scenarios. MUST.**
1. All managers read and write the same subordinate at the same time; data does not mix.
2. Fairness: while one manager produces continuous traffic, the others are served within a bounded
   time.
3. Unmapped address: `DECERR` (`2'b11`) returns to the right manager, and later transactions are not
   disturbed.
4. Boundary addresses: each window's `base`, last valid address and first address outside it.
5. A subordinate's `SLVERR` (`2'b10`) reaches the right manager unchanged.
6. Backpressure isolation: while manager 0 holds `BREADY` / `RREADY` low, manager 1 → subordinate 1
   traffic keeps flowing.
7. Ordering: consecutive requests from one manager to two subordinates of different speed return in
   request order on AXI4-Lite or for the same AXI4 ID.
8. ID widening on AXI4: the manager number is added to the ID and the response returns to the right
   manager.
9. Arbitration under `AW` / `W` skew: while manager 0 has issued `AW` and delays `W`, manager 1's early
   `W` does not go to the wrong target.
10. Simultaneous reads and writes on every manager.
11. Reset in mid-operation (AXV-19).
12. No combinational loop on the `VALID` / `READY` paths (shown by static analysis and by the skid buffer
    / register slice structure).
13. AXI4: read data from different subordinates for different IDs may arrive interleaved at a manager;
    every beat reaches the right manager with the right ID and `RLAST` (AXV-14).

### 3.5 Bridges

**AXV-23 — Bridge scenarios. MUST (for the relevant bridge type).**
- **Clock domain bridge:** no data lost or repeated at equal (phase-shifted), fast-to-slow, slow-to-fast
  and non-integer ratios (for example 100 MHz ↔ 133.33 MHz); the reset on each side is synchronised
  separately as in `RESET_STANDARD.md`.
- **Width converter:** narrowing (one beat split into several), widening (strobe and `TKEEP` packing),
  unaligned start, 4 KB boundary.
- **AXI4 → AXI4-Lite:** a burst split into single-beat transactions, no `EXOKAY` returned, error
  responses combined: if any part returns an error, the combined response is an error. The protocol
  specification defines no rule for combining responses, so which code is returned (for example
  `SLVERR` for every error, or `DECERR` taking precedence) is a design decision of the bridge; it is
  documented and the scenarios cover `SLVERR`, `DECERR` and a mix of both.

### 3.6 Register (CSR) blocks

AXI4-Lite subordinates generated from a register map are verified on two axes: protocol (AXV-17) and
register meaning. A protocol checker does not catch register logic bugs (wrong bit slice, strobe mask,
`W1C` priority).

**AXV-24 — Behaviour is verified per field type. MUST.**

| Field type | Behaviour to verify | Corner cases |
|---|---|---|
| `RW` | Reset value; written bits update according to the strobes; visible at the output and on read-back. | Partial strobe, zero strobe; no spill into neighbouring and reserved bits; read + write on the same clock. |
| `RO` | Returns the hardware value; writes change nothing and have no side effect. | Write attempt with full strobes; latency on inputs that go through a synchronizer. |
| Constant / reserved | Returns a constant value (0 in reserved bits); writes have no effect. | Documented behaviour at unused offsets. |
| Pulse (`WO` / pulse) | Writing 1 gives a 1 at the output for exactly one clock; reads return 0. | No pulse if the byte is masked by its strobe; one write under backpressure does not give two pulses. |
| `W1C` / `W1S` | A hardware event sets the flag; software clears it by writing 1 (`W1C`) or sets it (`W1S`); writing 0 has no effect. | Hardware event and software clear on the same clock: the documented priority (usually hardware wins and the event is not lost) is proven; the interrupt output combines correctly with its mask. |
| Access strobes (write / read pulse) | One clock, only when a valid handshake targets this register. | One pulse for a transaction stretched by backpressure; when `AW` and `W` arrive on different clocks, one pulse once both have completed. |

The behaviour of these field types corresponds to access properties defined by Accellera SystemRDL 2.0;
the type names in the table are common industry abbreviations, not SystemRDL property names. In
SystemRDL terms: `RW` / `RO` / `WO` are `sw = rw` / `r` / `w`; `W1C` is `onwrite = woclr`; `W1S` is
`onwrite = woset`; the pulse type is `singlepulse` [ACC1].

**AXV-25 — The parameter matrix is verified. MUST.**
If a block's behaviour changes with its parameters (skid buffer on / off, low-power mode, address width,
optional channels), verification is not done with default parameters only: every mode is closed
separately in formal and in simulation. If address decoding only looks at the low bits, the behaviour of
the high bits (aliasing or `SLVERR`) is documented and tested.

### 3.7 Testing the testbench

**AXV-26 — Mutation testing. MUST.**
At least the following bugs are inserted into the design temporarily, one at a time, and the
verification is shown to catch each one:
1. Drop `VALID` one clock early while `READY == 0` → the AXV-03 assertion catches it.
2. Raise `BVALID` before the last `W` handshake → the AXV-08 assertion catches it.
3. Break the application of one `WSTRB` bit → the scoreboard catches it.
4. Leave a `VALID` at 1 during reset → the AXV-05 assertion catches it.
A mutation that is not caught shows a gap in the verification environment; the work is not done until it
is closed.

## 4. Methods

### 4.1 Layers

| Layer | Used for | What it catches |
|---|---|---|
| Formal (BMC, prove, cover) | Control path: handshakes, counters, FSMs, skid buffers, arbiters, CSR logic | Orderings and corner cases that simulation does not hit; deadlock; outstanding counter overflow |
| Constrained-random simulation with scoreboard | Datapath, deep FIFOs / RAMs, long bursts, large interconnects, end-to-end data integrity | Lost data, wrong target, wrong data; structures where formal does not scale |
| Static analysis | Lint, combinational loops, CDC / RDC, reset structure, X propagation | `VALID` / `READY` loops, unsynchronised crossings, synthesis / simulation mismatch |
| On-board monitoring | Real traffic | Environment differences (clocks, reset, real latencies); live violation detection with a synthesisable checker |

### 4.2 Formal verification

**Modes.** BMC searches for a violation within `0..N` steps and proves nothing beyond `N`. Prove
(k-induction or PDR) proves for all time; k-induction needs invariants that tie the design's internal
state to the property counters (for example, FIFO fill level = number outstanding). Cover shows that
every basic scenario (write, read, backpressure, `DECERR`, simultaneous arbitration) is reachable; it is
always run, so that a wrong `assume` cannot lock up the design and let a proof pass vacuously.

**Which property set for which interface.** In the open-source `wb2axip` repository:
- AXI4-Lite: `faxil_slave`, `faxil_master` and `faxil_register` are complete property sets [ZIP1].
- AXI4-Stream: `faxis_slave` and `faxis_master` [ZIP1].
- AXI4 (full): `faxi_slave` and `faxi_master` in the repository are a partial subset. The README states
  that the version in the master branch is incomplete and that the complete AXI properties are kept
  elsewhere; the header of `faxi_slave.v` says the subset "is not intended to be functional" and that
  the full set is sold by Gisselquist Technology [ZIP1]. A formal proof of an AXI4 (full) interface
  therefore needs the commercial `wb2axip` set, a commercial formal AXI VIP, or Arm's assertion library
  [ARM3] on a commercial formal tool (Section 5.4). Without one of these, AXI4 (full) protocol compliance
  is covered by simulation with an independent checker (AXV-17), and this gap is reported as an
  exception (Section 7).

**Designs with asynchronous reset.** For designs that follow `RESET_STANDARD.md` (asynchronous assert,
synchronous deassert, no initial values in RTL):
- Turn on the property set's asynchronous reset mode. In the `wb2axip` properties this is the
  `F_OPT_ASYNC_RESET` parameter: the reset assertions also apply on the same clock cycle, and the
  stability properties are suspended while reset is asserted [ZIP1][ZIP2].
- Because the RTL has no initial values, turn off the property set's assumptions that rely on initial
  values (`F_OPT_INITIAL = 0` in `wb2axip`) and assume reset at the start. A control register whose reset
  was forgotten then starts with a free value chosen by the solver, and is caught if it breaks a property
  [ZIP1].
- The reset bridge is verified separately (in a multi-clock model, with reset falling between clock edges
  and releasing synchronously). AXI blocks receive a reset that is already released synchronously; in
  these blocks, reducing asynchronous flip-flops to a synchronous model (Yosys `async2sync`) speeds the
  proof up [YOS1].
- Initial values may appear only on verification helper registers (for example `f_past_valid`), under a
  `FORMAL` guard.

**VHDL designs.** In the open-source flow a VHDL design is read with GHDL's Yosys plugin; the Verilog
property modules are bound in a Verilog wrapper around the design [YOS1][GHDL1].

**SVA support.** Open-source Yosys / SymbiYosys supports immediate assertions (`assert`, `assume`,
`cover`, `$past`); concurrent SVA with sequences and temporal operators needs the Verific front end
(YosysHQ Tabby CAD Suite) [YOS1][YOS2]. The `wb2axip` properties use the immediate-assertion style and
run in the open-source flow. Running Arm's concurrent SVA library [ARM3] formally needs a commercial
formal tool.

### 4.3 Simulation

- The scoreboard takes the expected result of every transaction from an independent reference model,
  never from the design's own output.
- Random traffic covers the profiles of AXV-18, the scenarios of AXV-20..25 and the parameter matrix.
- A 4-state simulator (one that shows `X` / `U`) is used in at least one run: 2-state simulators hide a
  missing reset.
- In a UVM flow, the register layer's built-in sequences (reset value, bit bash, access) automate part
  of AXV-24; the `W1C` race, pulse and single-pulse-per-strobe rules are tested separately [IEEE1].

## 5. Tools

### 5.1 Altera (Intel) flow

| Tool | Provides | Note | Source |
|---|---|---|---|
| Altera AXI4 Bus Functional Models | AXI4 memory-mapped manager / subordinate and AXI4-Stream BFMs; assertions for protocol checking. Generated from the IP Catalog or Platform Designer. | The Quartus Prime Pro documentation lists the supported simulators. This is the BFM Altera points users to (see the next row). | [INT1][INT3] |
| Siemens EDA AXI Verification IP Suite (Intel / Altera FPGA Edition) | AXI3 / AXI4 BFMs | The AXI3 BFM is no longer supported in the FPGA Edition and is no longer included in licences from the FPGA Self-Service Licensing Center. Support for the AXI4 BFM is deprecated from Quartus Prime Pro 25.1 and moves to the Altera AXI4 BFM. Since Quartus Prime 26.1 the suite is no longer provided and its licence is removed; Altera directs users to the Altera AXI3 and AXI4 BFMs. The announcement is in the licensing guide, not in the 26.1 software release notes, which list no removed features. | [INT2][INT4][INT5][INT6][INT7] |
| Questa (Intel / Altera FPGA Edition) | Simulator | Distributed with Quartus. | — |
| Signal Tap | On-board signal capture | Can be used together with a synthesisable protocol checker. | — |

### 5.2 Microchip flow

| Tool | Provides | Note | Source |
|---|---|---|---|
| Libero BFMs | BFM command files Libero generates for some hard blocks (for example FIC, PCIe) | Not a general-purpose AXI protocol checker. | [MCH1][MCH2] |
| CoreAXI4Interconnect | AXI4 interconnect IP, free with a Libero licence | Systems using this IP still run the AXV-22 scenarios. | [MCH3] |
| SmartDebug / Identify | On-board monitoring | — | — |

No general-purpose AXI protocol checker or VIP from Microchip was found while researching this document.
In the Microchip flow, protocol checking is done with the independent tools of Section 5.3.

### 5.3 Vendor-independent tools (usable in both flows)

| Tool | Type | Licence | Design language | AXI coverage | Source |
|---|---|---|---|---|---|
| SymbiYosys + ZipCPU `wb2axip` properties (`faxil_slave`, `faxil_master`, `faxil_register`, `faxis_slave`, `faxis_master`) | Formal | SymbiYosys ISC; `wb2axip` Apache-2.0 | Verilog; VHDL through GHDL-Yosys | AXI4-Lite, AXI4-Stream. AXI4 (full): only a partial, non-functional subset is public (Section 4.2). | [YOS1][ZIP1][ZIP2] |
| cocotb + `cocotbext-axi` | Simulation in Python, BFMs, scoreboard | cocotb BSD; `cocotbext-axi` MIT | Verilog, SystemVerilog, VHDL (depends on the simulator) | AXI4, AXI4-Lite, AXI4-Stream | [OSS1][OSS2] |
| OSVVM | VHDL verification library and AXI components | Apache-2.0 | VHDL | AXI4, AXI4-Lite, AXI4-Stream | [OSS3] |
| UVVM (Bitvis VIP) | VHDL verification framework and AXI VIP (`bitvis_vip_axi`, `bitvis_vip_axilite`, `bitvis_vip_axistream`) | Apache-2.0 | VHDL | AXI4, AXI4-Lite, AXI4-Stream | [OSS4] |
| GHDL, Icarus Verilog, Verilator | Simulators | GPL / LGPL | VHDL; Verilog; Verilog / SystemVerilog | — | — |

Verilator is 2-state; to see a missing reset, complement it with a 4-state simulator (GHDL, Icarus,
Questa) (Section 4.3).

### 5.4 Secondary targets and commercial tools

- **AMD / Xilinx:** the AXI Protocol Checker (PG101) is a synthesisable form of Arm's assertions and runs
  in simulation and on the board [AMD1]. AXI VIP (PG267) and AXI4-Stream VIP (PG277) are SystemVerilog
  VIPs with `READY` generation policies [AMD2][AMD3]. AMD IPs come with Vivado; check the licence terms
  before using them on non-AMD targets.
- **Commercial formal and VIP:** Cadence Jasper (AMBA ABVIP), Synopsys VC Formal and VC VIP, Siemens
  Questa Formal and QVIP, YosysHQ Tabby CAD Suite (Verific front end for SVA and VHDL), Aldec Riviera-PRO,
  and the complete `wb2axip` AXI4 property set from Gisselquist Technology. These close the AXI4 (full)
  formal gap of Section 4.2 and can use Arm's concurrent SVA library directly; they do not change the
  requirements of Section 3.

### 5.5 Choice by project profile

| Profile | Formal | Simulation and scoreboard | Independent protocol checking |
|---|---|---|---|
| Altera, mostly open source | SymbiYosys + `wb2axip` (AXI4-Lite, AXI4-Stream) | cocotb + `cocotbext-axi` or the Altera AXI4 BFM | Altera BFM assertions or `wb2axip` |
| Microchip, VHDL | SymbiYosys + GHDL-Yosys + `wb2axip` (AXI4-Lite, AXI4-Stream) | OSVVM or UVVM (GHDL / Questa) | OSVVM / UVVM checkers |
| AXI4 (full) interface, open source only | Control-path sub-blocks only (skid buffers, FIFOs, counters); the interface itself has no free complete property set | cocotb + `cocotbext-axi`, OSVVM or UVVM, with interleaved and out-of-order read traffic | the simulation library's checker; the formal gap recorded as an exception |
| Commercial sign-off | Jasper / VC Formal / Questa Formal + AMBA formal VIP | UVM + commercial VIP | code + functional + formal coverage, mutation |

## 6. Closure criteria

An AXI block counts as "verified" only when all of the following are reported:

- [ ] Protocol checker on in every test, zero violations (AXV-17).
- [ ] Every test ran under backpressure profiles P0..P3 (AXV-18).
- [ ] The scenarios for the component role (AXV-20..23), the CSR field types (AXV-24) and the parameter
      matrix (AXV-25) are covered.
- [ ] Reset in mid-operation exercised (AXV-19).
- [ ] Every mutation caught (AXV-26).
- [ ] Formal: zero violations; every cover point reached; either proven with prove, or the BMC depth
      stated explicitly. For AXI4 (full), the property set used is named, or its absence is recorded as
      an exception.
- [ ] Functional coverage: channel order (`AW` first, `W` first, same clock), strobe patterns, response
      types (`OKAY`, `SLVERR`, `DECERR`; `EXOKAY` on AXI4), and on AXI4 burst types, lengths, sizes,
      aligned / unaligned bursts, bursts touching the 4 KB boundary and interleaved read data; on
      interconnects, the cross of manager × subordinate × read / write × backpressure profile.
- [ ] Code coverage (line, branch, condition, FSM) reported; unreachable code backed by formal evidence
      or a written reason.
- [ ] Which parameter sets were verified and which tool versions were used is written down.

## 7. Exceptions

If a rule cannot be met, the exception is written in the verification report and in the change
description: rule ID, reason (missing tool, state-space size, third-party IP), scope, and how the risk
was closed. Typical exceptions: large interconnects that do not scale in formal (closed with simulation,
with control-path sub-blocks kept in formal); third-party IP without source (black-box verification with
a checker on its interfaces only); AXI4 (full) interfaces without a complete formal property set (closed
with simulation, Section 4.2).

## 8. References

Links point to the vendors' online documentation. Version numbers change; search the same title in the
current version.

**Arm**
- [ARM1] AMBA AXI and ACE Protocol Specification, ARM IHI 0022, Issue H.c (AXI3, AXI4, AXI4-Lite). Rules
  used here: *Reset* (A3.1.2), *Definition of AXI4-Lite* (B1.1), *Read interleaving property* (E1.12).
  https://documentation-service.arm.com/static/602a9df190ee6824a1e02b98
  (online: https://developer.arm.com/documentation/ihi0022/hc)
- [ARM2] AMBA AXI-Stream Protocol Specification, ARM IHI 0051, Issue B (AXI4-Stream and AXI5-Stream).
  https://documentation-service.arm.com/static/64819f1516f0f201aa6b963c
- [ARM3] AMBA 4 AXI4, AXI4-Lite, and AXI4-Stream Protocol Assertions User Guide, ARM DUI 0534B.
  https://developer.arm.com/documentation/dui0534/latest
- [ARM4] AMBA AXI Protocol Specification, ARM IHI 0022, Issue J, release history (2023/Mar/01: "AXI3,
  AXI4, AXI4-Lite, ACE, and ACE5 content removed").
  https://documentation-service.arm.com/static/63ff0ebd56ea36189d4e7ee7
- [ARM5] Arm, *AMBA Inclusive Terminology* (new names per protocol; AXI-Stream: Transmitter / Receiver).
  https://documentation-service.arm.com/static/6593f499b52744113be625aa

**Altera (Intel)**
- [INT1] Altera AXI4 Bus Functional Model User Guide (Quartus Prime Pro).
  https://www.intel.com/content/www/us/en/docs/programmable/838773/25-1/axi4-memory-mapped-bfm-overview.html
  https://www.intel.com/content/www/us/en/docs/programmable/838773/25-1/protocol-checking-assertions.html
- [INT2] Mentor VIP Intel FPGA Edition: AMBA AXI3 and AXI4 User Guide; AXI Verification IP Suite licence.
  https://www.intel.com/content/www/us/en/content-details/820953/mentor-vip-intel-fpga-edition-amba-axi3-and-axi4-user-guide.html
  https://www.intel.com/content/www/us/en/docs/programmable/683472/25-1/axi-verification-ip-suite-license-fpga.html
- [INT3] Altera AXI4 BFM, AXI4-Stream byte types (`TKEEP` / `TSTRB` encoding).
  https://www.intel.com/content/www/us/en/docs/programmable/838773/25-1/data-members-in-axi4streambytesdataerror.html
- [INT4] Quartus Prime Pro Edition 25.1 Software and Device Support Release Notes, *Deprecated Features
  and Functions* (AXI4 BFM in the Siemens EDA AXI Verification IP Suite deprecated; moves to the Altera
  AXI4 BFM).
  https://www.intel.com/content/www/us/en/docs/programmable/683706/25-1/deprecated-features-and-functions.html
- [INT5] Altera knowledge base, AXI3 BFM no longer supported in the Siemens EDA AXI Verification IP Suite
  licence (FPGA Edition); Quartus Prime Standard 24.1std release notes, *Removed Features and Functions*.
  https://community.altera.com/kb/knowledge-base/why-is-the-siemens-eda-axi3-bus-functional-model-bfm-license-feature-mgcvipaeaxi/342565
  https://www.intel.com/content/www/us/en/docs/programmable/683593/24-1std/removed-features-and-functions.html
- [INT6] Quartus Prime Pro Edition 26.1 and 26.1.1 Software and Device Support Release Notes, *Removed
  Features and Functions* (26.1: "No Quartus® Prime features or functions have been removed").
  https://docs.altera.com/r/docs/683706/26.1/quartus-prime-pro-edition-version-26.1-software-and-device-support-release-notes/removed-features-and-functions
  https://docs.altera.com/r/docs/683706/26.1.1/quartus-prime-pro-edition-version-26.1.1-software-and-device-support-release-notes/removed-features-and-functions
- [INT7] Altera FPGA Software Installation and Licensing, 26.1, *Document Revision History*, document
  version 2026.07.24: "Removed Siemens EDA® AXI Verification IP Suite License (Altera FPGA Edition)." /
  "The Siemens EDA® AXI Verification IP Suite (Altera FPGA Edition) is no longer provided." / "Use the
  Altera AXI3 and AXI4 BFMs instead."
  https://docs.altera.com/r/docs/683472/26.1/altera-fpga-software-installation-and-licensing/document-revision-history-for-the-altera-fpga-software-installation-and-licensing

**Microchip**
- [MCH1] SmartFusion2 / IGLOO2, *FIC Interface* (BFM files generated by Libero).
  https://onlinedocs.microchip.com/oxy/GUID-AFCB5DCC-964F-4BE7-AA46-C756FA87ED7B-en-US-21/GUID-ED03BEDA-8293-49B8-8436-8C836C5AD7DD.html
- [MCH2] Microchip, *Bus Functional Model*.
  https://onlinedocs.microchip.com/oxy/GUID-E54C85EF-C33B-4E1E-A006-276B04B0FF9B-en-US-12/GUID-7F41677A-DD44-46BB-85D8-5993C399A22F.html
- [MCH3] CoreAXI4Interconnect.
  https://microchip.com/en-us/products/fpgas-and-plds/ip-core-tools/coreaxi4interconnect

**AMD / Xilinx**
- [AMD1] AXI Protocol Checker LogiCORE IP Product Guide (PG101).
  https://docs.amd.com/r/en-US/pg101-axi-protocol-checker/Product-Specification
- [AMD2] AXI Verification IP Product Guide (PG267), *READY Generation*.
  https://docs.amd.com/r/en-US/pg267-axi-vip/READY-Generation
- [AMD3] AXI4-Stream Verification IP Product Guide (PG277).
  https://docs.amd.com/r/en-US/pg277-axi4stream-vip

**Open source**
- [YOS1] YosysHQ SymbiYosys documentation, *Formal extensions to Verilog*.
  https://yosyshq.readthedocs.io/projects/sby/en/latest/verilog.html
- [YOS2] YosysHQ SymbiYosys, *SystemVerilog, VHDL, SVA* (Verific front end).
  https://yosyshq.readthedocs.io/projects/sby/en/latest/verific.html
- [GHDL1] GHDL Yosys plugin. https://github.com/ghdl/ghdl-yosys-plugin
- [ZIP1] ZipCPU `wb2axip`: formal properties (`bench/formal/faxil_slave.v`, `faxis_slave.v`,
  `faxi_slave.v` and others) and README section *Formal Verification*.
  https://github.com/ZipCPU/wb2axip
- [ZIP2] ZipCPU, *Formally verifying an AXI-lite interconnect* (use of `F_OPT_ASYNC_RESET`) and *Building
  a custom yet functional AXI-lite slave*.
  https://zipcpu.com/formal/2020/10/17/friday.html
  https://zipcpu.com/blog/2019/01/12/demoaxilite.html
- [OSS1] cocotb. https://www.cocotb.org
- [OSS2] `cocotbext-axi`. https://github.com/alexforencich/cocotbext-axi
- [OSS3] OSVVM AXI4 verification components. https://github.com/OSVVM/AXI4
- [OSS4] UVVM. https://github.com/UVVM/UVVM

**Other**
- [ACC1] Accellera, SystemRDL 2.0 Register Description Language.
  https://www.accellera.org/downloads/standards/systemrdl
- [IEEE1] IEEE Std 1800.2-2020, Universal Verification Methodology (UVM) Language Reference Manual
  (register layer and built-in register test sequences).
  https://standards.ieee.org/standard/1800_2-2020.html
