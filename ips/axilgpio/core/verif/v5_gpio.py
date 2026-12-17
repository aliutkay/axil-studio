"""V5 (AXI4-Lite protocol and register model, scripts/axilgen_v5.py) on the generated GPIO wrappers of
the D9 pilot, for the axilgpio.v parameter sets teq_gpio.py checks.

Run in WSL (oss-cad-suite):  tabbypy3 ips/axilgpio/core/verif/v5_gpio.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
sys.path.insert(0, CORE)
sys.path.insert(0, os.path.abspath(os.path.join(CORE, "..", "..", "..", "scripts")))
import gpio_regspec as GR          # noqa: E402
import axilgen_v5 as V5            # noqa: E402

CONFIGS = [(30, 5, 0x1234), (32, 0, 0xA5A5A5A5), (8, 32, 0xA5), (1, 1, 1)]


def main():
    bad = 0
    for nout, nin, dflt in CONFIGS:
        spec = GR.gpio_spec(nout, nin, dflt, f"gpio_{nout}_{nin}")
        for skid, lp, ex in V5.MATRIX:
            r = V5.check(spec, skid, lp, ex)
            print(f"NOUT={nout} NIN={nin} {V5.label(skid, lp, ex)}: {r['status']} ({r['seconds']:.0f} s)",
                  flush=True)
            if not r["ok"]:
                bad += 1
                print("\n".join(l for l in r["log"].splitlines() if "ssert" in l or "ERROR" in l)[-3000:])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
