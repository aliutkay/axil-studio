; uart_selftest.s - autonomous loopback self-test of axiluart_phy, run by cmd_seq (no PC needed)
;
; The sequencer tests one or two axiluart_phy blocks on its own bus and leaves the result in its
; D-mem; the PC (or nothing at all) only reads it afterwards. Fits the 512-instruction I-mem.
;
; Wiring (set UA / UB and CTRL_A / CTRL_B below):
;   one UART   UB = UA. TX wired to RX (a jumper, or the A-Y / B-Z pairs of an RS-422/485
;              4-wire transceiver); or an RS-485 2-wire transceiver with CTRL 0xCE (echo):
;              then no wire at all, the transceiver hears its own bus.
;   two UARTs  UA sends, UB receives: A's TX to B's RX (one 2-wire bus, or one pair of a 4-wire link).
;              Adds the parity- and frame-error injection tests (different formats on each side).
;   2-wire + 2-wire  each UART has its own RS-485 2-wire transceiver, both on one bus (A-A, B-B):
;              CTRL_A 0x41 (sender: DE high, TX on, RX off), CTRL_B 0x80 (receiver: DE low, RX on),
;              SWAP 1: after A -> B every test runs again B -> A. The receiver's PHY_CTRL is written
;              before the sender's, so the two drivers never fight.
;
; What is tested, at every baud rate of the table:
;   DATA    all 40 formats (5..8 data bits x N/E/O/M/S parity x 1/2 stop), NBYTES pseudo-random
;           bytes each: data, per-byte parity / frame flags, sticky flags afterwards
;   BURST   a full TX FIFO (depth - 1 bytes) sent gapless (TX_EN held, then released) and received completely
;   TXHOLD  TX_EN = 0 keeps the queued bytes (nothing on the line, TX FIFO full)
;   TXRST   TXREG bit 12 empties the TX FIFO without sending
;   BREAK   TXREG bit 9 holds the line low: receiver sees BREAK, releases it, recovers
;   OVFL    more bytes than the RX FIFO holds: sticky OVFL, RX reset clears FIFO and flag
;   RXEN    RX_EN = 0 ignores the line, RX_EN = 1 receives again
;   POLAR   TX_INV + RX_INV together: data still correct
;   HALF    (one UART) half duplex: own bytes suppressed; with ECHO: received
;   DRIVE   PHY_STATUS.DRIVING while a byte goes out, low again when idle
;   DEPIN   (HAS_DE) DE_MODE high / low drive PHY_STATUS.DE
;   PERR    (two UARTs) A sends 8E1, B expects 8O1: every byte flagged, sticky PERR, W1C clears it
;   FERR    (two UARTs) A sends 8N1 0x00, B expects 5N1: frame error, sticky FERR
; once per run: CAPS (HAS_TX on A, HAS_RX on B) and REG (SETUP / PHY_TIMING write-read, invalid
; PHY_CTRL rejected with CFG_ERR, CFG_ERR write-one-to-clear) on each UART.
; The registers of both UARTs are restored at the end.
;
; Result in D-mem (Debug Bridge, D-mem window; SEQ base + 0x400 + 4 x index):
;   D[0] STATE   0 running, 1 PASSED, 2 FAILED          D[8]  test running now (id below)
;   D[1] checks passed   D[2] checks failed   D[3] skipped     D[9]  completed passes
;   D[4] first failure: test id, D[5] its SETUP, D[6] expected, D[7] got
;   D[16+id] failures of each test   D[11] direction running, D[32] direction of the first failure
;   (0 A -> B, 1 B -> A)
;   ids: 1 CAPS 2 REG 3 DATA 4 TXHOLD 5 BURST 6 TXRST 7 BREAK 8 OVFL 9 RXEN 10 POLAR 11 HALF
;        12 DRIVE 13 DEPIN 14 PERR 15 FERR
; The program ends with END (STATUS.DONE) and IRQ. PASSES = 0 repeats forever (soak test):
; D[9] counts the passes, D[1..7] add up.

.equ UA         0x0005_0000     ; transmitting UART (as the sequencer sees it)
.equ UB         0x0005_1000     ; receiving UART (= UA for one UART)
.equ CTRL_A     0xC0            ; PHY_CTRL of A: TTL / RS-232 (0xC1 RS-422, 0xC2 RS-485 4-wire, 0xCE 2-wire echo, 0x41 2-wire sender)
.equ CTRL_B     0xC0            ; PHY_CTRL of B (= CTRL_A for one UART)
.equ TIMING     0               ; PHY_TIMING of both: DE lead [15:0] / tail [31:16] in ACLK cycles
.equ CLK_HZ     50_000_000      ; ACLK
.equ BAUD1      9600            ; baud rates (0 = unused)
.equ BAUD2      38400
.equ BAUD3      115200
.equ BAUD4      460800
.equ BAUD5      921600
.equ NBYTES     16              ; bytes per format
.equ PASSES     1               ; 0 = forever
.equ SWAP       0               ; 1: then again with the roles swapped (B sends, A receives)

; axiluart_phy
.equ SETUP      0x00
.equ FIFO       0x04
.equ RXREG      0x08
.equ TXREG      0x0C
.equ PHYC       0x10
.equ PHYT       0x14
.equ PHYS       0x18
.equ NOFLOW     0x4000_0000
.equ APPLY      0x8000_0000

; D-mem
.equ STATE      0
.equ PASSN      1
.equ FAILN      2
.equ SKIPN      3
.equ F_TEST     4
.equ F_SETUP    5
.equ F_EXP      6
.equ F_GOT      7
.equ CUR        8
.equ LOOPS      9
.equ CAPA       10
.equ DIR        11              ; direction running: 0 A -> B, 1 B -> A
.equ RXD        12              ; RX FIFO depth of B
.equ TXD        13              ; TX FIFO places of A (depth - 1)
.equ FRAME      14              ; cycles of one frame at this baud (12 bits + margin)
.equ RXTMO      15              ; receive timeout (cycles)
.equ TFAIL      16              ; D[16..31]
.equ F_DIR      32              ; direction of the first failure
.equ VD         41              ; loop variables
.equ VS         42
.equ VP         43
.equ SAVE       48              ; D[48..53] SETUP / PHY_CTRL / PHY_TIMING of A, then of B

; registers: R1 got, R2 expected, R3 R6 scratch, R4 PHY_CTRL bits to clear, R5 bits to set,
; R7 deadline, R8 UART A, R9 UART B, R10 SETUP, R11 data mask, R12 divisor, R13 LFSR,
; R14 inner counter, R15 outer counter / scratch

        LDI   R8, UA
        LDI   R9, UB
        LDI   R13, 0xACE1
        LDI   R3, 0
        LDI   R15, 64           ; clear D[0..63]
clr:    SUB   R15, 1
        STD   D[0+R15], R3
        BR    NZ, clr
        RD    D[SAVE+0], [R8+SETUP]
        RD    D[SAVE+1], [R8+PHYC]
        RD    D[SAVE+2], [R8+PHYT]
        RD    D[SAVE+3], [R9+SETUP]
        RD    D[SAVE+4], [R9+PHYC]
        RD    D[SAVE+5], [R9+PHYT]

pass_lp: LDI  R3, 0
        STD   D[CUR], R3
        CALL  t_caps
        CALL  t_reg
        LDI   R3, TIMING
        WR    [R8+PHYT], R3
        WR    [R9+PHYT], R3
        LDI   R1, BAUD1
        CALL  dobaud
        LDI   R1, BAUD2
        CALL  dobaud
        LDI   R1, BAUD3
        CALL  dobaud
        LDI   R1, BAUD4
        CALL  dobaud
        LDI   R1, BAUD5
        CALL  dobaud
        CMP   R0, SWAP          ; SWAP: the same again in the other direction
        BR    Z, pass_nx
        MOV   R3, R8
        MOV   R8, R9
        MOV   R9, R3
        LDD   R3, D[DIR]
        XOR   R3, 1
        STD   D[DIR], R3        ; (STD keeps the flags of XOR)
        BR    NZ, pass_lp       ; B -> A done after the second swap (R8 / R9 back)
pass_nx: LDD  R3, D[LOOPS]
        ADD   R3, 1
        STD   D[LOOPS], R3
        CMP   R3, PASSES        ; PASSES = 0 never matches: forever
        BR    NZ, pass_lp
        LDD   R3, D[SAVE+3]     ; restore B, then A
        WR    [R9+SETUP], R3
        LDD   R3, D[SAVE+5]
        WR    [R9+PHYT], R3
        LDD   R3, D[SAVE+4]
        OR    R3, APPLY
        WR    [R9+PHYC], R3
        LDD   R3, D[SAVE+0]
        WR    [R8+SETUP], R3
        LDD   R3, D[SAVE+2]
        WR    [R8+PHYT], R3
        LDD   R3, D[SAVE+1]
        OR    R3, APPLY
        WR    [R8+PHYC], R3
        LDD   R1, D[FAILN]
        LDI   R3, 1             ; STATE 1 passed / 2 failed
        CMP   R1, 0
        BR    Z, fin
        LDI   R3, 2
fin:    STD   D[STATE], R3
        IRQ
        END

; ---- one baud rate (R1, 0 = unused): DATA, then the other tests in 8N1
dobaud: CMP   R1, 0
        BR    Z, db_x
        LDI   R3, 2             ; test ids start again at DATA
        STD   D[CUR], R3
        CALL  baudprep
        CALL  t_data
        LDI   R10, NOFLOW
        OR    R10, R12
        LDI   R11, 0xFF
        CALL  t_burst
        CALL  t_txrst
        CALL  t_break
        CALL  t_ovfl
        CALL  t_rxen
        CALL  t_polar
        CALL  t_half
        CALL  t_drive
        CALL  t_err
db_x:   RET

; ---- CAPS: A can send, B can receive; the FIFO depths
t_caps: CALL  nid
        RD    R1, [R8+PHYS]
        AND   R1, 0x1F
        STD   D[CAPA], R1
        AND   R1, 1             ; HAS_TX
        LDI   R2, 1
        CALL  check
        RD    R1, [R9+PHYS]
        AND   R1, 2             ; HAS_RX
        LDI   R2, 2
        CALL  check
        RD    R1, [R9+FIFO]     ; RX depth = 1 << FIFO[15:12]
        SHR   R1, 12
        AND   R1, 15
        CALL  pow2
        STD   D[RXD], R3
        RD    R1, [R8+FIFO]     ; TX FIFO places = (1 << FIFO[31:28]) - 1
        SHR   R1, 28
        CALL  pow2
        SUB   R3, 1
        STD   D[TXD], R3
        RET

pow2:   LDI   R3, 1             ; R3 = 1 << R1
pw_l:   CMP   R1, 0
        BR    Z, pw_x
        SHL   R3, 1
        SUB   R1, 1
        JMP   pw_l
pw_x:   RET

; ---- REG: register access on A, then on B (R15 = the UART)
t_reg:  CALL  nid
        MOV   R15, R8
        CALL  reg1
        CMP   R9, R8
        BR    Z, rg_x
        MOV   R15, R9
        CALL  reg1
rg_x:   RET

reg1:   LDI   R2, 0x40AB_CDEF   ; SETUP keeps NOFLOW set (no flow-control pins)
        LDI   R3, 0x00AB_CDEF
        WR    [R15+SETUP], R3
        RD    R1, [R15+SETUP]
        CALL  check
        LDI   R2, 0x1234_5678
        WR    [R15+PHYT], R2
        RD    R1, [R15+PHYT]
        CALL  check
        RD    R2, [R15+PHYC]    ; DE_MODE 3 is never valid: rejected, CFG_ERR
        MOV   R3, R2
        OR    R3, 0x8000_0003
        WR    [R15+PHYC], R3
        RD    R1, [R15+PHYC]
        CALL  check
        RD    R1, [R15+PHYS]
        AND   R1, 0x1000
        LDI   R2, 0x1000
        CALL  check
        LDI   R3, 0x1000        ; write one to clear
        WR    [R15+PHYS], R3
        RD    R1, [R15+PHYS]
        LDI   R2, 0x1000
        JMP  nobit

; ---- per baud rate: divisor (CLK_HZ + baud / 2) / baud, frame time and receive timeout
baudprep: MOV R2, R1            ; baud
        SHR   R1, 1
        ADD   R1, CLK_HZ
        LDI   R12, 0            ; quotient
        LDI   R6, 0             ; remainder
        LDI   R15, 32
dv_l:   SHL   R6, 1
        MOV   R3, R1
        AND   R3, 0x8000_0000
        BR    Z, dv_0
        OR    R6, 1
dv_0:   SHL   R1, 1
        SHL   R12, 1
        CMP   R6, R2
        BR    LO, dv_n
        SUB   R6, R2
        OR    R12, 1
dv_n:   LOOP  R15, dv_l
        MOV   R3, R12           ; frame: 12 bits + 64 cycles
        SHL   R3, 2
        MOV   R6, R3
        SHL   R6, 1
        ADD   R3, R6
        ADD   R3, 64
        STD   D[FRAME], R3
        SHL   R3, 2             ; timeout: 4 frames + 4096
        ADD   R3, 4096
        STD   D[RXTMO], R3
        RET

; ---- DATA: every format at this baud rate
t_data: CALL  nid
        LDI   R3, 0
        STD   D[VD], R3
td_d:   LDI   R3, 0
        STD   D[VS], R3
td_s:   LDI   R3, 3             ; parity 3 (none), 4 odd, 5 even, 6 space, 7 mark
        STD   D[VP], R3
td_p:   LDD   R10, D[VD]        ; SETUP = div | data << 28 | stop << 27 | parity << 24 | NOFLOW
        SHL   R10, 1
        LDD   R3, D[VS]
        OR    R10, R3
        SHL   R10, 3
        LDD   R3, D[VP]
        OR    R10, R3
        SHL   R10, 24
        OR    R10, R12
        OR    R10, NOFLOW
        LDI   R11, 0xFF
        LDD   R3, D[VD]
        SHR   R11, R3
        CALL  config
        LDI   R14, NBYTES
td_b:   CALL  rand
        MOV   R2, R1
        WR    [R8+TXREG], R2
        CALL  rx
        AND   R1, 0x61FF        ; data, empty, this byte's parity / frame error
        CALL  check
        LOOP  R14, td_b
        CALL  sticky
        LDD   R3, D[VP]
        ADD   R3, 1
        STD   D[VP], R3
        CMP   R3, 8
        BR    LO, td_p
        LDD   R3, D[VS]
        ADD   R3, 1
        STD   D[VS], R3
        CMP   R3, 2
        BR    LO, td_s
        LDD   R3, D[VD]
        ADD   R3, 1
        STD   D[VD], R3
        CMP   R3, 4
        BR    LO, td_d
        RET

; ---- BURST and TXHOLD: fill the TX FIFO with TX_EN = 0, check that nothing leaves, release
t_burst:CALL  nid
        CALL  config
        LDI   R4, 0x40          ; TX_EN off
        LDI   R5, 0
        CALL  phy
        LDD   R14, D[TXD]
        LDI   R13, 0xBEEF       ; known pattern
tb_w:   CALL  rand
        WR    [R8+TXREG], R1
        LOOP  R14, tb_w
        LDI   R3, 2
        CALL  frames
        RD    R1, [R8+FIFO]     ; TX FIFO full: free = 0
        SHR   R1, 18
        AND   R1, 0x3FF
        LDI   R2, 0
        CALL  check
        CALL  empty             ; nothing on the line
        CALL  nid
        CALL  phy0              ; release: gapless burst
        LDD   R14, D[TXD]
        LDI   R13, 0xBEEF
tb_r:   CALL  rand
        MOV   R2, R1
        CALL  rx
        AND   R1, 0x61FF
        CALL  check
        LOOP  R14, tb_r
        JMP   sticky

; ---- TXRST: TXREG bit 12 empties the TX FIFO; nothing is sent
t_txrst:CALL  nid
        LDI   R4, 0x40
        LDI   R5, 0
        CALL  phy
        LDI   R3, 0x55
        WR    [R8+TXREG], R3
        WR    [R8+TXREG], R3
        LDI   R3, 0x1000
        WR    [R8+TXREG], R3
        RD    R1, [R8+FIFO]     ; TX FIFO empty: all places free
        SHR   R1, 18
        AND   R1, 0x3FF
        LDD   R2, D[TXD]
        CALL  check
        CALL  phy0
        LDI   R3, 2
        CALL  frames
        JMP   empty

; ---- BREAK: line held low -> BREAK; released -> no BREAK, a byte gets through
t_break:CALL  nid
        LDI   R3, 0x200
        WR    [R8+TXREG], R3
        CALL  frames3
        RD    R1, [R9+RXREG]
        AND   R1, 0x800
        LDI   R2, 0x800
        CALL  check
        LDI   R3, 0x1000        ; TX reset ends the break
        WR    [R8+TXREG], R3
        CALL  frames3
        RD    R1, [R9+RXREG]
        AND   R1, 0x800
        LDI   R2, 0
        CALL  check
        CALL  rxreset
        LDI   R2, 0x5A
        JMP   one

; ---- OVFL: RX FIFO depth + 3 bytes without reading
t_ovfl: CALL  nid
        CALL  rxreset
        LDD   R14, D[RXD]
        ADD   R14, 3
to_w:   WR    [R8+TXREG], R14
        LDI   R3, 1
        CALL  frames
        LOOP  R14, to_w
        LDI   R3, 2
        CALL  frames
        RD    R1, [R9+RXREG]
        AND   R1, 0x1000
        LDI   R2, 0x1000
        CALL  check
        CALL  rxreset           ; clears FIFO and flag
        RD    R1, [R9+RXREG]
        AND   R1, 0x1100
        LDI   R2, 0x100
        CALL  check
        RD    R1, [R9+FIFO]     ; RX fill 0
        SHR   R1, 2
        LDI   R2, 0x3FF
        JMP  nobit

; ---- RXEN: B ignores the line with RX_EN = 0
t_rxen: CALL  nid
        LDI   R4, 0x80
        LDI   R5, 0
        CALL  phy
        LDI   R3, 0x3C
        WR    [R8+TXREG], R3
        CALL  frames3
        CALL  empty
        CALL  phy0
        CALL  rxreset
        LDI   R2, 0x33
        JMP   one

; ---- POLAR: both ends inverted
t_polar:CALL  nid
        LDI   R4, 0
        LDI   R5, 0x30
        CALL  phy
        CALL  rxreset
        LDI   R2, 0xC5
        CALL  one
        LDI   R2, 0x01
        CALL  one
        CALL  phy0
        JMP   rxreset

; ---- HALF: one UART only; own transmission suppressed, with ECHO received
t_half: CALL  nid
        CMP   R8, R9
        BR    NZ, skip
        LDI   R4, 0x8
        LDI   R5, 0x4           ; HALF, no ECHO
        CALL  phy
        CALL  rxreset
        LDI   R3, 0x69
        WR    [R8+TXREG], R3
        CALL  frames3
        CALL  empty
        LDI   R4, 0
        LDI   R5, 0xC           ; HALF + ECHO
        CALL  phy
        LDI   R2, 0x96
        CALL  one
        JMP   phy0

; ---- DRIVE / DEPIN: PHY_STATUS while sending; DE_MODE high / low
t_drive:CALL  nid
        LDI   R3, 0x7E
        WR    [R8+TXREG], R3
        RD    R1, [R8+PHYS]
        AND   R1, 0x100
        LDI   R2, 0x100
        CALL  check
        LDI   R3, 2
        CALL  frames
        RD    R1, [R8+PHYS]
        AND   R1, 0x100
        LDI   R2, 0
        CALL  check
        CALL  rxreset
        CALL  nid
        LDD   R3, D[CAPA]
        AND   R3, 4             ; HAS_DE
        BR    Z, skip
        LDI   R4, 3
        LDI   R5, 1             ; DE_MODE high
        CALL  phy
        RD    R1, [R8+PHYS]
        AND   R1, 0x200
        LDI   R2, 0x200
        CALL  check
        LDI   R5, 0             ; DE_MODE low
        CALL  phy
        RD    R1, [R8+PHYS]
        AND   R1, 0x200
        LDI   R2, 0
        CALL  check
        JMP   phy0

; ---- PERR / FERR: two UARTs with different formats
t_err:  CALL  nid
        CMP   R8, R9
        BR    Z, te_skip
        MOV   R3, R10           ; A 8E1, B 8O1
        OR    R3, 0x0500_0000
        WR    [R8+SETUP], R3
        MOV   R3, R10
        OR    R3, 0x0400_0000
        WR    [R9+SETUP], R3
        CALL  frames3
        LDI   R2, 0x20A5        ; the byte, flagged
        CALL  one
        RD    R1, [R9+RXREG]    ; sticky PERR
        AND   R1, 0x200
        LDI   R2, 0x200
        CALL  check
        LDI   R3, 0x200         ; W1C
        WR    [R9+RXREG], R3
        RD    R1, [R9+RXREG]
        AND   R1, 0x200
        LDI   R2, 0
        CALL  check
        CALL  nid
        WR    [R8+SETUP], R10   ; A 8N1, B 5N1
        MOV   R3, R10
        OR    R3, 0x3000_0000
        WR    [R9+SETUP], R3
        CALL  frames3
        LDI   R3, 0
        WR    [R8+TXREG], R3
        CALL  frames3
        RD    R1, [R9+RXREG]    ; sticky FERR
        LDI   R2, 0x400
        JMP   bit
te_skip: CALL skip
        CALL  nid
        JMP   skip

; ---- helpers -----------------------------------------------------------------------------
; config: SETUP (R10) on B and A, normal PHY_CTRL, RX reset and resync
config: WR    [R9+SETUP], R10
        WR    [R8+SETUP], R10
        CALL  phy0
rxreset: LDI  R3, 0x1600        ; RX reset, clear PERR / FERR
        WR    [R9+RXREG], R3
        JMP   frames3

; phy: PHY_CTRL = (CTRL_x & ~R4) | R5, applied now, B first; phy0: the normal value
phy0:   LDI   R4, 0
        LDI   R5, 0
phy:    MOV   R6, R4
        XOR   R6, 0xFFFF_FFFF
        LDI   R3, CTRL_B
        AND   R3, R6
        OR    R3, R5
        OR    R3, APPLY
        WR    [R9+PHYC], R3
        LDI   R3, CTRL_A
        AND   R3, R6
        OR    R3, R5
        OR    R3, APPLY
        WR    [R8+PHYC], R3
        RET

; frames: wait R3 frame times
frames3: LDI  R3, 3
frames: LDD   R6, D[FRAME]
fr_l:   WAIT  R6
        LOOP  R3, fr_l
        RET

; rx: R1 = the next RXREG word of B, or an empty one after the timeout
rx:     TMR   R7
        LDD   R6, D[RXTMO]
        ADD   R7, R6
rx_l:   RD    R1, [R9+RXREG]
        MOV   R3, R1
        AND   R3, 0x100
        BR    Z, rx_x
        TMR   R3
        SUB   R3, R7
        BR    MI, rx_l
rx_x:   RET

; one: send R2 (8 data bits) and check it arrives (R2 bit 13: expected with a parity error)
one:    WR    [R8+TXREG], R2
        CALL  rx
        AND   R1, 0x61FF
        JMP   check

; empty: B received nothing
empty:  RD    R1, [R9+RXREG]
        LDI   R2, 0x100
        JMP   bit

; sticky: no PERR / FERR / OVFL / BREAK left on B
sticky: RD    R1, [R9+RXREG]
        AND   R1, 0x1F00
        LDI   R2, 0x100
        JMP   check

; rand: next 16-bit Galois LFSR value in R13; R1 = its low byte & R11
rand:   MOV   R3, R13
        AND   R3, 1
        SHR   R13, 1
        CMP   R3, 0
        BR    Z, rd_x
        XOR   R13, 0xB400
rd_x:   MOV   R1, R13
        AND   R1, R11
        RET

; bit: R1 has the bits R2 set; nobit: R1 has none of them
nobit:  AND   R1, R2
        LDI   R2, 0
        JMP   check
bit:    AND   R1, R2

; check: R1 = R2 passes; else count the failure and keep the first one
check:  CMP   R1, R2
        BR    NZ, fail
        LDD   R3, D[PASSN]
        ADD   R3, 1
        STD   D[PASSN], R3
        RET
fail:   LDD   R3, D[FAILN]
        ADD   R3, 1
        STD   D[FAILN], R3
        LDD   R6, D[CUR]
        LDD   R3, D[TFAIL+R6]
        ADD   R3, 1
        STD   D[TFAIL+R6], R3
        LDD   R3, D[F_TEST]
        CMP   R3, 0
        BR    NZ, fl_x
        STD   D[F_TEST], R6
        LDD   R3, D[DIR]
        STD   D[F_DIR], R3
        STD   D[F_SETUP], R10
        STD   D[F_EXP], R2
        STD   D[F_GOT], R1
fl_x:   RET

nid:    LDD   R3, D[CUR]         ; next test id
        ADD   R3, 1
        STD   D[CUR], R3
        RET

skip:   LDD   R3, D[SKIPN]
        ADD   R3, 1
        STD   D[SKIPN], R3
        RET
