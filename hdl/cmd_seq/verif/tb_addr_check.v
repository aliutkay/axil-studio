// Address decoding of cmd_seq with ADDR_CHECK = 1 (what AXIL Studio generates): the whole
// address is looked at, so the block is safe behind a direct link with no interconnect.
//   own window   0x0302_0000 (SELF_HI 0x03, SELF_ID 0x02)
//   forwarded    0x0300_0000 - 0x0307_FFFF (FWD_MASK 0xFFF8_0000)
// Anything else must get DECERR from cmd_seq itself, without a downstream transfer.
`timescale 1ns/1ps
`default_nettype none
module tb_addr_check;
    parameter TB_IMEM_AW = 9, TB_DMEM_AW = 8, TB_PT_TIMEOUT = 32, TB_BUS_TIMEOUT = 400;
    parameter TB_MAXD = 2, TB_SLOW_LAT = 20, TB_SEED = 7;
    parameter [7:0] TB_SELF_ID = 8'h02, TB_SELF_HI = 8'h03;
    parameter TB_ADDR_CHECK = 1, TB_FWD_BASE = 32'h0300_0000, TB_FWD_MASK = 32'hFFF8_0000;

`include "tb_common.vh"

    integer errors = 0, checks = 0, n0;
    reg [31:0] v;
    reg [1:0]  r;

    task check(input [8*48-1:0] what, input [31:0] got, input [31:0] exp);
        begin
            checks = checks + 1;
            if (got !== exp) begin
                errors = errors + 1;
                $display("FAIL %0s: got 0x%08h, expected 0x%08h", what, got, exp);
            end
        end
    endtask

    initial begin
        @(negedge clk); rst_n = 0; tick(3); @(negedge clk); rst_n = 1; tick(2);
        axi_read(32'h0302_0000, v, r);  check("own ID OKAY", r, 0); check("own ID", v, 32'h5EC0_0200);
        n0 = slave.rd_count;
        axi_read(32'h0402_0000, v, r);  check("other [31:24] -> DECERR", r, 3);
        axi_read(32'h0008_0010, v, r);  check("outside window rd -> DECERR", r, 3);
        axi_write(32'h0402_0000, 0, r); check("other [31:24] wr -> DECERR", r, 3);
        axi_write(32'h0308_0000, 0, r); check("past window wr -> DECERR", r, 3);
        check("nothing forwarded", slave.rd_count + slave.wr_count, n0);
        axi_read(32'h0301_0010, v, r);  check("forwarded rd OKAY", r, 0);
        check("forwarded ARADDR", slave.last_araddr, 32'h0301_0010);
        axi_write(32'h0301_0014, 32'h1234_5678, r); check("forwarded wr OKAY", r, 0);
        check("forwarded AWADDR", slave.last_awaddr, 32'h0301_0014);
        if (errors == 0) $display("tb_addr_check PASSED (%0d checks)", checks);
        else             $display("tb_addr_check FAILED (%0d of %0d checks)", errors, checks);
        $finish;
    end
endmodule
