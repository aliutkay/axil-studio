// AXIL Studio (hdl/v2005): `localparam` written as `parameter` (same values) for Verilog-2001 /
// 2005 tools. Do not override the former localparams.
////////////////////////////////////////////////////////////////////////////////
// Module      : hbauto
// Description : Autonomous burst-read and periodic multi-address scan engine
//               inserted between hbpack and hbexecaxi.
//
//               Backward compatible with standard ZipCPU hexbus commands:
//                 A<addr>      set address (bit0=0 auto-inc, bit0=1 fixed)
//                 W<data>      single 32-bit write
//                 R            single 32-bit read (payload 0 or 1)
//                 R<count>     burst read of <count> words (uses current inc)
//                 S0           stop burst/periodic scan and clear scan list
//                 S1           append last A<addr> to periodic scan list
//                 S<period>    start periodic scan every <period> clock cycles
//                              (period >= 2; if list is empty, scans last addr)
//
//               Any incoming command from the host immediately stops an active
//               burst or periodic scan. Response backpressure (i_int_busy,
//               i_idl_busy) prevents TX pipeline overflow at any baud rate.
////////////////////////////////////////////////////////////////////////////////
`default_nettype none

module hbauto #(
    parameter integer MAX_SCAN = 16,
    parameter integer SCAN_AW  = 4,
    // Internal constants (Verilog-2001/2005: parameter instead of localparam)
    parameter [1:0] CMD_RD      = 2'b00,
    parameter [1:0] CMD_WR      = 2'b01,
    parameter [1:0] CMD_ADDR    = 2'b10,
    parameter [1:0] CMD_SPECIAL = 2'b11,
    parameter [4:0] RSP_ERR_PFX = 5'b11001
) (
    input  wire        i_clk,
    input  wire        i_reset,

    // Incoming 34-bit command stream from hbpack
    input  wire        i_cmd_stb,
    input  wire [33:0] i_cmd_word,

    // Outgoing 34-bit command stream to hbexecaxi
    output reg         o_cmd_stb,
    output reg  [33:0] o_cmd_word,
    input  wire        i_exec_busy,

    // Response monitor & backpressure from hbexecaxi / hbints / hbidle
    input  wire        i_rsp_stb,
    input  wire [33:0] i_rsp_word,
    input  wire        i_int_busy,
    input  wire        i_idl_busy
);

    wire [1:0]  in_op    = i_cmd_word[33:32];
    wire        rsp_err  = i_rsp_stb && (i_rsp_word[33:29] == RSP_ERR_PFX);

    // Track last host-specified word address (for S1 scan-list entries)
    reg  [29:0] last_addr;

    // Periodic scan table & state
    reg  [29:0]        scan_mem [0:MAX_SCAN-1];
    reg  [SCAN_AW:0]   scan_len;
    reg  [SCAN_AW-1:0] scan_idx;
    reg                scan_active;
    reg                scan_in_sweep;
    reg                scan_need_rd;
    reg                scan_addr_loaded;
    reg  [31:0]        period_val;
    reg  [31:0]        period_cnt;

    // Contiguous/fixed burst read remaining beat count
    reg  [23:0]        rd_rem;
    reg                rd_first;

    // 1-entry buffer for an incoming host command arriving while exec is busy
    reg                pend_stb;
    reg  [33:0]        pend_word;

    wire [SCAN_AW:0]   next_idx = {1'b0, scan_idx} + {{SCAN_AW{1'b0}}, 1'b1};
    wire               rd_ready = !o_cmd_stb && !i_exec_busy && !i_rsp_stb && !i_int_busy;
    wire               ar_ready = rd_ready && !i_idl_busy;

    initial begin
        o_cmd_stb        = 1'b0;
        o_cmd_word       = 34'd0;
        last_addr        = 30'd0;
        scan_len         = {(SCAN_AW+1){1'b0}};
        scan_idx         = {SCAN_AW{1'b0}};
        scan_active      = 1'b0;
        scan_in_sweep    = 1'b0;
        scan_need_rd     = 1'b0;
        scan_addr_loaded = 1'b0;
        period_val       = 32'd0;
        period_cnt       = 32'd0;
        rd_rem           = 24'd0;
        rd_first         = 1'b0;
        pend_stb         = 1'b0;
        pend_word        = 34'd0;
    end

    always @(posedge i_clk) begin
        if (i_reset) begin
            o_cmd_stb        <= 1'b0;
            o_cmd_word       <= 34'd0;
            last_addr        <= 30'd0;
            scan_len         <= {(SCAN_AW+1){1'b0}};
            scan_idx         <= {SCAN_AW{1'b0}};
            scan_active      <= 1'b0;
            scan_in_sweep    <= 1'b0;
            scan_need_rd     <= 1'b0;
            scan_addr_loaded <= 1'b0;
            period_val       <= 32'd0;
            period_cnt       <= 32'd0;
            rd_rem           <= 24'd0;
            rd_first         <= 1'b0;
            pend_stb         <= 1'b0;
            pend_word        <= 34'd0;
        end else begin
            // Default: single-cycle output strobe
            o_cmd_stb <= 1'b0;

            // Abort autonomous reads on AXI bus error (SLVERR / DECERR)
            if (rsp_err) begin
                rd_rem           <= 24'd0;
                rd_first         <= 1'b0;
                scan_active      <= 1'b0;
                scan_in_sweep    <= 1'b0;
                scan_need_rd     <= 1'b0;
                scan_addr_loaded <= 1'b0;
            end

            // Periodic timer tick (runs while scan_active and not interrupted)
            if (scan_active && !i_cmd_stb && !rsp_err) begin
                if (period_cnt != 32'd0) begin
                    period_cnt <= period_cnt - 32'd1;
                end else if (!scan_in_sweep) begin
                    period_cnt    <= period_val - 32'd1;
                    scan_in_sweep <= 1'b1;
                    scan_idx      <= {SCAN_AW{1'b0}};
                    scan_need_rd  <= 1'b0;
                end
            end

            if (i_cmd_stb) begin
                // Any new host command immediately stops burst & periodic scan
                rd_rem           <= 24'd0;
                rd_first         <= 1'b0;
                scan_active      <= 1'b0;
                scan_in_sweep    <= 1'b0;
                scan_need_rd     <= 1'b0;
                scan_addr_loaded <= 1'b0;

                if (in_op == CMD_SPECIAL) begin
                    if (i_cmd_word[31:0] == 32'd0) begin
                        // S0: stop and clear scan list
                        scan_len <= {(SCAN_AW+1){1'b0}};
                    end else if (i_cmd_word[31:0] == 32'd1) begin
                        // S1: append last_addr to scan list
                        if (scan_len < MAX_SCAN) begin
                            scan_mem[scan_len[SCAN_AW-1:0]] <= last_addr;
                            scan_len <= scan_len + {{SCAN_AW{1'b0}}, 1'b1};
                        end
                    end else begin
                        // S<period>: start periodic scan (period >= 2 clocks)
                        if (scan_len == {(SCAN_AW+1){1'b0}}) begin
                            scan_mem[0] <= last_addr;
                            scan_len    <= {{SCAN_AW{1'b0}}, 1'b1};
                        end
                        period_val    <= i_cmd_word[31:0];
                        period_cnt    <= i_cmd_word[31:0] - 32'd1;
                        scan_active   <= 1'b1;
                        scan_in_sweep <= 1'b1;
                        scan_idx      <= {SCAN_AW{1'b0}};
                    end
                end else if ((in_op == CMD_RD) && (i_cmd_word[23:0] > 24'd1)) begin
                    // Burst read R<count>: emit all beats with backpressure
                    rd_rem   <= i_cmd_word[23:0];
                    rd_first <= 1'b1;
                end else begin
                    // Track address for S1 (absolute or relative)
                    if (in_op == CMD_ADDR) begin
                        if (!i_cmd_word[1])
                            last_addr <= i_cmd_word[31:2];
                        else
                            last_addr <= last_addr + i_cmd_word[31:2];
                    end

                    // Forward normal A / W / single-R to hbexecaxi (buffer if busy)
                    if (!o_cmd_stb && !i_exec_busy && !pend_stb) begin
                        o_cmd_stb  <= 1'b1;
                        o_cmd_word <= (in_op == CMD_RD) ? {CMD_RD, 32'd0} : i_cmd_word;
                    end else begin
                        pend_stb  <= 1'b1;
                        pend_word <= (in_op == CMD_RD) ? {CMD_RD, 32'd0} : i_cmd_word;
                    end
                end
            end else if (pend_stb) begin
                if (!o_cmd_stb && !i_exec_busy) begin
                    o_cmd_stb  <= 1'b1;
                    o_cmd_word <= pend_word;
                    pend_stb   <= 1'b0;
                end
            end else if ((rd_rem != 24'd0) && !rsp_err) begin
                if (rd_first ? ar_ready : rd_ready) begin
                    o_cmd_stb  <= 1'b1;
                    o_cmd_word <= {CMD_RD, 32'd0};
                    rd_rem     <= rd_rem - 24'd1;
                    rd_first   <= 1'b0;
                end
            end else if (scan_active && scan_in_sweep && !rsp_err) begin
                if (!scan_need_rd) begin
                    if ((scan_len == {{SCAN_AW{1'b0}}, 1'b1}) && scan_addr_loaded) begin
                        // Single-address periodic: skip A echo after first beat
                        if (rd_ready) begin
                            o_cmd_stb     <= 1'b1;
                            o_cmd_word    <= {CMD_RD, 32'd0};
                            scan_in_sweep <= 1'b0;
                        end
                    end else if (!o_cmd_stb && !i_exec_busy) begin
                        // Load next scan address (bit0=1 -> no auto-increment)
                        o_cmd_stb        <= 1'b1;
                        o_cmd_word       <= {CMD_ADDR, scan_mem[scan_idx], 2'b01};
                        scan_need_rd     <= 1'b1;
                        scan_addr_loaded <= 1'b1;
                    end
                end else if (ar_ready) begin
                    o_cmd_stb    <= 1'b1;
                    o_cmd_word   <= {CMD_RD, 32'd0};
                    scan_need_rd <= 1'b0;
                    if (next_idx >= scan_len) begin
                        scan_idx      <= {SCAN_AW{1'b0}};
                        scan_in_sweep <= 1'b0;
                    end else begin
                        scan_idx <= scan_idx + {{(SCAN_AW-1){1'b0}}, 1'b1};
                    end
                end
            end
        end
    end

endmodule

`default_nettype wire
