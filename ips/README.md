# IP packages

An IP made for AXIL Studio (UART PHY, GPIO, ARINC 429 …) lives in one folder with a fixed layout, so
the IP Library can open it as a whole (*Open IP package…*) and the HDL Generator, the Debug Bridge and
the export find everything that belongs to it.

```
<id>/
  axil-ip.json          package manifest
  <id>.axlib.json       IP library: register map, value meanings, sources, generator and interface ids
  hdl/                  the IP's own HDL (does not change with the project)
  generator/            axil-generator.json + script        (optional: an IP with parameters)
  interface/            axil-interface.json + application    (optional: Debug Bridge interface)
  docs/                 README, data sheet …
  examples/             example projects, presets            (optional)
  tests/                testbenches                          (optional)
```

`axil-ip.json`:

```json
{"format": "axil-ip-package", "protocol": 1, "id": "axiluart_phy", "name": "UART PHY",
 "version": "1.0.0", "desc": {"en": "...", "tr": "..."}, "library": "axiluart_phy.axlib.json"}
```

A repository with its own layout keeps it and names its folders in the manifest, e.g. the ARINC 429
repository: `"hdl": "vhdl/rtl", "interface": ".", "docs": "docs"`.

Paths in the library are relative to the library file (`hdl/my_ip.v`); `@studio/...` names a file that
comes with AXIL Studio (`@studio/hdl/v2005/common/skidbuffer.v`, the wbuart32 files). Paths in
`generator/axil-generator.json` are relative to the manifest (`../hdl/my_ip.v`).

## What uses which folder
| Folder | Used by |
|---|---|
| `<id>.axlib.json` | IP Library (open), Address Map Editor, Register Map Editor (structure locked when the IP brings its own HDL: descriptions, data types and value meanings stay editable) |
| `hdl/` | HDL export: copied to `ip/<id>/` with the blocks |
| `generator/` | HDL Generator: *Configure…* and the `<instance>_pk.v` / `<instance>_axi.v` blocks |
| `interface/` | UART-to-AXI Debug Bridge: the IP's own window |
| `docs/` | IP Library: *Documents* |

## Packages that come with AXIL Studio
| Folder | IP | Generator | Interface |
|---|---|---|---|
| `axiluart_phy/` | UART with RS-232 / RS-422 / RS-485 line interface | ✓ | ✓ |
| `axilgpio/` | GPIO (ZipCPU axilgpio) | ✓ | – |

Their generators and interfaces are found without opening them. The HDL of the project's own
building blocks stays in `<AXIL Studio>/hdl`: the hexbus Debug Bridge master, the crossbar
(`axilxbar`), the command sequencer, `skidbuffer` and wbuart32.
