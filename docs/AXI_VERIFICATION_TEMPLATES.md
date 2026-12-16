# AXI Verification Templates

| | |
|---|---|
| Standard | [`AXI_VERIFICATION_STANDARD.md`](AXI_VERIFICATION_STANDARD.md). Each template names the AXV rules it supports. |
| Where the code comes from | ZipCPU `wb2axip`, Apache License 2.0, Copyright Gisselquist Technology, LLC, commit `2e8d3bc2d26ddc33d1881022a2a2b9d3f0c16b9b`. https://github.com/ZipCPU/wb2axip |
| Audience | Mainly AI agents that set up formal verification of AXI blocks; also verification engineers. |
| Status | The excerpts are copied verbatim and were **not run** while this document was written. Run them in your own flow before relying on them (`AXI_VERIFICATION_STANDARD.md`, Section 0, item 3). |

Every template marks two kinds of text separately:
- **Vendor code (verbatim):** copied from `wb2axip` without changing a line.
- **Application (this document):** guidance written for this standard. It is prose only; no code is
  invented.

---

## F1 — SymbiYosys job for an AXI4-Lite subordinate

Rules: AXV-17, AXV-25; Section 4.2 (prove + cover).

**Vendor code (verbatim)**, `bench/formal/easyaxil.sby`. Each task runs one parameter set
(skid buffer on / off, low-power mode on / off) either as a proof (`prf`) or as a cover run (`cvr`),
which is what AXV-25 asks for:

```ini
[tasks]
prfreg prf
cvrreg cvr
prfskd prf opt_skidbuffer
cvrskd cvr opt_skidbuffer
prfreglp prf                opt_lowpower
prfskdlp prf opt_skidbuffer opt_lowpower

[options]
prf: mode prove
prf: depth 3
cvr: mode cover
cvr: depth 40

[engines]
smtbmc

[script]
read -formal easyaxil.v
opt_skidbuffer: read -formal skidbuffer.v
read -formal faxil_register.v
read -formal faxil_slave.v
--pycode-begin--
cmd = "hierarchy -top easyaxil"
cmd += " -chparam OPT_SKIDBUFFER %d" % (1 if "opt_skidbuffer" in tags else 0)
cmd += " -chparam OPT_LOWPOWER %d" % (1 if "opt_lowpower" in tags else 0)
output(cmd);
--pycode-end--
prep -top easyaxil

[files]
../../rtl/easyaxil.v
opt_skidbuffer: ../../rtl/skidbuffer.v
faxil_slave.v
faxil_register.v
```

**Application (this document)** for a design that follows `RESET_STANDARD.md` (asynchronous assert,
synchronous deassert, no initial values):
- Add Yosys `async2sync` after `prep` so asynchronous flip-flops are modelled synchronously
  (Section 4.2 of the standard).
- Set `F_OPT_ASYNC_RESET = 1` and `F_OPT_INITIAL = 0` on the property instance (F2, F4).
- Keep one task per parameter set, and one cover task next to each proof task. The vendor file above
  has no cover task for the two low-power sets (`prfreglp`, `prfskdlp`); add them.
- `depth 3` is the depth that proves this small design. A design with deeper pipelines or longer
  counters needs a larger proof depth, or more induction invariants (F3), before induction closes.

## F2 — Binding the AXI4-Lite property set to the design

Rules: AXV-01..AXV-11, AXV-17.

**Vendor code (verbatim)**, from `rtl/easyaxil.v` (inside `` `ifdef FORMAL ``):

```verilog
	localparam	F_AXIL_LGDEPTH = 4;
	wire	[F_AXIL_LGDEPTH-1:0]	faxil_rd_outstanding,
					faxil_wr_outstanding,
					faxil_awr_outstanding;

	faxil_slave #(
		// {{{
		.C_AXI_DATA_WIDTH(C_AXI_DATA_WIDTH),
		.C_AXI_ADDR_WIDTH(C_AXI_ADDR_WIDTH),
		.F_LGDEPTH(F_AXIL_LGDEPTH),
		.F_AXI_MAXWAIT(3),
		.F_AXI_MAXDELAY(3),
		.F_AXI_MAXRSTALL(5),
		.F_OPT_COVER_BURST(4)
		// }}}
	) faxil(
		// {{{
		.i_clk(S_AXI_ACLK), .i_axi_reset_n(S_AXI_ARESETN),
		//
		.i_axi_awvalid(S_AXI_AWVALID),
		.i_axi_awready(S_AXI_AWREADY),
		.i_axi_awaddr( S_AXI_AWADDR),
		.i_axi_awprot( S_AXI_AWPROT),
		//
		.i_axi_wvalid(S_AXI_WVALID),
		.i_axi_wready(S_AXI_WREADY),
		.i_axi_wdata( S_AXI_WDATA),
		.i_axi_wstrb( S_AXI_WSTRB),
		//
		.i_axi_bvalid(S_AXI_BVALID),
		.i_axi_bready(S_AXI_BREADY),
		.i_axi_bresp( S_AXI_BRESP),
		//
		.i_axi_arvalid(S_AXI_ARVALID),
		.i_axi_arready(S_AXI_ARREADY),
		.i_axi_araddr( S_AXI_ARADDR),
		.i_axi_arprot( S_AXI_ARPROT),
		//
		.i_axi_rvalid(S_AXI_RVALID),
		.i_axi_rready(S_AXI_RREADY),
		.i_axi_rdata( S_AXI_RDATA),
		.i_axi_rresp( S_AXI_RRESP),
		//
		.f_axi_rd_outstanding(faxil_rd_outstanding),
		.f_axi_wr_outstanding(faxil_wr_outstanding),
		.f_axi_awr_outstanding(faxil_awr_outstanding)
		// }}}
		);
```

`F_AXI_MAXWAIT`, `F_AXI_MAXDELAY` and `F_AXI_MAXRSTALL` are the bounded-wait limits of AXV-06.

## F3 — Induction invariants

Rules: Section 4.2 (k-induction needs invariants that tie design state to the property counters).

**Vendor code (verbatim)**, from `rtl/easyaxil.v`. The outstanding counters of the property set are tied
to the design's own handshake state, for both parameter settings:

```verilog
	always @(*)
	if (OPT_SKIDBUFFER)
	begin
		assert(faxil_awr_outstanding== (S_AXI_BVALID ? 1:0)
			+(S_AXI_AWREADY ? 0:1));
		assert(faxil_wr_outstanding == (S_AXI_BVALID ? 1:0)
			+(S_AXI_WREADY ? 0:1));

		assert(faxil_rd_outstanding == (S_AXI_RVALID ? 1:0)
			+(S_AXI_ARREADY ? 0:1));
	end else begin
		assert(faxil_wr_outstanding == (S_AXI_BVALID ? 1:0));
		assert(faxil_awr_outstanding == faxil_wr_outstanding);

		assert(faxil_rd_outstanding == (S_AXI_RVALID ? 1:0));
	end
```

## F4 — Reset options of the property set

Rules: AXV-05, AXV-19; Section 4.2 (designs with asynchronous reset).

**Vendor code (verbatim)**, the reset-related parameters of `bench/formal/faxil_slave.v` with their
original comments:

```verilog
	// F_OPT_ASSUME_RESET, if set, will cause the design to *assume* the
	// existence of a correct reset, rather than asserting it.  It is
	// appropriate anytime the reset logic is outside of the circuit being
	// examined
	parameter [0:0]			F_OPT_ASSUME_RESET = 1'b1,
	parameter [0:0]			F_OPT_NO_RESET = 1'b1,
	//
	// F_OPT_ASYNC_RESET is for those designs that will reset the channels
	// using an asynchronous reset.  In these cases, the stability
	// properties only apply when the async reset is not asserted.
	// Likewise, when F_OPT_ASYNC_RESET is set, the reset assertions are
	// applied *on the same clock cycle*, in addition to one cycle later.
	parameter [0:0]			F_OPT_ASYNC_RESET = 1'b0,
```

```verilog
	parameter [0:0]			F_OPT_INITIAL = 1'b1,
```

**Application (this document):** for a design under `RESET_STANDARD.md`, override
`F_OPT_ASYNC_RESET` to `1` and `F_OPT_INITIAL` to `0` in the instance of F2. The defaults above assume
a synchronous reset and registers with initial values.

`F_OPT_NO_RESET` has no comment in the source; its effect is read from the code of `faxil_slave.v`:
- With `F_OPT_ASSUME_RESET = 1`, reset is assumed low on the first step in every case.
- With `F_OPT_NO_RESET = 1` (the default), nothing more is required of reset: once released it may
  return at any time and for any length.
- With `F_OPT_NO_RESET = 0`, a reset, once asserted, must stay low for at least 16 clocks; this is
  assumed if `F_OPT_ASSUME_RESET = 1` and asserted otherwise. The AXI specification sets no minimum
  reset length, so the default is kept.

---

## Not included, and why

| Topic | Reason |
|---|---|
| AXI4 (full) property binding | The public `faxi_slave.v` is a subset that its own header calls "not intended to be functional"; a template built on it would mislead (standard, Section 4.2). |
| AXI4-Stream binding | `faxis_slave.v` / `faxis_master.v` exist, but no example in the repository was reviewed for this document. |
| Arm SVA assertion library | Needs a commercial formal tool and comes under Arm's licence. |
