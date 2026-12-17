"""HDL generators with "wrap": false (core/generators.py): every instance has its own settings, which
give its own register map, slave module and HDL files (the ARINC 429 IP works this way)."""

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
        top = mod.replace("_axil", "_top")
        r = Result(summary=f"{s['regs']} registers")
        r.regspec = {"format": "axil-regspec", "version": 1, "module": mod, "desc": f"IP with {s['regs']}",
                     "registers": [{"name": f"R{k}", "offset": hex(4 * k),
                                    "fields": [{"name": f"R{k}", "lsb": 0, "width": 8, "kind": "RW"}]}
                                   for k in range(s["regs"])]}
        r.files = {f"{top}.vhd": f"-- top of {mod}: {s['regs']} registers\\n"}
        r.drop = ["top.vhd"]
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
        {"format": "axil-generator", "protocol": 1, "id": "myip", "wrap": False, "title": "My IP",
         "command": ["{python}", "gen.py"]}))
    (gdir / "gen.py").write_text(GEN)
    hdl = tmp_path / "proj" / "hdl"
    hdl.mkdir(parents=True)
    (hdl / "core.vhd").write_text("-- core\n")
    (hdl / "top.vhd").write_text("-- top from the repository\n")
    gens, errors = GN.discover([str(tmp_path / "gens")])
    assert not errors and gens["myip"].wrap is False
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


def test_a_row_per_instance(setup):
    proj, gens, _ = setup
    inst = [i.name for i, _ in proj.walk()]
    assert [r for r in GN.rows(proj, gens) if r[1] == "myip"] == [(n, "myip", "instance") for n in inst]
    req = GN.request(proj, inst[1], gens["myip"])
    assert req["module"] == inst[1].lower() + "_axil" and req["base"] == proj.get_instance(inst[1]).base


def test_each_instance_its_own_register_map_and_files(setup):
    proj, gens, pdir = setup
    a, b = [i.name for i, _ in proj.walk()]
    ip = proj.get_ip("MYIP")
    pl = E.plan(proj, gens, pdir)
    assert not pl.errors and {it.name for it in pl.items if it.group == "MYIP"} >= {"core.vhd", "top.vhd", "myip_axil.v"}
    GN.blocks(proj)[a] = {"generator": "myip", "settings": {"regs": 5}}
    assert GN.run_all(proj, gens) == []               # b: its defaults (2 registers)
    da, db = proj.definition_of(proj.get_instance(a)), proj.definition_of(proj.get_instance(b))
    assert [r.name for r in da.registers] == ["R0", "R1", "R2", "R3", "R4"] and len(db.registers) == 2
    assert len(ip.registers) == 1 and da is not ip and da.name == "MYIP"   # the IP's own map stays
    assert da is proj.definition_of(proj.get_instance(a))                  # one object while unchanged
    assert [r.name for r in proj.address_ips()[0].registers][-1] == "R4"
    pl = E.plan(proj, gens, pdir)
    assert not pl.errors
    names = [it.name for it in pl.items if it.group == "MYIP"]
    assert "top.vhd" not in names and "myip_axil.v" not in names         # dropped by every instance
    for n in (a, b):
        assert f"{n.lower()}_axil.v" in names and f"{n.lower()}_top.vhd" in names
    top = next(it for it in pl.items if it.name == f"{a.lower()}_top.vhd")
    assert top.text() == f"-- top of {a.lower()}_axil: 5 registers\n" and top.owner == a
    slave = next(it for it in pl.items if it.name == f"{a.lower()}_axil.v")
    assert "r4" in slave.text().lower()
    blk = {x.name: x for x in E.blocks(proj, pl)}
    assert blk[a].configured and f"{b.lower()}_top.vhd" not in {f.name for f in blk[a].files}
    # renaming the instance keeps its settings
    from axil_studio.tools.address_map import AddressMapPage  # noqa: F401  (the rename is the page's)
    GN.rename_block(proj, a, "NEWNAME")
    proj.get_instance(a).name = "NEWNAME"
    assert len(proj.definition_of(proj.get_instance("NEWNAME")).registers) == 5


def test_bad_results_are_refused(setup):
    proj, gens, _ = setup
    a = next(i for i, _ in proj.walk())
    GN.blocks(proj)[a.name] = {"generator": "myip", "settings": {"regs": 3}}
    assert GN.run_all(proj, gens) == []
    for bad in ("name", "spec"):
        GN.blocks(proj)[a.name]["settings"] = {"regs": 4, "bad": bad}
        errors = GN.run_all(proj, gens)
        assert len(errors) == 1
        assert len(proj.definition_of(a).registers) == 3           # the last good map stays
    GN.blocks(proj)[a.name]["regspec"] = {"format": "axil-regspec", "registers": "damaged"}
    assert proj.definition_of(a) is proj.get_ip("MYIP")            # a damaged stored map: the IP's own


def test_manifest_wrap(tmp_path):
    p = tmp_path / "axil-generator.json"
    p.write_text(json.dumps({"format": "axil-generator", "id": "x", "wrap": "no", "command": ["a"]}))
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
    assert ip.hdl_gen == "arinc429" and gens["arinc429"].wrap is False
    proj = Project("t", [ip], "")
    A.add_instance(proj, ip.name, "A429_A")
    A.add_instance(proj, ip.name, "A429_B")
    GN.blocks(proj)["A429_B"] = {"generator": "arinc429", "settings": {"num_rx": 2, "clock_mhz": 100}}
    assert GN.run_all(proj, gens) == []
    a, b = (proj.definition_of(proj.get_instance(n)) for n in ("A429_A", "A429_B"))
    spec = dict(entry.regspec, module="a429_a_axil")
    assert a.regspec == spec                                          # defaults: the library's map
    assert len(b.registers) > len(a.registers) == len(entry.ip.registers)
    with open(os.path.join(A429, "vhdl", "rtl", "arinc429_ip.vhd"), encoding="utf-8") as fh:
        repo = fh.read()
    top = GN.blocks(proj)["A429_A"]["files"]["a429_a_ip.vhd"]
    assert top == repo.replace("arinc429_ip", "a429_a_ip").replace("arinc429_axil", "a429_a_axil")
    assert "std_logic_vector(1 downto 0)" in GN.blocks(proj)["A429_B"]["files"]["a429_b_ip.vhd"]
    pl = E.plan(proj, gens, A429)
    assert not pl.errors and not any(it.name == "arinc429_ip.vhd" for it in pl.items)


def test_vhdl_manifest_fields_and_block_generation(tmp_path):
    gdir = tmp_path / "gens" / "vdemo"
    vhdl_dir = tmp_path / "gens" / "vhdl"
    gdir.mkdir(parents=True)
    vhdl_dir.mkdir(parents=True)
    (vhdl_dir / "vdemo.v").write_text("module vdemo; endmodule\n")
    (vhdl_dir / "vdemo.vhd").write_text(
        "library ieee;\nuse ieee.std_logic_1164.all;\n"
        "entity vdemo is\n"
        "    generic (\n"
        "        WIDTH : positive range 1 to 16 := 4;\n"
        "        MASK  : std_logic_vector(31 downto 0) := x\"000000FF\";\n"
        "        OPT_A : boolean := true\n"
        "    );\n"
        "    port (clk : in std_logic; q : out std_logic_vector(WIDTH-1 downto 0));\n"
        "end entity vdemo;\n"
    )
    (vhdl_dir / "vdemo_pk.vhd").write_text(
        "library ieee;\nuse ieee.std_logic_1164.all;\n"
        "entity vdemo_pk is\n"
        "    generic (\n"
        "        WIDTH : positive range 1 to 16 := 4;\n"
        "        MASK  : std_logic_vector(31 downto 0) := x\"000000FF\";\n"
        "        OPT_A : boolean := true\n"
        "    );\n"
        "    port (clk : in std_logic; SLAVE_AXI_REQ : in std_logic_vector(110 downto 0); "
        "SLAVE_AXI_RSP : out std_logic_vector(40 downto 0));\n"
        "end entity vdemo_pk;\n"
    )
    (gdir / "axil-generator.json").write_text(json.dumps({
        "format": "axil-generator",
        "protocol": 1,
        "id": "vdemo",
        "module": "vdemo",
        "source": "../vhdl/vdemo.v",
        "vhdl_source": "../vhdl/vdemo.vhd",
        "vhdl_pk": "../vhdl/vdemo_pk.vhd",
        "command": ["{python}", "gen.py"],
    }))
    (gdir / "gen.py").write_text(textwrap.dedent("""\
        from axil_gen import Field, Result, run
        FIELDS = [Field("w", "Width", "int", 8, min=1, max=16), Field("opt", "Opt", "bool", False)]
        def compute(s):
            return Result(params={"WIDTH": s["w"], "MASK": "32'h0001B200", "OPT_A": f"1'b{int(s['opt'])}"},
                          summary=f"w={s['w']}")
        if __name__ == "__main__":
            raise SystemExit(run("VDemo", FIELDS, compute))
    """))

    gens, errors = GN.discover([str(tmp_path / "gens")])
    assert not errors
    gen = gens["vdemo"]
    res = GN.run_batch(gen, {"name": "VD1", "ip": "vdemo", "base": 0, "settings": {"w": 12, "opt": False}})
    pk_vhd = GN.vhdl_block_text(gen, "VD1", res["params"], summary=res["summary"], packed=True)
    axi_vhd = GN.vhdl_block_text(gen, "VD1", res["params"], summary=res["summary"], packed=False)
    assert "entity vd1_pk is" in pk_vhd
    assert "WIDTH => 12" in pk_vhd and 'MASK  => x"0001B200"' in pk_vhd and "OPT_A => false" in pk_vhd
    assert "entity vd1_axi is" in axi_vhd and "q   : out std_logic_vector(11 downto 0)" in axi_vhd

    out = GN.write_vhdl_block(gen, "VD1", res["params"], str(tmp_path), summary=res["summary"])
    assert os.path.isfile(out) and open(out, encoding="utf-8").read() == pk_vhd

    gen_no_vhdl = GN.Generator("no_vhdl", "No VHDL", "m", "m.v", ["a"], str(tmp_path))
    with pytest.raises(GN.GeneratorError):
        GN.vhdl_generic_map(gen_no_vhdl, {})
