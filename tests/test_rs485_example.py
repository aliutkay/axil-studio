"""examples/cmd_seq_rs485: three sequencers (SEQ_MAIN, SEQ_GPIO, SEQ_UART), an RS-485 terminal that
answers and blinks an LED."""

import os
import re
import sys

from axil_studio.core import addrmap as A
from axil_studio.core import cmdseq
from axil_studio.core import export as E
from axil_studio.core import generators as GN
from axil_studio.core.model import Project

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "cmd_seq_rs485")
sys.path.insert(0, os.path.join(ROOT, "interfaces", "cmd_seq"))
PROGS = ("seq_main.s", "seq_gpio.s", "seq_uart.s")


def _project():
    return Project.load(os.path.join(EX, "rs485_terminal.axproj.json"))


def test_project():
    p = _project()
    assert not A.validate(p)
    ids = {n: cmdseq.self_id(p.get_instance(n)) for n in ("SEQ_MAIN", "SEQ_GPIO", "SEQ_UART")}
    assert ids == {"SEQ_MAIN": 0x00, "SEQ_GPIO": 0x02, "SEQ_UART": 0x04}
    bases = {i.name: i.base for i in p.address_ips()}
    assert bases == {"SEQ_MAIN": 0, "SEQ_GPIO": 0x20000, "GPIO": 0x30000, "SEQ_UART": 0x40000,
                     "UART1": 0x50000, "UART2": 0x51000}


def test_programs_assemble_in_the_window():
    import seq_core as S
    import seqasm
    p = _project()
    entries = [{"name": i.name, "base": i.base,
                "registers": [r.to_dict() for r in (p.definition_of(i).registers if p.definition_of(i) else [])]}
               for i, _ in p.walk()]
    syms = S.symbols(entries)
    for f in PROGS:
        src = open(os.path.join(EX, f), encoding="utf-8").read()
        a, _, _ = S.assemble(src, 9, 8, syms)
        b, _ = seqasm.assemble(src)
        assert [w for _, w, _ in a] == [w for _, w, _ in b] and len(b) < 512, f


def test_exported_vhdl_is_complete_and_valid(tmp_path):
    """Full VHDL-93 export of examples/cmd_seq_rs485 produces only .vhd files and passes V4 checks."""
    from tests import test_vhdl_rules as vhdl_rules

    p = _project()
    pl = E.plan(p, GN.discover()[0], EX)
    assert not pl.errors, pl.errors
    out = tmp_path / "export"
    E.write(pl, str(out))
    listed = (out / E.FILELIST).read_text(encoding="utf-8").split()
    assert listed and all(f.endswith((".vhd", ".vhdl")) for f in listed), listed
    names = {os.path.basename(f) for f in listed}
    assert {
        "axil_xbar_SEQ_MAIN.vhd", "axil_xbar_SEQ_MAIN_pk.vhd",
        "axil_xbar_SEQ_UART.vhd", "axil_xbar_SEQ_UART_pk.vhd",
        "seq_main_cmd_seq_pk.vhd", "seq_gpio_cmd_seq_pk.vhd", "seq_uart_cmd_seq_pk.vhd",
        "hexbus_pk.vhd", "hexbus_axi.vhd",
    } <= names
    for rel in listed:
        if rel.startswith("ip/cmd_seq/") and rel.endswith("_pk.vhd"):
            raw = (out / rel).read_bytes()
            text = raw.decode("latin-1")
            masked = vhdl_rules._strip_comments_and_mask_strings(text)
            assert vhdl_rules.check_ascii(rel, raw) == []
            assert vhdl_rules.check_no_signal_init(rel, masked) == []
            assert vhdl_rules.check_async_reset_condition(rel, masked) == []
            assert vhdl_rules.check_no_vhdl2008(rel, masked) == []


def test_write_templates_writes_the_blocks(tmp_path):
    paths = cmdseq.write_templates(_project(), str(tmp_path))
    names = sorted(os.path.basename(x) for x in paths)
    assert names == sorted(f"seq_{n}_cmd_seq_{k}" for n in ("main", "gpio", "uart") for k in ("pk.vhd", "inst.vhd"))
    pk = (tmp_path / "seq_uart_cmd_seq_pk.vhd").read_text(encoding="utf-8")
    assert "entity seq_uart_cmd_seq_pk is" in pk
    assert re.search(r'SELF_ID\s*=>\s*x"04"', pk)
