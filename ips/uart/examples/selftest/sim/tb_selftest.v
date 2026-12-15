// Testbench of uart_selftest.s: cmd_seq runs the self-test on two real axiluart_phy blocks
// (UART A at 0x0005_0000, UART B at 0x0005_1000) behind a small 1-to-2 address decoder.
// The program is loaded through the upstream port like the Debug Bridge does it, started with
// CTRL.RUN, and when STATUS.DONE is set the result words D[0..31] are printed as "D <i> <hex>".
//   WIRE 0: one UART, A's TX looped to A's RX (UB = UA in the program)
//   WIRE 1: two UARTs, A's TX to B's RX and B's TX to A's RX
//   WIRE 2: two UARTs, the line A -> B broken (B's RX idle high): the test must fail
//   WIRE 3: two UARTs, the line A -> B inverted: the test must fail
//   WIRE 4: two UARTs, each with an RS-485 2-wire transceiver, both on one bus (A-A, B-B): a
//           transceiver drives the bus only while its DE is high, reads it only while its /RE is
//           low; an undriven bus reads 1 (fail-safe bias)
//   WIRE 5: as WIRE 4, but B's transceiver cannot drive the bus: the direction B -> A must fail
`timescale 1ns/1ps
`default_nettype none
module tb_selftest;
    parameter MAXCYC  = 4000000;
    parameter PROG    = "uart_selftest.hex";
    parameter NPROG   = 1;
    parameter [31:0] SUM = 32'h0;
    parameter WIRE    = 0;

    reg clk = 0, rst_n = 0;
    always #5 clk = !clk;

    reg  [31:0] s_awaddr = 0, s_wdata = 0, s_araddr = 0;
    reg         s_awvalid = 0, s_wvalid = 0, s_bready = 0, s_arvalid = 0, s_rready = 0;
    wire        s_awready, s_wready, s_bvalid, s_arready, s_rvalid;
    wire [1:0]  s_bresp, s_rresp;
    wire [31:0] s_rdata;

    wire        m_awvalid, m_awready, m_wvalid, m_wready, m_bvalid, m_bready;
    wire        m_arvalid, m_arready, m_rvalid, m_rready;
    wire [31:0] m_awaddr, m_wdata, m_araddr, m_rdata;
    wire [2:0]  m_awprot, m_arprot;
    wire [3:0]  m_wstrb;
    wire [1:0]  m_bresp, m_rresp;
    wire [7:0]  ev_out;
    wire        irq;

    cmd_seq dut (
        .S_AXI_ACLK(clk), .S_AXI_ARESETN(rst_n),
        .S_AXI_AWVALID(s_awvalid), .S_AXI_AWREADY(s_awready), .S_AXI_AWADDR(s_awaddr),
        .S_AXI_AWPROT(3'b000), .S_AXI_WVALID(s_wvalid), .S_AXI_WREADY(s_wready),
        .S_AXI_WDATA(s_wdata), .S_AXI_WSTRB(4'hF), .S_AXI_BVALID(s_bvalid),
        .S_AXI_BREADY(s_bready), .S_AXI_BRESP(s_bresp), .S_AXI_ARVALID(s_arvalid),
        .S_AXI_ARREADY(s_arready), .S_AXI_ARADDR(s_araddr), .S_AXI_ARPROT(3'b000),
        .S_AXI_RVALID(s_rvalid), .S_AXI_RREADY(s_rready), .S_AXI_RDATA(s_rdata),
        .S_AXI_RRESP(s_rresp),
        .M_AXI_AWVALID(m_awvalid), .M_AXI_AWREADY(m_awready), .M_AXI_AWADDR(m_awaddr),
        .M_AXI_AWPROT(m_awprot), .M_AXI_WVALID(m_wvalid), .M_AXI_WREADY(m_wready),
        .M_AXI_WDATA(m_wdata), .M_AXI_WSTRB(m_wstrb), .M_AXI_BVALID(m_bvalid),
        .M_AXI_BREADY(m_bready), .M_AXI_BRESP(m_bresp), .M_AXI_ARVALID(m_arvalid),
        .M_AXI_ARREADY(m_arready), .M_AXI_ARADDR(m_araddr), .M_AXI_ARPROT(m_arprot),
        .M_AXI_RVALID(m_rvalid), .M_AXI_RREADY(m_rready), .M_AXI_RDATA(m_rdata),
        .M_AXI_RRESP(m_rresp),
        .i_sys_halt(1'b0), .i_sys_run(1'b0), .i_ev(8'd0), .o_ev(ev_out), .o_irq(irq)
    );

    // ---- 1-to-2 decoder on address bit 12 (one transfer per direction at a time)
    reg  wsel_q = 0, rsel_q = 0;
    wire wsel = m_awvalid ? m_awaddr[12] : wsel_q;
    wire rsel = m_arvalid ? m_araddr[12] : rsel_q;
    always @(posedge clk) begin
        if (m_awvalid) wsel_q <= m_awaddr[12];
        if (m_arvalid) rsel_q <= m_araddr[12];
    end
    wire [1:0] awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp0, bresp1, rresp0, rresp1;
    wire [31:0] rdata0, rdata1;
    assign m_awready = awready[wsel];
    assign m_wready  = wready[wsel];
    assign m_bvalid  = bvalid[wsel_q];
    assign m_bresp   = wsel_q ? bresp1 : bresp0;
    assign m_arready = arready[rsel];
    assign m_rvalid  = rvalid[rsel_q];
    assign m_rresp   = rsel_q ? rresp1 : rresp0;
    // an empty RXREG has undefined data bits in simulation (X): 0 here, as some value on the board,
    // so that the program's compares see a defined value
    wire [31:0] rd_raw = rsel_q ? rdata1 : rdata0;
    reg  [31:0] rd_clean;
    integer k;
    always @* for (k = 0; k < 32; k = k + 1) rd_clean[k] = (rd_raw[k] === 1'b1);
    assign m_rdata   = rd_clean;

    wire txd_a, txd_b, de_a, de_b, re_n_a, re_n_b;
    wire bus   = (de_a ? txd_a : 1'b1) & ((de_b && WIRE != 5) ? txd_b : 1'b1);
    wire rxd_a = (WIRE >= 4) ? (re_n_a ? 1'b1 : bus) : (WIRE == 0) ? txd_a : txd_b;
    wire rxd_b = (WIRE >= 4) ? (re_n_b ? 1'b1 : bus) :
                 (WIRE == 0) ? txd_b : (WIRE == 2) ? 1'b1 : (WIRE == 3) ? !txd_a : txd_a;
    integer edges_b = 0;
    always @(rxd_b) edges_b = edges_b + 1;
`ifdef TRACE
    integer ntr = 0;
    always @(posedge clk) begin
        if (m_wvalid && m_wready && ntr < 400) begin $display("T W %h %h", m_awaddr, m_wdata); ntr = ntr + 1; end
        if (m_rvalid && m_rready && ntr < 400) begin $display("T R %h", m_rdata); ntr = ntr + 1; end
    end
`endif
    initial begin #2000000; $display("WIRE %0d edges_b %0d", WIRE, edges_b); end

    axiluart_phy #(.INITIAL_SETUP(31'd434), .LGFLEN(4'd4), .DEF_CTRL(32'hC0), .DEF_TIMING(32'd0)) ua (
        .S_AXI_ACLK(clk), .S_AXI_ARESETN(rst_n),
        .S_AXI_AWVALID(m_awvalid && !wsel), .S_AXI_AWREADY(awready[0]), .S_AXI_AWADDR(m_awaddr[4:0]),
        .S_AXI_AWPROT(m_awprot), .S_AXI_WVALID(m_wvalid && !wsel), .S_AXI_WREADY(wready[0]),
        .S_AXI_WDATA(m_wdata), .S_AXI_WSTRB(m_wstrb), .S_AXI_BVALID(bvalid[0]),
        .S_AXI_BREADY(m_bready && !wsel_q), .S_AXI_BRESP(bresp0),
        .S_AXI_ARVALID(m_arvalid && !rsel), .S_AXI_ARREADY(arready[0]), .S_AXI_ARADDR(m_araddr[4:0]),
        .S_AXI_ARPROT(m_arprot), .S_AXI_RVALID(rvalid[0]), .S_AXI_RREADY(m_rready && !rsel_q),
        .S_AXI_RDATA(rdata0), .S_AXI_RRESP(rresp0),
        .o_txd(txd_a), .i_rxd(rxd_a), .o_de(de_a), .o_re_n(re_n_a), .o_rts_n(), .i_cts_n(1'b0),
        .o_uart_rx_int(), .o_uart_tx_int(), .o_uart_rxfifo_int(), .o_uart_txfifo_int());

    axiluart_phy #(.INITIAL_SETUP(31'd434), .LGFLEN(4'd4), .DEF_CTRL(32'hC0), .DEF_TIMING(32'd0)) ub (
        .S_AXI_ACLK(clk), .S_AXI_ARESETN(rst_n),
        .S_AXI_AWVALID(m_awvalid && wsel), .S_AXI_AWREADY(awready[1]), .S_AXI_AWADDR(m_awaddr[4:0]),
        .S_AXI_AWPROT(m_awprot), .S_AXI_WVALID(m_wvalid && wsel), .S_AXI_WREADY(wready[1]),
        .S_AXI_WDATA(m_wdata), .S_AXI_WSTRB(m_wstrb), .S_AXI_BVALID(bvalid[1]),
        .S_AXI_BREADY(m_bready && wsel_q), .S_AXI_BRESP(bresp1),
        .S_AXI_ARVALID(m_arvalid && rsel), .S_AXI_ARREADY(arready[1]), .S_AXI_ARADDR(m_araddr[4:0]),
        .S_AXI_ARPROT(m_arprot), .S_AXI_RVALID(rvalid[1]), .S_AXI_RREADY(m_rready && rsel_q),
        .S_AXI_RDATA(rdata1), .S_AXI_RRESP(rresp1),
        .o_txd(txd_b), .i_rxd(rxd_b), .o_de(de_b), .o_re_n(re_n_b), .o_rts_n(), .i_cts_n(1'b0),
        .o_uart_rx_int(), .o_uart_tx_int(), .o_uart_rxfifo_int(), .o_uart_txfifo_int());

    // ---- upstream master (the PC side)
    integer bus_errors = 0;
    task wr(input [31:0] addr, input [31:0] data);
        begin
            @(negedge clk);
            s_awaddr = addr; s_wdata = data; s_awvalid = 1; s_wvalid = 1;
            #1;
            while (!(s_awready && s_wready)) @(negedge clk);
            @(posedge clk); #1;
            s_awvalid = 0; s_wvalid = 0;
            @(negedge clk);
            s_bready = 1;
            while (!s_bvalid) @(negedge clk);
            if (s_bresp != 0) bus_errors = bus_errors + 1;
            @(posedge clk); #1;
            s_bready = 0;
        end
    endtask

    task rd(input [31:0] addr, output [31:0] data);
        begin
            @(negedge clk);
            s_araddr = addr; s_arvalid = 1;
            #1;
            while (!s_arready) @(negedge clk);
            @(posedge clk); #1;
            s_arvalid = 0;
            @(negedge clk);
            s_rready = 1;
            while (!s_rvalid) @(negedge clk);
            data = s_rdata;
            if (s_rresp != 0) bus_errors = bus_errors + 1;
            @(posedge clk); #1;
            s_rready = 0;
        end
    endtask

    localparam [31:0] SEQ = 32'h0000_0000;
    reg [63:0] pm [0:511];
    reg [31:0] v;
    integer i, cycle = 0, t0 = 0;
    always @(posedge clk) cycle <= cycle + 1;

    initial begin
        $readmemh(PROG, pm, 0, NPROG - 1);
        repeat (5) @(posedge clk);
        rst_n = 1;
        repeat (5) @(posedge clk);
        wr(SEQ + 16'h0008, 32'h2);
        wr(SEQ + 16'h0020, 0);
        for (i = 0; i < NPROG; i = i + 1) begin
            wr(SEQ + 16'h0024, pm[i][31:0]);
            wr(SEQ + 16'h0024, pm[i][63:32]);
        end
        rd(SEQ + 16'h0028, v);
        if (v != NPROG) begin $display("FAIL IMEM_CNT %0d", v); $finish; end
        rd(SEQ + 16'h002C, v);
        if (v != SUM) begin $display("FAIL IMEM_SUM %h", v); $finish; end
        wr(SEQ + 16'h0010, 0);
        t0 = cycle;
        wr(SEQ + 16'h0008, 32'h41);                 // ERR_HALT + RUN
        v = 0;
        while (!(v & 2) && !(v & 4) && cycle - t0 < MAXCYC) begin
            repeat (2000) @(posedge clk);
            rd(SEQ + 16'h000C, v);
        end
        $display("STATUS %h CYCLES %0d", v, cycle - t0);
        rd(SEQ + 16'h0014, v);
        $display("ERR_CODE %h", v);
        rd(SEQ + 16'h0018, v);
        $display("ERR_PC %0d", v);
        for (i = 0; i < 64; i = i + 1) begin
            rd(SEQ + 16'h0400 + 4 * i, v);
            $display("D %0d %h", i, v);
        end
        $display("BUSERR %0d", bus_errors);
        $finish;
    end
endmodule
