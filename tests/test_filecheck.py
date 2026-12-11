"""Damaged or hand-edited files are refused when read, never half-loaded (wrong types failing on every
redraw) and never left to hang the program (a huge bit field made a mask of millions of bits)."""
import copy
import json
import os
import time

import pytest

from axil_studio.core import cheader
from axil_studio.core.axilgen import ModuleSpec
from axil_studio.core.library import IPLibrary
from axil_studio.core.model import Project, write_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "cmd_seq_rs485", "rs485_terminal.axproj.json")


def _data():
    with open(DEMO, encoding="utf-8") as fh:
        return json.load(fh)


def _first_field(d):
    return next(f for ip in d["ips"] for r in ip["registers"] for f in r["fields"])


@pytest.mark.parametrize("key, value", [("width", 2 ** 40), ("lsb", 2 ** 40), ("lsb", 31), ("width", 0),
                                        ("lsb", -1), ("width", "x")])
def test_bad_bit_field_is_refused_quickly(key, value):
    d = _data()
    f = _first_field(d)
    f[key] = value
    if key == "lsb" and value == 31:
        f["width"] = 2                       # bits 31…32: past the register
    t0 = time.time()
    with pytest.raises(ValueError):
        Project.from_data(d)
    assert time.time() - t0 < 2


@pytest.mark.parametrize("mutate", [
    lambda d: d["instances"][0].__setitem__("name", 5),
    lambda d: d["ips"][0].__setitem__("name", ["x"]),
    lambda d: d.__setitem__("instances", None),
    lambda d: d.__setitem__("interconnect", 3),
    lambda d: d["ips"][0]["registers"][0].__setitem__("offset", 2 ** 40),
    lambda d: d["ips"][0]["registers"][0].pop("offset"),
    lambda d: d["instances"][0].__setitem__("children", [{"name": 1}]),
])
def test_wrong_shapes_are_refused_with_a_readable_error(mutate):
    d = _data()
    mutate(d)
    with pytest.raises(ValueError) as exc:
        Project.from_data(d)
    assert str(exc.value)


def test_good_files_still_load_and_work():
    p = Project.from_data(_data())
    assert cheader.gen_system_header(p)
    d = copy.deepcopy(_data())
    d["address_map"] = {"start": "junk"}          # a bad setting falls back to its default
    Project.from_data(d)


def test_library_and_regspec_check_the_bit_fields(tmp_path):
    lib = os.path.join(ROOT, "ips", "axilgpio", "axilgpio.axlib.json")
    with open(lib, encoding="utf-8") as fh:
        d = json.load(fh)
    ip = d["entries"][0]["ip"]
    ip["registers"][0]["fields"][0]["width"] = 10 ** 9
    bad = tmp_path / "bad.axlib.json"
    bad.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ValueError):
        IPLibrary.load(str(bad))
    spec = os.path.join(ROOT, "tests", "data", "ip", "example_ip_axil.regspec.json")
    with open(spec, encoding="utf-8") as fh:
        s = json.load(fh)
    s["registers"][0]["fields"][0]["lsb"] = 99
    bad = tmp_path / "bad.regspec.json"
    bad.write_text(json.dumps(s), encoding="utf-8")
    with pytest.raises(ValueError):
        ModuleSpec.load(str(bad))


def test_write_text_never_leaves_a_half_file(tmp_path, monkeypatch):
    path = tmp_path / "prog.s"
    write_text(str(path), "old\n")

    class Boom(Exception):
        pass

    real = os.replace

    def fail(*_a):
        raise Boom()
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(Boom):
        write_text(str(path), "new text that is never finished\n")
    monkeypatch.setattr(os, "replace", real)
    assert path.read_text() == "old\n"
    assert [p.name for p in tmp_path.iterdir()] == ["prog.s"]      # no temporary file left
