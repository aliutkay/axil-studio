"""HDL generators with "scope": "ip" (core/generators.py): one configuration of an IP that gives its
register map and files that replace its own sources in the export (the ARINC 429 IP works this way)."""

import json
import os
import textwrap

import pytest

from axil_studio.core import addrmap as A
from axil_studio.core import export as E
from axil_studio.core import generators as GN
from axil_studio.core.model import IPBlock, Project

GEN = textwrap.dedent('''
    import axil_gen
    from axil_gen import Field, Result, run

    FIELDS = [Field("regs", "Registers", "int", 2, min=1, max=64),
              Field("bad", "Bad output", "choice", "", choices=[("", "no"), ("name", "name"), ("spec", "spec")])]

    def compute(s):
        mod = axil_gen.REQUEST.get("module", "my_axil")
        r = Result(summary=f"{s['regs']} registers")
        r.regspec = {"format": "axil-regspec", "version": 1, "module": mod, "desc": f"IP with {s['regs']}",
                     "registers": [{"name": f"R{k}", "offset": hex(4 * k),
                                    "fields": [{"name": f"R{k}", "lsb": 0, "width": 8, "kind": "RW"}]}
                                   for k in range(s["regs"])]}
        r.files = {"top.vhd": f"-- top of {mod}: {s['regs']} registers\\n", "extra.vhd": "-- extra\\n"}
        if s["bad"] == "name":
            r.files["../evil.vhd"] = "x"
        if s["bad"] == "spec":
            r.regspec["registers"][0]["fields"][0]["width"] = 99
        return r

    if __name__ == "__main__":
        raise SystemExit(run("My IP generator", FIELDS, compute))
''')


@pytest.fixture
def setup(tmp_path):
    gdir = tmp_path / "gens" / "myip"
    gdir.mkdir(parents=True)
    (gdir / "axil-generator.json").write_text(json.dumps(
        {"format": "axil-generator", "protocol": 1, "id": "myip", "scope": "ip", "title": "My IP",
         "command": ["{python}", "gen.py"]}))
    (gdir / "gen.py").write_text(GEN)
    hdl = tmp_path / "proj" / "hdl"
    hdl.mkdir(parents=True)
    (hdl / "core.vhd").write_text("-- core\n")
    (hdl / "top.vhd").write_text("-- top from the repository\n")
    gens, errors = GN.discover([str(tmp_path / "gens")])
    assert not errors and gens["myip"].scope == "ip"
    ip = IPBlock("MYIP", hdl_gen="myip", sources=["hdl/core.vhd", "hdl/top.vhd"],
                 regspec={"format": "axil-regspec", "version": 1, "module": "myip_axil", "desc": "",
                          "registers": [{"name": "R0", "offset": "0x0",
                                         "fields": [{"name": "R0", "lsb": 0, "width": 8, "kind": "RW"}]}]})
    from axil_studio.core import axilgen as G
    ip.registers = G.to_ipblock(G.ModuleSpec.from_dict(ip.regspec)).registers
    proj = Project("t", [ip], "")
    A.add_instance(proj, "MYIP")
    A.add_instance(proj, "MYIP")
    return proj, gens, str(tmp_path / "proj")


def test_one_row_for_the_ip(setup):
    proj, gens, _ = setup
    rows = GN.rows(proj, gens)
    assert [r for r in rows if r[1] == "myip"] == [("MYIP", "myip", "ip")]
    inst = [i.name for i, _ in proj.walk()]
    assert len(inst) == 2 and all(GN.row_of(proj, n, gens)[0] == "MYIP" for n in inst)
    # without the generators (not found) each instance is listed as before
    assert [r[2] for r in GN.rows(proj) if r[1] == "myip"] == ["instance", "instance"]
    req = GN.request(proj, "MYIP", gens["myip"])
    assert req["module"] == "myip_axil" and req["base"] == proj.get_instance(inst[0]).base


def test_result_becomes_register_map_and_sources(setup):
    proj, gens, pdir = setup
    pl = E.plan(proj, gens, pdir)
    assert not pl.errors
    assert [b.kind for b in E.blocks(proj, pl) if b.ip == "MYIP"] == ["ip"]
    assert not E.blocks(proj, pl)[0].configured
    GN.blocks(proj)["MYIP"] = {"generator": "myip", "settings": {"regs": 5}}
    assert GN.run_all(proj, gens) == []
    ip = proj.get_ip("MYIP")
    assert [r.name for r in ip.registers] == ["R0", "R1", "R2", "R3", "R4"] and ip.desc == "IP with 5"
    assert ip.regspec["module"] == "myip_axil"
    assert GN.blocks(proj)["MYIP"]["summary"] == "5 registers"
    pl = E.plan(proj, gens, pdir)
    assert not pl.errors
    srcs = [i for i in pl.items if i.group == "MYIP" and i.kind == "source"]
    assert [i.name for i in srcs] == ["core.vhd", "top.vhd", "extra.vhd"]      # compile order kept
    assert srcs[0].make is None and srcs[1].text() == "-- top of myip_axil: 5 registers\n"
    assert not any(i.kind == "block" and i.group == "MYIP" for i in pl.items)   # no <instance>_pk.v
    slave = [i for i in pl.items if i.kind == "slave" and i.group == "MYIP"]
    assert slave and "r4" in slave[0].text().lower()
    b = next(b for b in E.blocks(proj, pl) if b.ip == "MYIP")
    assert b.configured and {"top.vhd", "extra.vhd"} <= {f.name for f in b.files}


def test_bad_results_are_refused(setup):
    proj, gens, _ = setup
    before = [r.name for r in proj.get_ip("MYIP").registers]
    for bad in ("name", "spec"):
        GN.blocks(proj)["MYIP"] = {"generator": "myip", "settings": {"regs": 3, "bad": bad}}
        errors = GN.run_all(proj, gens)
        assert len(errors) == 1
        assert [r.name for r in proj.get_ip("MYIP").registers] == before


def test_manifest_scope(tmp_path):
    p = tmp_path / "axil-generator.json"
    p.write_text(json.dumps({"format": "axil-generator", "id": "x", "scope": "both", "command": ["a"]}))
    with pytest.raises(GN.GeneratorError):
        GN.load_manifest(str(p))
    p.write_text(json.dumps({"format": "axil-generator", "id": "x", "command": ["a"]}))
    with pytest.raises(GN.GeneratorError):            # an instance generator needs module and source
        GN.load_manifest(str(p))


A429 = os.environ.get("A429_REPO", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "a429"))


@pytest.mark.skipif(not os.path.isfile(os.path.join(A429, "generator", "axil-generator.json")),
                    reason="needs the a429 repository next to AXIL Studio (or A429_REPO)")
def test_arinc429_generator():
    from axil_studio.core import library as L
    lib = os.path.join(A429, "arinc429.axlib.json")
    gens, _ = GN.discover((), [lib])
    entry = L.IPLibrary.load(lib).entries[0]
    ip = entry.definition()
    assert ip.hdl_gen == "arinc429"
    proj = Project("t", [ip], "")
    A.add_instance(proj, ip.name)
    GN.blocks(proj)[ip.name] = {"generator": "arinc429", "settings": {}}
    assert GN.run_all(proj, gens) == []
    assert proj.get_ip(ip.name).regspec == entry.regspec               # defaults: the library's map
    top = GN.blocks(proj)[ip.name]["files"]["arinc429_ip.vhd"]
    with open(os.path.join(A429, "vhdl", "rtl", "arinc429_ip.vhd"), encoding="utf-8") as fh:
        assert top == fh.read()                                       # and the repository's top
    GN.blocks(proj)[ip.name]["settings"] = {"num_rx": 2, "clock_mhz": 100}
    assert GN.run_all(proj, gens) == []
    assert len(proj.get_ip(ip.name).registers) > len(entry.ip.registers)
    assert "std_logic_vector(1 downto 0)" in GN.blocks(proj)[ip.name]["files"]["arinc429_ip.vhd"]
