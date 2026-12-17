////////////////////////////////////////////////////////////////////////////////
//
// Filename:	ips/axilgpio/core/axilgpio_core.v
//
// Project:	AXIL Studio, roadmap step 3.3b (GPIO pilot of D9: the bus side of an IP is generated)
//
// Purpose:	The core of the GPIO IP. The registers (LOAD and its SET / CLEAR / TOGGLE aliases,
//		INDATA, CHANGED, MASK, ACTIVE) live in the AXI4-Lite wrapper AXIL Studio generates from
//		the register map (core/gpio_regspec.py, axilgen); the core keeps what is not a
//		register:
//		- the two-clock synchronizer of the inputs (i_gpio -> o_pins: INDATA and the edge
//		  input of the CHANGED flags, as ZipCPU's axilgpio.v q_gpio / qq_gpio);
//		- ACTIVE = MASK & CHANGED (o_active, read through the wrapper);
//		- the interrupt pin, registered one clock after the wrapper's o_irq (axilgpio.v r_int).
//		The outputs (o_gpio) come straight from the wrapper's LOAD.GPIO.
//
//		Written in Verilog for now: the wrapper is Verilog until axilgen emits VHDL (step 3.3),
//		and one language keeps the pair simulable with Icarus. Its reset follows the wrapper's
//		(synchronous, as axilgpio.v); the VHDL core comes with step 3.3 in the new reset style.
//
////////////////////////////////////////////////////////////////////////////////
//
`default_nettype none
module	axilgpio_core #(
		parameter	NIN = 5		// number of input bits, > 0 (with NIN = 0 there is no core)
	) (
		input	wire			i_clk,
		input	wire			i_reset,	// synchronous, active high
		input	wire	[NIN-1:0]	i_gpio,		// input pins (asynchronous)
		output	wire	[NIN-1:0]	o_pins,		// synchronized inputs: INDATA.PINS, CHANGED.TGL
		input	wire	[NIN-1:0]	i_changed,	// CHANGED.TGL flag values (wrapper, hw = rw)
		input	wire	[NIN-1:0]	i_mask,		// MASK.EN (wrapper)
		output	wire	[NIN-1:0]	o_active,	// ACTIVE.ACT = MASK & CHANGED
		input	wire			i_irq,		// wrapper's o_irq: any enabled CHANGED flag
		output	wire			o_int		// interrupt pin
	);

	reg	[NIN-1:0]	q_gpio, qq_gpio;
	reg			r_int;

	// Two-clock synchronizer
	initial	{ qq_gpio, q_gpio } = 0;
	always @(posedge i_clk)
	if (i_reset)
		{ qq_gpio, q_gpio } <= 0;
	else
		{ qq_gpio, q_gpio } <= { q_gpio, i_gpio };

	assign	o_pins = qq_gpio;

	assign	o_active = i_mask & i_changed;

	// Interrupt pin, one clock after the flags (as axilgpio.v)
	initial	r_int = 0;
	always @(posedge i_clk)
	if (i_reset)
		r_int <= 0;
	else
		r_int <= i_irq;

	assign	o_int = r_int;

endmodule
`default_nettype wire
