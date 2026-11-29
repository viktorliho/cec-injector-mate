#!/usr/bin/env python3
"""Audit trusted build outputs in the isolated, native Debian builder."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

root, output = map(Path, sys.argv[1:])
root = root.resolve()
environment = dict(os.environ, LC_ALL="C")
environment.pop("LD_LIBRARY_PATH", None)
environment.pop("LD_PRELOAD", None)


def run(*args):
    return subprocess.check_output(args, text=True, env=environment)


def inspect(path):
    headers = run("readelf", "-Whl", path)
    dynamic = run("readelf", "-Wd", path)
    versions = run("readelf", "-WV", path).partition("Version needs section")[2]
    machine = re.search(r"Machine:\s*(.*)", headers)[1]
    if "X86-64" not in machine:
        raise ValueError(f"unexpected architecture: {machine}")
    interpreter = re.findall(r"Requesting program interpreter: (.*?)\]", headers)
    if interpreter and interpreter != ["/lib64/ld-linux-x86-64.so.2"]:
        raise ValueError(f"unexpected interpreter: {interpreter}")
    entries = {tag: re.findall(r"\(" + tag + r"\).*?\[(.*?)\]", dynamic)
               for tag in ("NEEDED", "SONAME", "RPATH", "RUNPATH")}
    if any("/" in name for name in entries["NEEDED"]):
        raise ValueError(f"non-SONAME dependency: {path}")
    expected = {"cec-injector-mate": ["$ORIGIN/../lib"], "libcec.so.7": ["$ORIGIN"]}
    if entries["RPATH"] + entries["RUNPATH"] != expected.get(path.name, []):
        raise ValueError(f"unexpected search path: {path}")
    closure = {}
    for line in run("ldd", path).splitlines():
        item = line.strip().split(" (0x")[0]
        if item.startswith("linux-vdso"):
            continue
        name, _, resolved = item.partition(" => ")
        target = Path(resolved or name)
        if not target.is_absolute() or not target.is_file() or "libQt" in item:
            raise ValueError(f"unexpected dependency: {item}")
        target = target.resolve()
        if resolved and (root / "lib" / name).is_file() and target != root / "lib" / name:
            raise ValueError(f"private library resolved outside payload: {name}")
        if target.is_relative_to(root):
            location = str(target.relative_to(root))
        elif target.is_relative_to("/usr/lib") or target.is_relative_to("/lib"):
            location = str(target)
        else:
            raise ValueError(f"non-runtime location: {target}")
        closure[Path(name).name] = location
    return {"architecture": machine, "interpreter": interpreter, **entries,
            "imported_versions": sorted(set(re.findall(r"Name: ((?:GLIBC|GLIBCXX|CXXABI)_[\w.]+)", versions))),
            "closure": closure}


reports = {}
for file in sorted(root.rglob("*")):
    if file.is_file():
        with file.open("rb") as stream:
            if stream.read(4) == b"\x7fELF":
                reports[str(file.relative_to(root))] = inspect(file)
if set(reports) != {"bin/cec-injector-mate", "lib/libcec.so.7", "lib/libp8-platform.so.2"}:
    sys.exit("unexpected shipped ELF set")
(output / "abi.json").write_text(json.dumps(reports, indent=2, sort_keys=True) + "\n")
with (output / "abi.txt").open("w") as stream:
    for name, report in reports.items():
        print(name, file=stream)
        for key, values in report.items():
            if isinstance(values, dict):
                values = [f"{k} => {v}" for k, v in sorted(values.items())]
            print(f"  {key}: " + (", ".join(values) if isinstance(values, list) else values), file=stream)
