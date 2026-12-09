"""AXIL Studio: hub for the AXI4-Lite tools.

  Register Map Editor        registers, bit fields and value meanings of one IP (no address)
  Address Map Editor         IP instances placed at base addresses (an IP may be used many times)
  Interconnect Configurator  crossbar settings of the address map (masters, names, port style)
  HDL Generator              every HDL file of the project in one export folder
  UART-to-AXI Debug Bridge   live register access over hexbus/UART
  IP Library                 project IPs and reusable IP library files

All of them share one project (.axproj.json, see model.py) through ProjectContext,
and each can also run on its own:  python -m axil_studio --tool debug
"""

import os

APP_NAME = "AXIL Studio"
RELEASE_STAGE = "early-alpha"     # early-alpha → alpha → beta → release
APP_VERSION = "0.1.53"
ORG_NAME = "AXIL"


def version_text(version=APP_VERSION, stage=RELEASE_STAGE):
    """"early-alpha 0.0.1" style label."""
    return f"{stage} {version}"

# Repository root: default folder of file dialogs, examples/ and hdl/.
# The tool cores (model, hexbus, axilgen, xbargen, ...) are in axil_studio.core (no Qt).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
