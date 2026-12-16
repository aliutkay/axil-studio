// Instantiation template for trig_bufs_pk
trig_bufs_pk u_trig_bufs_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_go           (),  // output
    .o_ctrl_latch        (),  // output
    .i_ctrl_snap         (),  // input
    .o_ctrl_mode         (),  // output [3:0]
    .o_cfg_a             (),  // output [15:0]
    .o_cfg_b             (),  // output [11:0]
    .i_cnt_n             (),  // input [31:0]
    .i_ts_t              (),  // input [63:0]
    .o_pair_x            (),  // output [39:0]
    .i_pair_y            (),  // input [15:0]
    .i_pair_wbuffer_trigger(),  // input
    .i_pair_rbuffer_trigger(),  // input
    .o_kick_k            (),  // output [7:0]
    .o_data_d            (),  // output [31:0]
    .o_mixd_z            (),  // output [63:0]
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
