# HDL generators

An HDL generator is a small application that belongs to one kind of IP. It asks for meaningful
settings (clock, baud rate, line type, number of pins …), computes the IP's parameter values from
them, and AXIL Studio writes **`<instance>_pk.v`**: the IP with packed AXI ports (`SLAVE_AXI_REQ/RSP`,
`MASTER_AXI_REQ/RSP`) and **no parameters**. The values are built into the port widths and into the
instance of the IP, one module per instance. Several instances can have different settings, and a
VHDL top never sees a generic (a 32-bit value would overflow its integer).

In AXIL Studio: **HDL Generator** tool (Tools menu, Ctrl+4). Its list holds every address-map instance
whose IP names a generator, plus blocks added by hand (a bus master such as the hexbus Debug Bridge).
- *Configure…*: opens the IP's generator window. The values are computed while you type.
- *Export all*: runs every generator again without a window, with the settings kept in the project,
  and writes the export folder: the blocks with the module's `sources` (see below), one copy each.

The System Builder's context menu has *Configure HDL block* for such instances.

## Generators that come with AXIL Studio
| id | IP | Settings | Parameters |
|---|---|---|---|
| `axiluart_phy` | UART PHY (`ips/axiluart_phy`) | clock, baud, data / parity / stop bits, line (TTL/RS-232, RS-422, RS-485 4-wire / 2-wire / echo), DE lead / tail in µs, FIFO depth, pins, RTS/CTS | `INITIAL_SETUP`, `DEF_CTRL`, `DEF_TIMING`, `LGFLEN`, `HAS_*`; shows the divider, the real baud rate and its error |
| `hexbus_axil_top` | Debug Bridge master (`hdl/v2005/hexbus`) | clock, baud, AXI address width | `CLK_FREQ_HZ`, `BAUD_RATE`, `C_AXI_ADDR_WIDTH`; clocks per bit, baud error |
| `axilgpio` | GPIO (`ips/axilgpio`) | outputs, inputs, outputs after reset, skid buffer | `NOUT`, `NIN`, `DEFAULT_OUTPUT`, `OPT_SKIDBUFFER` |

An IP names its generator in its library entry: `"hdl_gen": "axiluart_phy"` next to its register
map (`ips/axiluart_phy/axiluart_phy.axlib.json`, `ips/axilgpio/axilgpio.axlib.json`). The generators
of `axiluart_phy` and `axilgpio` live in their IP packages (`ips/<id>/generator`, see `ips/README.md`);
this folder keeps `hexbus_axil_top` (part of AXIL Studio) and the SDK.
Command sequencers are not listed here: the System Builder writes their blocks
(`<subsystem>_cmd_seq_pk.v`, SELF_ID from the address map).

## Writing a generator
A folder with `axil-generator.json` and a script. AXIL Studio finds it in the IP interface folders
(settings), next to an open IP library, or in `<AXIL Studio>/generators`.

```json
{"format": "axil-generator", "protocol": 1, "id": "my_ip", "version": "1.0.0",
 "title": {"en": "My IP generator", "tr": "IP üreteci"}, "desc": "...",
 "module": "my_ip", "source": "rtl/my_ip.v",
 "sources": ["@studio/hdl/v2005/common/skidbuffer.v", "rtl/my_core.v", "rtl/my_ip.v"],
 "command": ["{python}", "gen.py"]}
```

`module` is the Verilog module to wrap (ANSI header, `S_AXI_*` and / or `M_AXI_*` ports); `source`
is its file, relative to the manifest. `sources` (optional) lists every file the module needs, in
compile order (relative to the manifest, `@studio/...` for files shipped with AXIL Studio); the HDL
Generator exports them with the blocks. Without it, `source` alone. The script uses `generators/sdk/axil_gen.py` (on PYTHONPATH
when AXIL Studio starts it):

```python
from axil_gen import Field, Result, run

FIELDS = [Field("clock_mhz", {"en": "Clock", "tr": "Saat"}, "float", 50.0, unit="MHz", min=0.001),
          Field("rate_hz", {"en": "Sample rate", "tr": "Örnekleme"}, "int", 1000, unit="Hz", min=1)]

def compute(s):
    div = round(s["clock_mhz"] * 1e6 / s["rate_hz"])
    r = Result(params={"DIVIDER": f"24'd{div}"}, summary=f"{s['rate_hz']} Hz")
    r.info.append(("Divider", str(div)))
    if div >= 1 << 24:
        r.errors.append("rate too low for a 24-bit divider")
    return r

if __name__ == "__main__":
    raise SystemExit(run({"en": "My IP generator"}, FIELDS, compute))
```

- **Field kinds:** `int`, `float`, `choice` (`choices=[(value, label), …]`), `bool`, `text`.
  Each field can set `unit`, `min`, `max`, `help`, and `enabled=lambda s: …` to grey it out.
- **Labels:** a string or `{"en": …, "tr": …}`.
- **`compute`:** gets the settings and returns the parameter values (ints or Verilog literals such as
  `"31'h400001B2"`), a one-line summary, rows to show (`info`), `warnings`, and `errors`. Errors block
  OK.

Protocol, if you write the application in another language:

```
<command> --in IN.json --out OUT.json [--batch] [--lang tr]
```

- **IN:** `{"name", "ip", "base", "settings"}`.
- **OUT:** `{"settings", "params", "summary"}`; optional `"info"` and `"shown"`, each a list of
  `[label, value]` pairs. `shown` is the settings as the window shows them (enabled fields, with
  labels and units; the SDK writes it for you) and `info` the values computed from them. The System
  Builder shows both on the instance's (or master's) settings card.
- **`--batch`:** no window; exit 1 with the errors on stderr.
- **Exit code 3:** Cancel.

## Generators that write the instance's HDL (`"wrap": false`)
Some IPs change more than parameter values with their settings: the number of channels changes the
register map, and the IP's top file is written for the settings. Their generator has `"wrap": false`
in its manifest (`module` and `source` may be left out). Every instance still has its own settings, so
one design can hold, for example, two ARINC 429 blocks with 2 and 4 RX channels.

- No `<instance>_pk.v` / `_axi.v` is written: the generator gives the instance's files.
- IN has `"module"`: the name the instance's slave module must have, `<instance>_axil` (the SDK gives
  it as `axil_gen.REQUEST["module"]`). The generator's files must use it, and name their own modules
  after the instance too, so the instances do not clash.
- OUT may add `"regspec"` (`Result.regspec`): the instance's register spec for these settings. It is
  the instance's register map (Debug Bridge, C header, address window) and AXIL Studio makes its slave
  (`<instance>_axil.v`, `<instance>_axil_pk.v`); the IP's own register map does not change.
- OUT may add `"files"` (`{"file name": "text"}`, `Result.files`): the instance's HDL, exported after
  the IP's sources. File names are plain names, without folders.
- OUT may add `"drop"` (`Result.drop`): IP sources the instance does not use (e.g. the repository's
  own top); they are left out of the export when no instance uses them.
- Settings are configured in the System Builder (the instance's *IP settings* card) or in the HDL
  Generator. Renaming an instance keeps its settings; the export makes its files again with the new name.

Example: the ARINC 429 IP (`a429` repository, `generator/`): clock, RX channels, TX / TX BIT, RAM
depths, Bit Diagnostic, RAM style, top ports → the instance's register map and `<instance>_ip.vhd`.
The script `vhdl/scripts/gen_axil_spec.py` of that repository makes the repository's own files.

Tests: `tests/test_hdl_generator.py`, `tests/test_ip_generator.py`.
