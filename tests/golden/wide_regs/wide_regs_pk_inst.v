// Instantiation template for wide_regs_pk
wide_regs_pk u_wide_regs_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_en           (),  // output
    .i_ctrl_st           (),  // input [7:0]
    .o_plain_low         (),  // output [11:0]
    .o_plain_mid         (),  // output [15:0]
    .o_plain_hi          (),  // output [7:0]
    .o_wbuf_a            (),  // output [19:0]
    .o_wbuf_b            (),  // output [35:0]
    .o_big_x             (),  // output [39:0]
    .i_big_sample        (),  // input [47:0]
    .o_big_y             (),  // output [31:0]
    .i_stamp_t           (),  // input [63:0]
    .o_last_v            (),  // output [31:0]
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
