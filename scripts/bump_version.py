#!/usr/bin/env python3
"""Raise AXIL Studio's version by 0.0.1 (axil_studio/__init__.py, APP_VERSION).

    python scripts/bump_version.py           # always bumps: 0.1.1 -> 0.1.2
    python scripts/bump_version.py --hook    # from .githooks/pre-commit: bumps only when a
                                             # staged path is an application path
                                             # (axil_studio/, studio.py, ips/, hdl/,
                                             # generators/, interfaces/, requirements.txt),
                                             # excluding docs/, tests/, .github/, .githooks/,
                                             # scripts/, examples/, and any *.md file;
                                             # skipped when APP_VERSION is already staged.
"""

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INIT = os.path.join(ROOT, "axil_studio", "__init__.py")
PATTERN = re.compile(r'^APP_VERSION = "(\d+)\.(\d+)\.(\d+)"', re.M)

APP_FILES = ("studio.py", "requirements.txt")
APP_PREFIXES = ("axil_studio/", "ips/", "hdl/", "generators/", "interfaces/")
NON_APP_PREFIXES = ("docs/", "tests/", ".github/", ".githooks/", "scripts/", "examples/")


def is_app_path(path):
    """Return True if a repository-relative path should bump APP_VERSION."""
    norm = path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return False
    if norm.lower().endswith((".md", ".log")):
        return False
    if norm.startswith(NON_APP_PREFIXES):
        return False
    return norm in APP_FILES or norm.startswith(APP_PREFIXES)


def staged_paths():
    """Return repository-relative staged paths for the pending commit."""
    out = subprocess.run(
        ["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def staged_version_change():
    diff = subprocess.run(["git", "diff", "--cached", "-U0", "--", INIT], cwd=ROOT,
                          capture_output=True, text=True).stdout
    return any(line.startswith("+APP_VERSION") for line in diff.splitlines())


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    hook = "--hook" in args
    if hook:
        if staged_version_change():
            return 0
        if not any(is_app_path(p) for p in staged_paths()):
            return 0
    with open(INIT, encoding="utf-8") as fh:
        text = fh.read()
    m = PATTERN.search(text)
    if not m:
        print("APP_VERSION bulunamadı", file=sys.stderr)
        return 1
    major, minor, patch = (int(x) for x in m.groups())
    new = f"{major}.{minor}.{patch + 1}"
    text = text[:m.start()] + f'APP_VERSION = "{new}"' + text[m.end():]
    with open(INIT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    if hook:
        subprocess.run(["git", "add", "--", INIT], cwd=ROOT, check=True)
    print(f"AXIL Studio sürümü: {'.'.join(m.groups())} -> {new}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
