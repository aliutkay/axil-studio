"""Register map templates (axil_studio/core/regtemplate.py): a register map resolved per IP instance
(owner decision 2026-12-17, HDL Generator model)."""

import itertools
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from axil_studio.core import axilgen as G           # noqa: E402
from axil_studio.core import axilgen_vhdl as GV     # noqa: E402
from axil_studio.core import regtemplate as T       # noqa: E402

GPIO_TEMPLATE = os.path.join(ROOT, "ips", "axilgpio", "core", "axilgpio_regs.regspec.json")


def gpio_reference(nout, nin, default_output, module="axilgpio_regs"):
    """The GPIO pilot's register map as it was written in Python before the template (step 3.3b,
    proven equal to axilgpio.v at the transaction level): the template must give exactly this."""
    F, R = G.FieldSpec, G.RegSpec
    regs = [
        R("LOAD", 0x00, "Output data", fields=[F("GPIO", 0, nout, "RW", default_output & ((1 << nout) - 1))]),
        R("SET", 0x04, "Set the outputs written 1", alias="LOAD", fields=[F("GPIO", 0, nout, "W1S")]),
        R("CLEAR", 0x08, "Clear the outputs written 1", alias="LOAD", fields=[F("GPIO", 0, nout, "W1C")]),
        R("TOGGLE", 0x0C, "Toggle the outputs written 1", alias="LOAD", fields=[F("GPIO", 0, nout, "W1T")]),
    ]
    if nin:
        regs += [
            R("INDATA", 0x10, "Input data (two-clock synchronizer)", fields=[F("PINS", 0, nin, "RO")]),
            R("CHANGED", 0x14, "Inputs that changed; write 1 to clear",
              fields=[F("TGL", 0, nin, "W1C", irq=True, intr_type="bothedge", hw="rw", irq_enable="MASK.EN")]),
            R("MASK", 0x18, "Interrupt enables of the CHANGED flags", fields=[F("EN", 0, nin, "RW", 0)]),
            R("ACTIVE", 0x1C, "CHANGED flags that interrupt (MASK & CHANGED)", fields=[F("ACT", 0, nin, "RO")]),
        ]
    else:
        for i, (name, kind) in enumerate((("LOAD", "RW"), ("SET", "W1S"), ("CLEAR", "W1C"), ("TOGGLE", "W1T"))):
            regs.append(R(f"{name}_ALT", 0x10 + 4 * i, f"{name} repeated (no inputs)", alias="LOAD",
                          fields=[F("GPIO", 0, nout, kind)]))
    return G.ModuleSpec(module, "GPIO register map (ZipCPU axilgpio.v)", regs, False, "1.0.0")


def gpio_template():
    with open(GPIO_TEMPLATE, encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------------ GPIO pilot
# the product, plus the parameter sets of the pilot's proofs (teq_gpio.PARAM_SETS, v5_gpio): an equal
# map gives byte-identical HDL, so those proofs hold for the template
@pytest.mark.parametrize("nout,nin,dflt", list(itertools.product(
    [1, 2, 8, 17, 30, 32], [0, 1, 5, 16, 32], [0, 0x1234, 0xA5A5A5A5, 0xFFFFFFFF]))
    + [(30, 5, 0x1234), (30, 5, 0), (32, 0, 0xA5A5A5A5), (8, 32, 0xA5), (1, 1, 1)])
def test_gpio_template_equals_pilot_map(nout, nin, dflt):
    spec, vals = T.elaborate(gpio_template(), {"NOUT": nout, "NIN": nin, "DEFAULT_OUTPUT": dflt})
    ref = gpio_reference(nout, nin, dflt)
    assert spec.to_dict() == ref.to_dict()
    assert G.gen_verilog(spec) == G.gen_verilog(ref)
    assert vals == {"NOUT": nout, "NIN": nin, "DEFAULT_OUTPUT": dflt}


def test_gpio_regspec_uses_the_template():
    sys.path.insert(0, os.path.join(ROOT, "ips", "axilgpio", "core"))
    import gpio_regspec as GR
    for nout, nin, dflt in ((30, 5, 0), (32, 0, 0xA5A5A5A5), (1, 1, 1)):
        assert GR.gpio_spec(nout, nin, dflt).to_dict() == gpio_reference(nout, nin, dflt).to_dict()


def test_gpio_template_defaults_and_vhdl():
    spec, vals = T.elaborate(gpio_template(), module="gpio0_regs")
    assert vals == {"NOUT": 30, "NIN": 5, "DEFAULT_OUTPUT": 0}
    assert spec.module == "gpio0_regs"
    assert "entity gpio0_regs is" in GV.gen_vhdl(spec)


@pytest.mark.parametrize("values,msg", [
    ({"NOUT": 0}, "outside 1..32"), ({"NIN": 33}, "outside 0..32"), ({"FOO": 1}, "Unknown"),
    ({"NOUT": "x"}, "integer"), ({"DEFAULT_OUTPUT": 1 << 32}, "outside")])
def test_gpio_template_rejects_bad_values(values, msg):
    with pytest.raises(G.SpecError, match=msg):
        T.elaborate(gpio_template(), values)


# ------------------------------------------------------------------ arrays (multi-channel IP)
def channels_template():
    return {"format": G.SPEC_FORMAT, "version": 1, "module": "mch_regs", "desc": "{N_CH}-channel block",
            "parameters": [{"name": "N_CH", "min": 0, "max": 8, "default": 2},
                           {"name": "W", "min": 1, "max": 32, "default": 12},
                           {"name": "HAS_STAT", "type": "bool", "default": True}],
            "registers": [
                {"name": "ID", "offset": "0x00", "fields": [{"name": "N", "lsb": 0, "width": 8, "kind": "CONST",
                                                             "reset": "N_CH"}]},
                {"name": "CH{i}_CTRL", "offset": "0x10", "count": "N_CH", "stride": "0x10",
                 "desc": "Channel {i} control",
                 "fields": [{"name": "LEVEL", "lsb": 0, "width": "W", "kind": "RW", "reset": "i + 1"}]},
                {"name": "CH{i}_STAT", "offset": "0x14", "count": "N_CH", "stride": "0x10", "if": "HAS_STAT",
                 "fields": [{"name": "BUSY", "lsb": 0, "width": 1, "kind": "RO"},
                            {"name": "ERR", "lsb": 1, "width": 1, "kind": "W1C", "if": "W > 8"}]},
            ]}


def test_array_of_channels():
    spec, _ = T.elaborate(channels_template(), {"N_CH": 3, "W": 16})
    regs = {r.name: r for r in spec.regs}
    assert [r.name for r in spec.regs] == ["ID", "CH0_CTRL", "CH0_STAT", "CH1_CTRL", "CH1_STAT", "CH2_CTRL",
                                           "CH2_STAT"]
    assert [regs[f"CH{i}_CTRL"].offset for i in range(3)] == [0x10, 0x20, 0x30]
    assert [regs[f"CH{i}_STAT"].offset for i in range(3)] == [0x14, 0x24, 0x34]
    assert [regs[f"CH{i}_CTRL"].fields[0].reset for i in range(3)] == [1, 2, 3]
    assert regs["CH1_CTRL"].fields[0].width == 16 and regs["CH1_CTRL"].desc == "Channel 1 control"
    assert regs["ID"].fields[0].reset == 3
    assert [f.name for f in regs["CH0_STAT"].fields] == ["BUSY", "ERR"]
    assert spec.desc == "3-channel block"
    GV.gen_vhdl(spec)           # every elaborated map is a valid map for the VHDL generator


def test_array_conditions_and_bool():
    spec, vals = T.elaborate(channels_template(), {"N_CH": 1, "W": 8, "HAS_STAT": "false"})
    assert [r.name for r in spec.regs] == ["ID", "CH0_CTRL"]
    assert vals["HAS_STAT"] == 0
    spec, _ = T.elaborate(channels_template(), {"N_CH": 2, "W": 4})
    assert [f.name for f in spec.regs[2].fields] == ["BUSY"]        # ERR only when W > 8
    spec, _ = T.elaborate(channels_template(), {"N_CH": 0})
    assert [r.name for r in spec.regs] == ["ID"]


def test_overlap_after_elaboration_is_reported():
    t = channels_template()
    t["registers"][1]["stride"] = "4"          # CH1_CTRL lands on CH0_STAT
    with pytest.raises(G.SpecError):
        T.elaborate(t, {"N_CH": 2})


# ------------------------------------------------------------------ plain maps and expressions
def test_plain_register_map_is_unchanged():
    import axilgen_v5 as V5
    for name, spec in V5.SPECS.items():
        d = spec.to_dict()
        assert not T.is_template(d), name
        out, vals = T.elaborate(d)
        assert vals == {} and out.to_dict() == d, name


@pytest.mark.parametrize("expr", ["__import__('os')", "N.real", "open('x')", "[1][0]", "N ** 2", "'a'",
                                  "1.5", "lambda: 1", "UNKNOWN + 1"])
def test_expressions_are_restricted(expr):
    with pytest.raises(G.SpecError):
        T.evaluate(expr, {"N": 3}, "test")


@pytest.mark.parametrize("expr,value", [("N", 3), ("0x10 + N * 4", 28), ("(1 << N) - 1", 7), ("N > 2", 1),
                                        ("N == 0 or N == 3", 1), ("max(N, 8)", 8), ("1 if N else 2", 1),
                                        ("~N & 0xF", 12), ("N // 2", 1), ("not N", 0)])
def test_expressions(expr, value):
    assert T.evaluate(expr, {"N": 3}) == value


def test_parameter_definitions_checked():
    base = {"format": G.SPEC_FORMAT, "registers": []}
    for params, msg in ([{"name": "1X"}], "name"), ([{"name": "A"}, {"name": "A"}], "twice"), \
            ([{"name": "A", "min": 4, "max": 2}], "above"), ([{"name": "A", "min": 0, "max": 2, "default": 5}],
                                                              "outside"), \
            ([{"name": "A", "type": "float"}], "type"), ([{"name": "i"}], "reserved"):
        with pytest.raises(G.SpecError, match=msg):
            T.parameters(dict(base, parameters=params))
