// Instantiation template for ext_regs_pk
ext_regs_pk u_ext_regs_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_en           (),  // output
    .o_ctrl_mode         (),  // output [3:0]
    .o_xrw_req           (),  // output
    .o_xrw_req_is_wr     (),  // output
    .o_xrw_wr_data       (),  // output [31:0]
    .o_xrw_wr_biten      (),  // output [31:0]
    .i_xrw_rd_ack        (),  // input
    .i_xrw_rd_data       (),  // input [31:0]
    .i_xrw_wr_ack        (),  // input
    .o_xro_req           (),  // output
    .o_xro_req_is_wr     (),  // output
    .i_xro_rd_ack        (),  // input
    .i_xro_rd_data       (),  // input [31:0]
    .i_stat_lvl          (),  // input [7:0]
    .i_stat_clr          (),  // input
    .o_kick_go           (),  // output
    .o_kick_wr           (),  // output
    .o_last_v            (),  // output [31:0]
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
