"""Open an HDL generator's window for a block and keep its result in the project: used by the HDL
Generator and by the System Builder (IP settings of an instance)."""

import json
import os
import tempfile

from PySide6.QtCore import QProcess, QProcessEnvironment

from axil_studio.core import generators as GN
from axil_studio.i18n import language, tr


def discover(ctx):
    """({id: Generator}, [errors]) for the open project's libraries and the settings folders."""
    from axil_studio.interfaces.host import settings_folders
    libs = [lib.path for lib in getattr(ctx, "libraries", []) if getattr(lib, "path", None)]
    return GN.discover(settings_folders(), libs)


def start(parent, project, gens, name, done, failed):
    """Start the generator window of block `name` (an instance; for an IP configured as a whole, any of
    its instances or the IP). When it closes with OK, `done(row_name, generator_id, result, free)` is
    called; `failed(text)` on errors. Returns the QProcess (None when there is nothing to configure)."""
    row = GN.row_of(project, name, gens)
    if row is None:
        return None
    gen = gens.get(row[1])
    if gen is None:
        failed(tr("Generator '{0}' not found.").format(row[1]))
        return None
    tmp = tempfile.mkdtemp(prefix="axilgen_")
    fin, fout = os.path.join(tmp, "in.json"), os.path.join(tmp, "out.json")
    with open(fin, "w", encoding="utf-8") as fh:
        json.dump(GN.request(project, row[0], gen), fh)
    argv, env = GN.app_command(gen, fin, fout, False, language())
    p = QProcess(parent)
    p.setWorkingDirectory(gen.folder)
    penv = QProcessEnvironment.systemEnvironment()
    penv.insert("PYTHONPATH", env["PYTHONPATH"])
    p.setProcessEnvironment(penv)

    def finished(code, _status):
        err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
        if code == GN.CANCELLED:
            return
        try:
            if code != 0:
                raise GN.GeneratorError(err or tr("exit code {0}").format(code))
            res = GN.read_result(fout)
        except (OSError, ValueError) as exc:
            failed(tr("{0}: the generator failed: {1}").format(row[0], exc))
            return
        done(row[0], row[1], res, row[2] == "block")

    p.finished.connect(finished)
    p.start(argv[0], argv[1:])
    return p
