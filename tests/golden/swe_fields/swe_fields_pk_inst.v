// Instantiation template for swe_fields_pk
swe_fields_pk u_swe_fields_pk (
    .S_AXI_ACLK          (),  // input
    .S_AXI_ARESETN       (),  // input
    .o_ctrl_lock         (),  // output
    .o_ctrl_unlk         (),  // output
    .o_ctrl_mode         (),  // output [3:0]
    .o_ctrl_mode_swmod   (),  // output
    .o_ctrl_speed        (),  // output [7:0]
    .i_ctrl_speed_swwe   (),  // input
    .i_ctrl_key          (),  // input
    .o_ctrl_lim          (),  // output [3:0]
    .i_ctrl_lim_hwset    (),  // input
    .o_sto_s             (),  // output [3:0]
    .o_sto_t             (),  // output [3:0]
    .i_sto_t_swwel       (),  // input
    .o_sto_q             (),  // output [7:0]
    .i_sto_q_swwe        (),  // input
    .i_flags_f1          (),  // input [3:0]
    .i_flags_f1_swwe     (),  // input
    .o_flags_f1_swmod    (),  // output
    .i_flags_f0          (),  // input [1:0]
    .i_flags_f2          (),  // input [1:0]
    .SLAVE_AXI_REQ       (),  // input [110:0]
    .SLAVE_AXI_RSP       ()   // output [40:0]
);
