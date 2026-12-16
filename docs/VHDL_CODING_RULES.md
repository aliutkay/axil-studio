# VHDL-93 Coding Rules

| | |
|---|---|
| Scope | Synthesisable VHDL-93 RTL for AXIL Studio IPs, Studio blocks, and generated HDL (`ROADMAP_VHDL.md`, Section 2). |
| Standards | [`RESET_STANDARD.md`](RESET_STANDARD.md) (RST-01..RST-24), [`AXI_VERIFICATION_STANDARD.md`](AXI_VERIFICATION_STANDARD.md) (AXV-01..AXV-26). |
| Reference template | [`RESET_TEMPLATES.md`](RESET_TEMPLATES.md) (T2) and [`reset_templates/reset_bridge.vhd`](reset_templates/reset_bridge.vhd). |
| Audience | Designers and AI agents writing, translating, or reviewing VHDL RTL in this repository. |
| Keywords | **MUST**, **MUST NOT**, and **SHOULD** carry their usual normative meaning. |
| Verification | `ghdl -a --std=93 -Wall`, static checks (V4), reset-refactor equivalence (V3), and AXI formal checks (V5) in [`ROADMAP_VHDL.md`](ROADMAP_VHDL.md), Section 3. |

---

## 1. Summary

Every rule below implements [`ROADMAP_VHDL.md`](ROADMAP_VHDL.md) Section 2 and traces directly to the reset standard, the AXI verification standard, or project portability requirements.

| Topic | Rule summary | Implements |
|---|---|---|
| Language | Strict VHDL-93 (`ghdl -a --std=93 -Wall` clean); no VHDL-2008 features; ASCII only, including comments. | `ROADMAP_VHDL.md` §2; `RESET_TEMPLATES.md` T2 |
| Reset | Control registers use `process (clk, rst_n)` with active-low async assert / sync deassert; reset branch tests only `rst_n`; compile-time constant reset values; all-or-none reset per process; soft reset is synchronous. | RST-01, RST-02, RST-04, RST-08, RST-12, RST-13, RST-14, RST-15, RST-21 |
| Initial values | No `:=` initial value on any synthesised signal; `constant` declarations and `generic` defaults may use `:=`. | RST-07; `ROADMAP_VHDL.md` §2 |
| What is reset | Control path and pin-driving registers: async reset. AXI `*VALID` outputs: low during reset, not raised on the release edge. Datapath registers and RAM/FIFO arrays: not reset. | RST-09, RST-10, RST-11, RST-12, RST-19, RST-20, RST-21, RST-22; AXV-05, AXV-19 |
| Generics | `integer` / `natural` / `positive` with `range` for counts and widths; `boolean` for options; `std_logic_vector` for values up to 32 bits. | RST-03, RST-08; AXV-25; `ROADMAP_VHDL.md` §0.4, §2 |
| Names | Entity, generic, and port names match the Verilog original; internal active-low resets use `*_n`. | RST-21; `ROADMAP_VHDL.md` §2 |
| Attributes | Quartus (`altera_attribute`) and Synplify Pro (`syn_preserve`) attributes side by side, only on reset bridges and synchronizers. | RST-24; `RESET_TEMPLATES.md` T2, T6 |
| Formal code | ZipCPU `` `ifdef FORMAL `` blocks are not translated; Verilog originals stay the reference, and VHDL AXI blocks are proven via GHDL-Yosys + `wb2axip`. | AXV-17; `AXI_VERIFICATION_STANDARD.md` §4.2; `ROADMAP_VHDL.md` §2, §3 V5 |

---

## 2. Rules

### 2.1 Language (VHDL-93, ASCII only)

- **Strict VHDL-93:** Every `.vhd` file **MUST** analyse cleanly with `ghdl -a --std=93 -Wall` with zero errors and zero warnings (`ROADMAP_VHDL.md` §2, §3 V4).
- **No VHDL-2008 constructs:** Do **NOT** use VHDL-2008 features, including:
  - `process (all)` — list every read signal explicitly in the sensitivity list;
  - reading `out` ports inside the architecture — drive an internal `signal` and assign it to the `out` port concurrently, as [`reset_bridge.vhd`](reset_templates/reset_bridge.vhd) does (`rst_n <= dreg(DEPTH-2);`);
  - conditional or selected signal assignments inside a `process` — use `if` / `case` inside processes and concurrent `when ... else` / `with ... select` outside processes;
  - `?:`-style or VHDL-2008 matching operators (`?=`, `??`, etc.).
- **7-bit ASCII only:** Every `.vhd` file, including all comments, **MUST** contain 7-bit ASCII characters only. Strict VHDL-93 rejects characters outside ISO-8859-1 even in comments (`RESET_TEMPLATES.md` T2; `ROADMAP_VHDL.md` §2).

### 2.2 Reset structure and process style

- **Asynchronous assert, synchronous deassert, active-low (RST-01, RST-21):** Control registers reset asynchronously when the active-low reset is `'0'` and leave reset synchronously on `rising_edge(clk)`. Active-low polarity matches AMBA AXI `ARESETn` and Microchip `ALn` (`RESET_STANDARD.md` Purpose & RST-21).
- **Bridge placement per clock domain (RST-02):** Each clock domain has its own reset bridge (or vendor reset IP) at the system level (`ROADMAP_VHDL.md` §1, Principle 4). An IP with a single clock domain contains no internal reset bridge; an IP with a second internal clock domain instantiates a reset bridge (`reset_bridge.vhd`) for that domain only.
- **Standard control-process template (RST-12, RST-13):** Control registers **MUST** follow the pattern below, using `process (clk, rst_n)` and `if rst_n = '0' then ... elsif rising_edge(clk) then ... end if;`:
  - **Single condition in the reset branch (RST-13, RST-04):** The `if rst_n = '0' then` branch **MUST** test only the single reset signal. Do **NOT** combine `rst_n` with another signal or generic in the asynchronous branch; generic-dependent reset behaviour (such as `OPT_LOWPOWER`) belongs inside `elsif rising_edge(clk) then`.
  - **Compile-time constant reset values (RST-08):** Every value assigned in the `if rst_n = '0' then` branch **MUST** be a compile-time constant (literal, `constant`, or `generic`). Never assign a signal value as an asynchronous reset value.
  - **All-or-none per process (RST-12):** In a single `process`, either **every** register assigned in the clocked branch is reset in the `if rst_n = '0'` branch, or **none** is. Unreset registers **MUST** go into a separate clock-only `process (clk)`.
- **Synchronous soft reset and priority (RST-14, RST-15, RST-04):** Soft resets (software reset bits, FIFO flushes, protocol clear commands) **MUST** be synchronous inside `elsif rising_edge(clk) then` and **MUST NOT** be gated onto the asynchronous reset input (`RST-04`, `RST-14`). Where a register also has a clock enable, place soft reset inside or outside the enable according to the required priority, matching hardware flip-flop priority `clrn > ena > sclr` (`RST-15`).

```vhdl
-- Control path: async reset on every register in this process (RST-01, RST-09, RST-12, RST-13)
ctrl_proc : process (clk, rst_n)
begin
    if rst_n = '0' then
        state_r     <= ST_IDLE;
        valid_r     <= '0';
        cfg_r       <= C_CFG_RESET;  -- compile-time constant or generic (RST-08)
    elsif rising_edge(clk) then
        if soft_clr = '1' then       -- soft reset is synchronous (RST-14)
            state_r <= ST_IDLE;
            valid_r <= '0';
        elsif en = '1' then
            state_r <= next_state;
            valid_r <= next_valid;
            cfg_r   <= next_cfg;
        end if;
    end if;
end process ctrl_proc;

-- Pure datapath: separate process with clock only, no reset (RST-11, RST-12)
data_proc : process (clk)
begin
    if rising_edge(clk) then
        if data_en = '1' then
            pipe_data_r <= data_in;
        end if;
    end if;
end process data_proc;
```

### 2.3 Initial values

- **No `:=` initial value on synthesised signals (RST-07):** Synthesisable `signal` declarations **MUST NOT** carry `:=` initial values. Control-path registers get their known values from asynchronous reset. Microchip flash flip-flops power up in an undefined state, Intel advises against relying on power-up values, and omitting `:=` makes a missing reset visible as `'U'` / `'X'` in 4-state simulation (`RST-07`).
- **Constants and generics:** `constant` declarations and `generic` defaults may use `:=` (`ROADMAP_VHDL.md` §2).
- **Simulation / formal guards:** Initial values are excluded from synthesisable RTL; in `ROADMAP_VHDL.md` §2 and §3 (V4), static checks enforce no `:=` on signals across `.vhd` RTL files.

```vhdl
-- Allowed: generic defaults and constant declarations use :=
constant C_ZERO_WORD : std_logic_vector(31 downto 0) := (others => '0');

-- Required: synthesised signals have NO := initial value (RST-07)
signal valid_r : std_logic;
signal count_r : std_logic_vector(7 downto 0);
```

### 2.4 What is reset and what is not

| Signal / register category | Reset requirement | Rules |
|---|---|---|
| Control path (FSMs, `VALID` / `READY`, counters, FIFO pointers and fill counters, interrupt / status flags, configuration registers) | **MUST** be reset asynchronously. | RST-09, RST-01 |
| Registers driving device pins (e.g., UART `TX`, `DE`, `/RE`, `RTS`) | **MUST** be reset asynchronously to their safe idle level. (Pre-configuration pin state relies on board pull resistors.) | RST-19, RST-09, RST-20 |
| AXI `*VALID` outputs (`ARVALID`, `AWVALID`, `WVALID`, `BVALID`, `RVALID`, `TVALID`) | **MUST** be driven low (`'0'`) while `ARESETn` is low, and **MUST NOT** rise on the same rising `ACLK` edge that releases `ARESETn` (earliest is a rising `ACLK` edge after `ARESETn` is high). Mid-operation reset must return the block cleanly. | RST-21, AXV-05, AXV-19 |
| RAM / FIFO arrays (memory contents) | **MUST NOT** be reset. | RST-10 |
| Pure datapath registers and RAM output registers | **SHOULD NOT** be reset (counts as **MUST NOT** on Hyperflex families); place in a separate clock-only `process (clk)`. | RST-11, RST-12, RST-22 |

### 2.5 Generics

- **Counts and widths:** Use `integer`, `natural`, or `positive` with an explicit `range` constraint (`ROADMAP_VHDL.md` §2).
- **Boolean options:** Use `boolean` (`ROADMAP_VHDL.md` §2).
- **Values that can reach 32 bits:** Use `std_logic_vector` for address masks, base/slave addresses, and 32-bit register reset words (`ROADMAP_VHDL.md` §0.4, §2). VHDL `integer` is a 32-bit signed range and overflows on unsigned 32-bit values such as `x"FFFFF000"`.
- **Elaboration-time range checks:** Put a `range` on numeric generics so illegal parameter values fail at elaboration, as [`reset_bridge.vhd`](reset_templates/reset_bridge.vhd) enforces `DEPTH >= 2` for `RST-03`:
  `DEPTH : integer range 2 to integer'high := 3`.
- **Reset constants and parameter matrix:** Generics used as reset values satisfy `RST-08` (compile-time constant), and every supported generic combination remains subject to parameter-matrix verification (`AXV-25`, `ROADMAP_VHDL.md` §3 V2).

```vhdl
entity example_ip is
    generic (
        LGFLEN        : integer range 2 to 10 := 4;
        HAS_FLOW      : boolean := true;
        INITIAL_SETUP : std_logic_vector(31 downto 0) := x"0000001B"
    );
```

### 2.6 Names

- **Preserve Verilog identifiers:** Entity, generic, and port names **MUST** stay identical to the Verilog original (`ROADMAP_VHDL.md` §2) so register maps, constraints, `_pk` wrappers, and documentation continue to match without translation layers.
- **Active-low reset naming:** Standard AXI reset ports keep their AXI name (`S_AXI_ARESETN`, `M_AXI_ARESETN`), and internal active-low resets use `*_n` naming (`RST-21`).

### 2.7 Synthesis attributes

- **Scope restriction (RST-24):** Preservation and synchronizer attributes **MUST** be placed **ONLY** on reset bridges and real CDC synchronizers. Applying preservation design-wide breaks memory and DSP inference (`RST-24`).
- **Side-by-side tool attributes (RST-24):** Every bridge or synchronizer carries the Quartus (`altera_attribute`) and Synplify Pro (`syn_preserve`) attributes side by side on the same registers, matching [`reset_bridge.vhd`](reset_templates/reset_bridge.vhd) (`RESET_TEMPLATES.md` T2, T6). Each synthesis tool reads its own attribute; Quartus also accepts `syn_preserve` as a synonym of `preserve`.
- **Quartus synchronizer identification (RST-24):** Apply `SYNCHRONIZER_IDENTIFICATION FORCED` only to the first flip-flop of the chain (`din_s1`), or `FORCED IF ASYNCHRONOUS` to the chain's flip-flops; `FORCED` is never applied design-wide (`RST-24`, `RESET_TEMPLATES.md` T1, T2, T6).

The exact VHDL-93 attribute declarations and specifications from [`reset_templates/reset_bridge.vhd`](reset_templates/reset_bridge.vhd):

```vhdl
    -- Quartus: keep the registers, do not merge them, mark the first one as a synchronizer (RST-24).
    attribute altera_attribute : string;
    attribute altera_attribute of din_s1 : signal is
        "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name SYNCHRONIZER_IDENTIFICATION FORCED; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";
    attribute altera_attribute of dreg : signal is
        "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; -name DONT_MERGE_REGISTER ON; -name PRESERVE_REGISTER ON";

    -- Synplify Pro (Libero): keep the registers and do not retime them (RST-24).
    -- Each tool reads its own attribute; Quartus also accepts syn_preserve as a synonym of preserve.
    attribute syn_preserve : boolean;
    attribute syn_preserve of din_s1 : signal is true;
    attribute syn_preserve of dreg   : signal is true;
```

### 2.8 Formal code

- **Do not translate `` `ifdef FORMAL `` blocks:** ZipCPU `` `ifdef FORMAL `` blocks inside Verilog RTL are **NOT** translated into VHDL; the Verilog originals remain the reference for them (`ROADMAP_VHDL.md` §2).
- **Formal verification of VHDL AXI blocks (AXV-17):** VHDL designs are still formally checked against the `wb2axip` property sets (`faxil_slave`, `faxil_master`, `faxil_register`, `faxis_slave`, `faxis_master`). Read the VHDL design into Yosys via the GHDL Yosys plugin, bind the Verilog property modules in a Verilog wrapper with `F_OPT_ASYNC_RESET = 1`, `F_OPT_INITIAL = 0`, and `async2sync`, and run SymbiYosys (`AXI_VERIFICATION_STANDARD.md` §4.2, [`AXI_VERIFICATION_TEMPLATES.md`](AXI_VERIFICATION_TEMPLATES.md) F1–F4, `ROADMAP_VHDL.md` §3 V5).

---

## 3. Exceptions and verification

- **Exceptions:** If any rule in Section 2 cannot be met (for example, third-party IP used unmodified, a device primitive requiring synchronous reset, or a family-specific exception), record the rule ID, reason, scope, and risk mitigation in the code and change description per [`RESET_STANDARD.md`](RESET_STANDARD.md) Section 6 and [`AXI_VERIFICATION_STANDARD.md`](AXI_VERIFICATION_STANDARD.md) Section 7.
- **How these rules are checked (`ROADMAP_VHDL.md` §3):**
  - **V4 (Static check):** `ghdl -a --std=93 -Wall` passes with no warnings; static scan confirms no `:=` on synthesised signals (`RST-07`) and reset branches test only `rst_n` (`RST-13`).
  - **V3 (Reset equivalence):** Miter between 1:1 VHDL and reset-refactored VHDL starting from an arbitrary state catches forgotten resets on control registers (`RST-07`, `RST-09`).
  - **V5 (AXI formal):** `wb2axip` properties with `F_OPT_ASYNC_RESET = 1`, `F_OPT_INITIAL = 0`, and `async2sync` verify protocol and reset rules (`AXV-05`, `AXV-17`, `AXV-19`, `AXV-25`).
