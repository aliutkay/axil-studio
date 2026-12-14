#!/usr/bin/env python3
"""Simulate led_show_rg.s (3 red + 3 green LEDs) on cmd_seq + the real axilgpio and check every frame.

    python3 examples/cmd_seq_led_fade/sim/run_show_rg.py

As run_show.py: a short time unit, one frame per step; every frame (brightness 0..15 of the 6 LEDs,
read back from the four GPIO LOAD writes) must be that of the Python model below, the bit planes
must last exactly 1, 2 and 4 units, and o_gpio[31:6] must stay 0.
Needs Python 3.8+ and Icarus Verilog. Exit code 0 = passed.
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_show  # noqa: E402

TAB = run_show.TAB
RED, GREEN = range(0, 3), range(3, 6)
PLAYLIST = 2 * 10 + 32 + 3 * 5 + 12 + 36 + 3 * 16      # steps of comet x2, duel, meet, fill, sparkle, flash


def model(nframes, mode=0):
    """Frames (6 levels each) of led_show_rg.s, one frame per step; mode = D[MODE]."""
    fb, frames = [0] * 6, []
    st = {"r7": 0xACE1}

    def hold():
        frames.append(list(fb))

    def fade():
        for i in range(6):
            fb[i] >>= 1

    def setg(group, v):
        for i in group:
            fb[i] = v

    def rand():
        while True:
            lsb = st["r7"] & 1
            st["r7"] >>= 1
            if lsb:
                st["r7"] ^= 0xB400
            if st["r7"] & 7 < 6:
                return st["r7"] & 7

    def comet():
        setg(range(6), 0)
        pos, d = 0, 1
        for _ in range(10):
            fade()
            fb[pos] = 15
            hold()
            if pos >= 5:
                d = -1
            if pos == 0:
                d = 1
            pos += d

    def duel():
        for p in range(32):
            v = TAB[p & 15]
            setg(RED, v)
            setg(GREEN, 15 - v)
            hold()

    def meet():
        setg(range(6), 0)
        for _ in range(3):
            for k in range(3):
                fade()
                fb[k] = fb[5 - k] = 15
                hold()
            setg(range(6), 15)
            hold()
            setg(range(6), 0)
            hold()

    def fill():
        setg(range(6), 0)
        for v in (15, 0):
            for i in range(6):
                fb[i] = v
                hold()

    def sparkle():
        for _ in range(36):
            fade()
            fb[rand()] = 15
            hold()

    def flash():
        setg(range(6), 0)
        for _ in range(3):
            for group in (RED, GREEN):
                for _ in range(2):
                    for v in (15, 0):
                        setg(group, v)
                        hold()
                        hold()

    effects = (comet, duel, meet, fill, sparkle, flash)
    while len(frames) < nframes:
        if mode:
            effects[mode - 1]()
        else:
            comet(); comet(); duel(); meet(); fill(); sparkle(); flash()
    return frames[:nframes]


def main():
    errors = []
    for mode in (0, 3, 5, 6):
        errors += run_show.run(mode, "led_show_rg.s", model, 6, PLAYLIST)
    print("led_show_rg:", "PASSED" if not errors else "FAILED")
    return 1 if errors else 0


if __name__ == "__main__":
    if not (shutil.which("iverilog") and shutil.which("vvp")):
        print("iverilog / vvp not found")
        sys.exit(2)
    sys.exit(main())
