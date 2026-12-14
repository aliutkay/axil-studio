; led_show_rg.s - a light show for 3 red + 3 green LEDs on axilgpio, run by cmd_seq
;
; Wiring (one row, side by side):   o_gpio:  0    1    2    3    4    5
;                                   LED:     R1   R2   R3   G1   G2   G3
;
; Software PWM: every LED has 16 brightness levels (0..15) at the same time (bit-plane modulation,
; edges placed exactly with WAITT). The effects only fill a frame buffer in D-mem; `frame` turns it
; into light.
;
; The playlist (163 steps, about 5 s at 100 MHz, then it starts again):
;   1  comet    a bright dot runs red -> green and back, with a fading tail      (2 x 10 steps)
;   2  duel     red and green breathe against each other: one rises, the other falls  (32 steps)
;   3  meet     red runs in from the left, green from the right, they meet and flash  (3 x 5 steps)
;   4  fill     the LEDs light up one by one R1 .. G3, then go out in the same order  (12 steps)
;   5  sparkle  random LEDs flash up and fade away                                    (36 steps)
;   6  flash    police strobe: red double flash, green double flash                   (3 x 16 steps)
;
; Live control from the PC while it runs (Debug Bridge, D-mem window, SNAP_EN = 0):
;   D[16] SPEED  frames per step (0 = the default 200 -> a step is 30 ms; smaller = faster)
;   D[17] MODE   0 = playlist, 1..6 = only that effect (checked between effects)
;   D[18] NOW    the effect running now (to read)
;
; Times are for a 100 MHz clock: U = 1000 cycles, a frame is 15 U = 150 us (6.7 kHz, no flicker).
; With another clock scale U, U2, U4, U8 (and DEF_SPEED for the step length).
; In your design: set LED_GPIO to the GPIO base as the sequencer sees it (GPIO_BASE in the
; Command sequencer window's Symbols). The GPIO LOAD register also drives o_gpio[31:6] to 0.

.equ LED_GPIO   0x0001_0000     ; axilgpio base (GPIO under the sequencer)
.equ LOAD       0x00            ; axilgpio LOAD: all outputs at once

.equ LAST       5               ; LEDs 0..5
.equ RED_LO     0               ; red LEDs: FB[0..2]
.equ RED_HI     2
.equ GRN_LO     3               ; green LEDs: FB[3..5]
.equ GRN_HI     5

.equ U          1000            ; time unit (cycles); the planes are U, 2U, 4U, 8U long
.equ U2         2000
.equ U4         4000
.equ U8         8000
.equ DEF_SPEED  200             ; frames per step when D[SPEED] = 0 (200 x 150 us = 30 ms)

.equ FB         0               ; D[0..5]: brightness 0..15 of LED 0..5
.equ SPEED      16
.equ MODE       17
.equ NOW        18
.equ TAB        32              ; D[32..47]: one period of a sine-like wave, 16 levels

; registers: R1 level, R2 R3 index (R3 also in frame), R4 frame counter (hold), R5 time line,
; R6 position / phase, R7 LFSR, R8 GPIO base, R9 comet direction, R10-R13 bit planes,
; R14 effect step counter, R15 scratch

        LDI   R8, LED_GPIO
        LDI   R7, 0xACE1        ; LFSR seed (not 0)
        LDI   R1, 0             ; wave table: 0 1 2 4 6 9 12 15 15 12 9 6 4 2 1 0
        STD   D[TAB+0], R1
        STD   D[TAB+15], R1
        LDI   R1, 1
        STD   D[TAB+1], R1
        STD   D[TAB+14], R1
        LDI   R1, 2
        STD   D[TAB+2], R1
        STD   D[TAB+13], R1
        LDI   R1, 4
        STD   D[TAB+3], R1
        STD   D[TAB+12], R1
        LDI   R1, 6
        STD   D[TAB+4], R1
        STD   D[TAB+11], R1
        LDI   R1, 9
        STD   D[TAB+5], R1
        STD   D[TAB+10], R1
        LDI   R1, 12
        STD   D[TAB+6], R1
        STD   D[TAB+9], R1
        LDI   R1, 15
        STD   D[TAB+7], R1
        STD   D[TAB+8], R1

; ---- main loop: the playlist, or the effect the PC chose in D[MODE] (checked between effects)
main:   LDD   R1, D[MODE]
        CMP   R1, 1
        BR    Z, m_comet
        CMP   R1, 2
        BR    Z, m_duel
        CMP   R1, 3
        BR    Z, m_meet
        CMP   R1, 4
        BR    Z, m_fill
        CMP   R1, 5
        BR    Z, m_spark
        CMP   R1, 6
        BR    Z, m_flash
        CALL  comet
        CALL  comet
        CALL  duel
        CALL  meet
        CALL  fill
        CALL  sparkle
        CALL  flash
        JMP   main
m_comet: CALL comet
        JMP   main
m_duel: CALL  duel
        JMP   main
m_meet: CALL  meet
        JMP   main
m_fill: CALL  fill
        JMP   main
m_spark: CALL sparkle
        JMP   main
m_flash: CALL flash
        JMP   main

; ---- comet: R1 -> G3 -> R1 with a tail that halves every step: 15 7 3 1
comet:  LDI   R1, 1
        STD   D[NOW], R1
        CALL  clear
        LDI   R6, 0             ; start at R1, going right
        LDI   R9, 1
        LDI   R14, 10           ; 2 x LAST steps
        LDI   R15, 15
cm_lp:  CALL  fade
        STD   D[FB+R6], R15     ; the head
        CALL  hold
        CMP   R6, LAST          ; turn at the ends, before moving
        BR    LO, cm_low
        LDI   R9, 0xFFFF_FFFF   ; at G3: go left (-1)
cm_low: CMP   R6, 0
        BR    NZ, cm_mv
        LDI   R9, 1             ; at R1: go right
cm_mv:  ADD   R6, R9
        LOOP  R14, cm_lp
        RET

; ---- duel: red = TAB[phase], green = 15 - TAB[phase]; two full breaths
duel:   LDI   R1, 2
        STD   D[NOW], R1
        LDI   R6, 0
        LDI   R14, 32
du_lp:  MOV   R2, R6
        AND   R2, 15
        LDD   R1, D[TAB+R2]
        CALL  red
        LDI   R15, 15
        SUB   R15, R1
        MOV   R1, R15
        CALL  green
        CALL  hold
        ADD   R6, 1
        LOOP  R14, du_lp
        RET

; ---- meet: R1 and G3, R2 and G2, R3 and G1 light up (tail fading), then all flash and go dark
meet:   LDI   R1, 3
        STD   D[NOW], R1
        CALL  clear
        LDI   R14, 3            ; three times
        LDI   R15, 15
mt_lp:  LDI   R6, 0             ; k = 0 .. 2
mt_k:   CALL  fade
        STD   D[FB+R6], R15     ; red k from the left
        LDI   R2, LAST
        SUB   R2, R6
        STD   D[FB+R2], R15     ; green k from the right
        CALL  hold
        ADD   R6, 1
        CMP   R6, 3
        BR    LO, mt_k
        LDI   R1, 15            ; they met: all on ...
        CALL  red
        CALL  green
        CALL  hold
        CALL  clear             ; ... and off
        CALL  hold
        LOOP  R14, mt_lp
        RET

; ---- fill: on one by one R1 .. G3, then off in the same order
fill:   LDI   R1, 4
        STD   D[NOW], R1
        CALL  clear
        LDI   R15, 15
        LDI   R6, 0
fl_on:  STD   D[FB+R6], R15
        CALL  hold
        ADD   R6, 1
        CMP   R6, LAST
        BR    LO, fl_on
        BR    Z, fl_on
        LDI   R15, 0
        LDI   R6, 0
fl_off: STD   D[FB+R6], R15
        CALL  hold
        ADD   R6, 1
        CMP   R6, LAST
        BR    LO, fl_off
        BR    Z, fl_off
        RET

; ---- sparkle: a random LED flashes up every step, all of them fade
sparkle: LDI  R1, 5
        STD   D[NOW], R1
        LDI   R14, 36
        LDI   R15, 15
sp_lp:  CALL  fade
        CALL  rand
        STD   D[FB+R1], R15
        CALL  hold
        LOOP  R14, sp_lp
        RET

; ---- flash: red on-off-on-off, green on-off-on-off (each state 2 steps), three times
flash:  LDI   R1, 6
        STD   D[NOW], R1
        CALL  clear
        LDI   R14, 3
fs_lp:  LDI   R6, 2             ; two flashes of red
fs_r:   LDI   R1, 15
        CALL  red
        CALL  hold
        CALL  hold
        LDI   R1, 0
        CALL  red
        CALL  hold
        CALL  hold
        SUB   R6, 1
        BR    NZ, fs_r
        LDI   R6, 2             ; two flashes of green
fs_g:   LDI   R1, 15
        CALL  green
        CALL  hold
        CALL  hold
        LDI   R1, 0
        CALL  green
        CALL  hold
        CALL  hold
        SUB   R6, 1
        BR    NZ, fs_g
        LOOP  R14, fs_lp
        RET

; ---- red / green: the three LEDs of a colour to level R1 (uses R2)
red:    LDI   R2, RED_HI
rd_i:   STD   D[FB+R2], R1
        CMP   R2, RED_LO
        BR    Z, rd_x
        SUB   R2, 1
        JMP   rd_i
rd_x:   RET

green:  LDI   R2, GRN_HI
gn_i:   STD   D[FB+R2], R1
        CMP   R2, GRN_LO
        BR    Z, gn_x
        SUB   R2, 1
        JMP   gn_i
gn_x:   RET

; ---- clear: all LEDs off
clear:  LDI   R1, 0
        LDI   R3, LAST
cl_i:   STD   D[FB+R3], R1
        SUB   R3, 1
        BR    PL, cl_i
        RET

; ---- fade: every LED to half its brightness
fade:   LDI   R3, LAST
fd_i:   LDD   R1, D[FB+R3]
        SHR   R1, 1
        STD   D[FB+R3], R1
        SUB   R3, 1
        BR    PL, fd_i
        RET

; ---- rand: next value of a 16-bit Galois LFSR (taps 0xB400) in R7; R1 = a random LED 0..5
rand:   MOV   R2, R7
        AND   R2, 1
        SHR   R7, 1
        CMP   R2, 0
        BR    Z, rn_x
        XOR   R7, 0xB400
rn_x:   MOV   R1, R7
        AND   R1, 7
        CMP   R1, 6             ; 6 and 7 are not LEDs: draw again
        BR    HS, rand
        RET

; ---- hold: show the frame buffer for D[SPEED] frames
hold:   LDD   R4, D[SPEED]
        CMP   R4, 0
        BR    NZ, hd_lp
        LDI   R4, DEF_SPEED
hd_lp:  CALL  frame
        LOOP  R4, hd_lp
        RET

; ---- frame: one frame of the buffer, 4 bit planes of 1, 2, 4 and 8 units
frame:  LDI   R10, 0
        LDI   R11, 0
        LDI   R12, 0
        LDI   R13, 0
        LDI   R3, LAST          ; LED LAST first: after the shifts LED i is bit i
fr_i:   LDD   R1, D[FB+R3]
        SHL   R10, 1
        MOV   R2, R1
        AND   R2, 1
        OR    R10, R2
        SHL   R11, 1
        MOV   R2, R1
        SHR   R2, 1
        AND   R2, 1
        OR    R11, R2
        SHL   R12, 1
        MOV   R2, R1
        SHR   R2, 2
        AND   R2, 1
        OR    R12, R2
        SHL   R13, 1
        MOV   R2, R1
        SHR   R2, 3
        AND   R2, 1
        OR    R13, R2
        SUB   R3, 1
        BR    PL, fr_i
        TMR   R5
        WR    [R8+LOAD], R10    ; plane 0: 1 unit
        ADD   R5, U
        WAITT R5
        WR    [R8+LOAD], R11    ; plane 1: 2 units
        ADD   R5, U2
        WAITT R5
        WR    [R8+LOAD], R12    ; plane 2: 4 units
        ADD   R5, U4
        WAITT R5
        WR    [R8+LOAD], R13    ; plane 3: 8 units (it stays while the next frame is computed)
        ADD   R5, U8
        WAITT R5
        RET
