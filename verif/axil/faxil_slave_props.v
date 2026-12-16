////////////////////////////////////////////////////////////////////////////////
// faxil_slave_props: AXI4-Lite subordinate property set (AXIL Studio, written for this project)
//
// The design under test is the subordinate (slave). Manager inputs are assumed to follow the
// protocol; the subordinate outputs are asserted. Rules of docs/AXI_VERIFICATION_STANDARD.md:
//   AXV-01 transfer on VALID && READY           (the counters below count only handshakes)
//   AXV-03 VALID held until the handshake        (B, R asserted; AW, W, AR assumed)
//   AXV-04 payload stable until the handshake    (B, R asserted; AW, W, AR assumed)
//   AXV-05 VALIDs low during reset and the clock after it
//   AXV-06 bounded waiting (F_MAXWAIT, 0 = off; see the counters for what is counted)
//   AXV-07 AW and W may come in any order        (nothing assumed about their order)
//   AXV-08 B only after both the AW and the W handshake of that write
//   AXV-09 R only after the AR handshake
//   AXV-10 reads and writes independent          (nothing assumed between them)
//   AXV-11 AXI4-Lite: RESP OKAY when F_OPT_OKAY_ONLY, no other signals
// AXV-02 (VALID must not depend on READY) is a property of combinational paths; it is left to
// the design review (all VALIDs of the generated slaves are registers).
//
// The property set also keeps the address / data of the transfers accepted but not yet answered,
// oldest first (depth F_DEPTH), so a functional check can compare the design's internal
// "write commit" / "read commit" with the transfers on the bus:
//   f_aw_head / f_w_head / f_ar_head : oldest accepted AW address / W data+strobe / AR address
//   f_aw_next / f_w_next / f_ar_next : the one after it
//   f_aw_cnt / f_w_cnt / f_ar_cnt     : accepted transfers not answered yet
// A transfer leaves its queue with its response (B for AW and W, R for AR).
//
// Reset: S_AXI_ARESETN is synchronous, active low; the design is assumed in reset in the first
// clock (F_OPT_INITIAL = 0 in wb2axip terms: no initial value of the design is relied upon).
////////////////////////////////////////////////////////////////////////////////
`default_nettype none

module faxil_slave_props #(
	parameter integer AW = 32,           // address width
	parameter integer DW = 32,           // data width
	parameter integer F_DEPTH = 4,       // queue depth (outstanding transfers per channel), >= 2
	parameter integer F_LGDEPTH = 3,     // >= clog2(F_DEPTH+1)
	parameter integer F_MAXWAIT = 8,     // 0 = no waiting bound
	parameter [0:0]   F_OPT_OKAY_ONLY = 1'b1
) (
	input wire		 clk, resetn,
	input wire		 AWVALID, AWREADY, input wire [AW-1:0] AWADDR, input wire [2:0] AWPROT,
	input wire		 WVALID, WREADY, input wire [DW-1:0] WDATA, input wire [DW/8-1:0] WSTRB,
	input wire		 BVALID, BREADY, input wire [1:0] BRESP,
	input wire		 ARVALID, ARREADY, input wire [AW-1:0] ARADDR, input wire [2:0] ARPROT,
	input wire		 RVALID, RREADY, input wire [DW-1:0] RDATA, input wire [1:0] RRESP,
	output wire [AW-1:0]	 f_aw_head, f_aw_next,
	output wire [DW-1:0]	 f_w_head_data, f_w_next_data,
	output wire [DW/8-1:0]	 f_w_head_strb, f_w_next_strb,
	output wire [AW-1:0]	 f_ar_head, f_ar_next,
	output reg  [F_LGDEPTH-1:0] f_aw_cnt, f_w_cnt, f_ar_cnt
);
	reg	f_past_valid = 1'b0;
	always @(posedge clk) f_past_valid <= 1'b1;

	// ---------------------------------------------------------------- reset (AXV-05)
	always @(*) if (!f_past_valid) assume(!resetn);

	always @(posedge clk) if (f_past_valid && !$past(resetn)) begin
		assume(!AWVALID); assume(!WVALID); assume(!ARVALID);
		assert(!BVALID);  assert(!RVALID);
	end
	always @(*) if (!resetn) begin
		assume(!AWVALID); assume(!WVALID); assume(!ARVALID);
	end

	// ---------------------------------------------------------------- manager (assumed) AXV-03/04
	always @(posedge clk) if (f_past_valid && $past(resetn) && resetn) begin
		if ($past(AWVALID && !AWREADY))
			assume(AWVALID && $stable(AWADDR) && $stable(AWPROT));
		if ($past(WVALID && !WREADY))
			assume(WVALID && $stable(WDATA) && $stable(WSTRB));
		if ($past(ARVALID && !ARREADY))
			assume(ARVALID && $stable(ARADDR) && $stable(ARPROT));
	end

	// ---------------------------------------------------------------- subordinate (asserted) AXV-03/04
	always @(posedge clk) if (f_past_valid && $past(resetn) && resetn) begin
		if ($past(BVALID && !BREADY))
			assert(BVALID && $stable(BRESP));
		if ($past(RVALID && !RREADY))
			assert(RVALID && $stable(RDATA) && $stable(RRESP));
	end

	// AXV-11: the generated slaves never answer with an error
	always @(*) if (F_OPT_OKAY_ONLY) begin
		if (BVALID) assert(BRESP == 2'b00);
		if (RVALID) assert(RRESP == 2'b00);
	end

	// ---------------------------------------------------------------- queues of accepted transfers
	wire	aw_hs = AWVALID && AWREADY, w_hs = WVALID && WREADY, ar_hs = ARVALID && ARREADY;
	wire	b_hs = BVALID && BREADY, r_hs = RVALID && RREADY;

	reg	[AW-1:0]	aw_q [0:F_DEPTH-1];
	reg	[DW+DW/8-1:0]	w_q  [0:F_DEPTH-1];
	reg	[AW-1:0]	ar_q [0:F_DEPTH-1];
	integer	k;

	initial	begin f_aw_cnt = 0; f_w_cnt = 0; f_ar_cnt = 0; end
	always @(posedge clk)
	if (!resetn) begin
		f_aw_cnt <= 0; f_w_cnt <= 0; f_ar_cnt <= 0;
	end else begin
		f_aw_cnt <= f_aw_cnt + aw_hs - b_hs;
		f_w_cnt  <= f_w_cnt  + w_hs  - b_hs;
		f_ar_cnt <= f_ar_cnt + ar_hs - r_hs;
	end

	// shift out the head on a response, append at the current count (after the shift)
	always @(posedge clk) begin
		if (b_hs) for (k = 0; k < F_DEPTH-1; k = k + 1) begin
			aw_q[k] <= aw_q[k+1]; w_q[k] <= w_q[k+1];
		end
		if (aw_hs) aw_q[f_aw_cnt - b_hs] <= AWADDR;
		if (w_hs)  w_q[f_w_cnt - b_hs]   <= { WDATA, WSTRB };
		if (r_hs) for (k = 0; k < F_DEPTH-1; k = k + 1)
			ar_q[k] <= ar_q[k+1];
		if (ar_hs) ar_q[f_ar_cnt - r_hs] <= ARADDR;
	end
	assign	f_aw_head = aw_q[0];
	assign	{ f_w_head_data, f_w_head_strb } = w_q[0];
	assign	f_ar_head = ar_q[0];
	assign	f_aw_next = aw_q[1];
	assign	{ f_w_next_data, f_w_next_strb } = w_q[1];
	assign	f_ar_next = ar_q[1];

	// the queues never overflow; the design's own induction invariants bound the counts
	always @(*) if (resetn) begin
		assert(f_aw_cnt < F_DEPTH);
		assert(f_w_cnt  < F_DEPTH);
		assert(f_ar_cnt < F_DEPTH);
	end

	// AXV-08 / AXV-09: no response without its request
	always @(*) if (resetn) begin
		if (BVALID) assert(f_aw_cnt != 0 && f_w_cnt != 0);
		if (RVALID) assert(f_ar_cnt != 0);
	end

	// ---------------------------------------------------------------- AXV-06 bounded waiting
	// Counted only while the subordinate is the one waited on:
	//  - a write whose AW and W were both accepted and no B is shown
	//  - a read that was accepted and no R is shown
	//  - AW and W (or AR) both offered, not taken, and no response is waiting for the manager
	reg	[7:0]	f_bwait, f_rwait, f_wstall, f_rstall;
	initial	begin f_bwait = 0; f_rwait = 0; f_wstall = 0; f_rstall = 0; end
	always @(posedge clk) begin
		f_bwait  <= (resetn && f_aw_cnt != 0 && f_w_cnt != 0 && !BVALID) ? f_bwait + 1'b1 : 0;
		f_rwait  <= (resetn && f_ar_cnt != 0 && !RVALID) ? f_rwait + 1'b1 : 0;
		f_wstall <= (resetn && AWVALID && WVALID && !AWREADY && !WREADY && !BVALID
				&& f_aw_cnt == 0 && f_w_cnt == 0) ? f_wstall + 1'b1 : 0;
		f_rstall <= (resetn && ARVALID && !ARREADY && !RVALID && f_ar_cnt == 0)
				? f_rstall + 1'b1 : 0;
	end
	always @(*) if (F_MAXWAIT != 0) begin
		assert(f_bwait  <= F_MAXWAIT);
		assert(f_rwait  <= F_MAXWAIT);
		assert(f_wstall <= F_MAXWAIT);
		assert(f_rstall <= F_MAXWAIT);
	end

	// ---------------------------------------------------------------- cover
	always @(posedge clk) if (resetn) begin
		cover(b_hs);
		cover(r_hs);
		cover(b_hs && r_hs);
	end
endmodule
`default_nettype wire
