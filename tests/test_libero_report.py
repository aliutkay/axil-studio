"""Offline verification of committed Libero V8 synthesis logs and report parser.

Does NOT invoke Libero SoC; passes on Windows and WSL Linux without Libero installed.
"""

from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import libero_report  # noqa: E402

BLOWUP = libero_report.BLOWUP
RESOURCE_KEYS = libero_report.RESOURCE_KEYS

BLOCK_LOGS = [
    ("skidbuffer", ROOT / "ips" / "uart" / "vhdl" / "reports" / "libero_skidbuffer.log"),
    ("addrdecode", ROOT / "hdl" / "vhdl" / "interconnect" / "reports" / "libero_addrdecode.log"),
    ("gpio", ROOT / "ips" / "axilgpio" / "vhdl" / "reports" / "libero.log"),
    ("uart", ROOT / "ips" / "uart" / "vhdl" / "reports" / "libero.log"),
]


def _validate_report(block_name, parsed):
    """Validate a parsed report log: headers, 0 errors, both languages, generics, 1.5x guard."""
    headers = parsed["headers"]
    for req in ("block", "libero_version", "synplify_version", "device", "param_method"):
        assert headers.get(req), f"{block_name}: missing header {req!r}"
    assert "MPF100T" in headers["device"]

    runs = parsed["runs"]
    assert runs, f"{block_name}: no synthesis runs found"

    by_set = {}
    for row in runs:
        assert row["status"] == "OK" and row["ok"], f"{block_name} {row}: failed run"
        assert row["errors"] == 0, f"{block_name} {row}: non-zero errors"
        key = (row["set"], row["lang"])
        assert key not in by_set.get(row["set"], {}), f"{block_name}: duplicate {key}"
        by_set.setdefault(row["set"], {})[row["lang"]] = row
        if row["set"] != "defaults":
            assert row.get("generics") and row["generics"] != "defaults", (
                f"{block_name} {key}: expected confirmed generics in log"
            )

    expected_sets = [name for name, _ in libero_report.BLOCKS[block_name]["sets"]]
    assert list(by_set.keys()) == expected_sets or set(by_set.keys()) == set(expected_sets), (
        f"{block_name}: sets mismatch {list(by_set.keys())} vs {expected_sets}"
    )

    for sname, langs in by_set.items():
        assert set(langs.keys()) == {"verilog", "vhdl"}, (
            f"{block_name} set {sname!r}: expected both verilog and vhdl, got {list(langs.keys())}"
        )
        v = langs["verilog"]
        h = langs["vhdl"]
        for k in RESOURCE_KEYS:
            assert h[k] <= v[k] * BLOWUP + 4, (
                f"{block_name} set {sname!r} {k}: VHDL {h[k]} exceeds {BLOWUP}x Verilog {v[k]} + 4"
            )


@pytest.mark.parametrize("block_name,log_path", BLOCK_LOGS, ids=[b for b, _ in BLOCK_LOGS])
def test_committed_libero_logs(block_name, log_path):
    assert log_path.is_file(), f"Missing committed Libero log: {log_path}"
    parsed = libero_report.parse_report_log(str(log_path))
    _validate_report(block_name, parsed)


def test_parse_srr_resources_and_interface_isolation():
    srr = """\
#Build: Synplify Pro (R) Y-2026.03M, Build 112R, May 25 2026
@N: Setting default value for generic lgflen to 5;
@N: Setting default value for generic def_ctrl to x"800000cf";
@N: Setting default value for generic lgflen to 5;
@W: CG100 :"C:\\repo\\prj\\component\\syn_comps.v":21:13:21:25|User defined pragma syn_black_box detected
@W: MT420 |Found inferred clock demo|clk with period 10.00ns.
---------------------------------------
Resource Usage Report for demo 

Mapping to part: mpf100tfcg484std
Cell usage:
CLKINT          1 use
CFG1           4 uses
CFG2           10 uses
CFG3           20 uses
CFG4           30 uses

Carry cells:
ARI1            12 uses - used for arithmetic functions
ARI1            3 uses - used for Wide-Mux implementation
Total ARI1      15 uses

Sequential Cells: 
SLE            50 uses

DSP Blocks:    1 of 336 (0%)

RAM/ROM usage summary
Total Block RAMs (RAM64x12) : 2 of 1008 (0%)
Total Block RAMs (RAM1K20) : 1 of 352 (0%)

Total LUTs:    79

Extra resources required for RAM and MACC_PA interface logic during P&R:

RAM64X12 Interface Logic : SLEs = 24; LUTs = 24;
RAM1K20  Interface Logic : SLEs = 12; LUTs = 12;
MACC_PA     Interface Logic : SLEs = 0; LUTs = 0;

Total number of SLEs after P&R:  50 + 36 = 86;
Total number of LUTs after P&R:  79 + 36 = 115;

Mapper successful!
"""
    res = libero_report.parse_srr(srr, "demo", batch_log_text="Software Version: 2026.1.0.17\n")
    assert res["ok"] is True
    assert res["libero_version"] == "2026.1.0.17"
    assert res["synplify_version"].startswith("Synplify Pro (R)")
    assert res["LUT4"] == 4 + 10 + 20 + 30
    assert res["ARI1"] == 15
    assert res["DFF"] == 50
    assert res["RAM"] == 3
    assert res["ram_detail"] == {"RAM64x12": 2, "RAM1K20": 1}
    assert res["MACC"] == 1
    assert res["errors"] == 0
    assert res["warnings"] == 2
    assert res["design_warnings"] == 1
    assert res["generics"] == {"lgflen": "5", "def_ctrl": 'x"800000cf"'}


def test_parse_srr_captures_errors():
    srr = """\
#Build: Synplify Pro (R) Y-2026.03M, Build 112R, May 25 2026
@E: CD371 :"foo.vhd":93:13:93:49|No matching overload for "and"
@E::Errors while synthesizing top module work.demo.
"""
    res = libero_report.parse_srr(srr, "demo", returncode=1)
    assert res["ok"] is False
    assert res["errors"] == 2
    assert "CD371" in res["error_msg"]


def test_validate_report_catches_errors_missing_lang_and_blowup(tmp_path):
    base_hdr = (
        "# Libero V8 synthesis report\n"
        "# block: skidbuffer\n"
        "# libero_version: 2026.1.0.17\n"
        "# synplify_version: Synplify Pro (R) Y-2026.03M\n"
        "# device: PolarFire MPF100T FCG484 STD\n"
        "# param_method: test\n"
    )
    ok_sets = (
        "OK | block=skidbuffer | set=defaults | lang=verilog | LUT4=10 | DFF=18 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=defaults\n"
        "OK | block=skidbuffer | set=defaults | lang=vhdl | LUT4=30 | DFF=18 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=defaults\n"
        "OK | block=skidbuffer | set=no_outreg | lang=verilog | LUT4=10 | DFF=9 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=OPT_OUTREG=0\n"
        "OK | block=skidbuffer | set=no_outreg | lang=vhdl | LUT4=10 | DFF=9 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=opt_outreg=false\n"
        "OK | block=skidbuffer | set=lowpower | lang=verilog | LUT4=12 | DFF=18 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=OPT_LOWPOWER=1\n"
        "OK | block=skidbuffer | set=lowpower | lang=vhdl | LUT4=12 | DFF=18 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=opt_lowpower=true\n"
    )
    log_blowup = tmp_path / "blowup.log"
    log_blowup.write_text(base_hdr + ok_sets, encoding="utf-8")
    with pytest.raises(AssertionError, match="exceeds"):
        _validate_report("skidbuffer", libero_report.parse_report_log(str(log_blowup)))

    log_missing = tmp_path / "missing.log"
    log_missing.write_text(
        base_hdr
        + "OK | block=skidbuffer | set=defaults | lang=verilog | LUT4=10 | DFF=18 | ARI1=0 | RAM=0 | MACC=0 | errors=0 | warnings=0 | design_warnings=0 | ram_detail=none | generics=defaults\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="sets mismatch|both verilog and vhdl"):
        _validate_report("skidbuffer", libero_report.parse_report_log(str(log_missing)))

    log_err = tmp_path / "err.log"
    log_err.write_text(
        base_hdr
        + "FAIL | block=skidbuffer | set=defaults | lang=vhdl | LUT4=0 | DFF=0 | ARI1=0 | RAM=0 | MACC=0 | errors=1 | warnings=0 | design_warnings=0 | ram_detail=none | generics=defaults\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="failed run"):
        _validate_report("skidbuffer", libero_report.parse_report_log(str(log_err)))
