#!/usr/bin/env python3
"""Stage canonical helpers and verify the closed SteamOS payload inventory."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import stat

PROFILE = "steamos-x86_64-headless-v1"
INDEX = "inventory.json"
HELPERS = (
    "install.sh", "uninstall.sh", "repair-installed.sh", "runtime-config-file.sh",
    "steamos-preservation.sh", "generate-device-access-rule.sh",
    "generate-remote-wake-rule.sh", "generate-polkit-rule.sh", "headless-payload.py",
)
ENTRY_POINTS = ("readiness", "health-check", "diagnostics", "frontend-health")
TEMPLATES = ("config.conf", "org.cecinjector.Mate.conf", "cec-injector-mate.service.in",
             "cec-injector-mate-boot.service.in")
KEEP = ("cec-injector-mate.conf", "cec-injector-mate-config-only.conf")
ELFS = ("bin/cec-injector-mate", "lib/libcec.so.7", "lib/libp8-platform.so.2")


def packaging_files():
    for name in HELPERS + tuple(entry + ".sh" for entry in ENTRY_POINTS):
        yield "installation/linux/" + name, "linux/" + name, 0o755
    for name in ENTRY_POINTS:
        yield "libexec/" + name, "linux/" + name + ".sh", 0o755
    for directory, names in (("linux", TEMPLATES), ("steamos", KEEP)):
        for name in names:
            source = directory + "/" + name
            yield "installation/" + source, source, 0o644


def inventory(root):
    modes = {name: mode for name, _, mode in packaging_files()}
    modes.update({name: 0o644 for name in ("MANIFEST.txt", INDEX, "packages.tsv", *ELFS)})
    modes[ELFS[0]] = 0o755
    for name in ("Mate-LICENSE", "THIRD_PARTY.md", "libCEC-LICENSE", "p8-LICENSE",
                 "libCEC-copyright", "p8-copyright", "GPL-2", "GPL-3"):
        modes["licenses/" + name] = 0o644
    directories = {str(p) for name in modes for p in Path(name).parents} - {"."}
    seen = set()
    hashes = {}
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if name in directories and mode == stat.S_IFDIR | 0o755:
            continue
        if name not in modes or mode != stat.S_IFREG | modes[name]:
            raise ValueError(f"unexpected path, type or mode: {name}")
        seen.add(name)
        if name != INDEX:
            hashes[name] = {"mode": oct(modes[name]), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    if seen != set(modes):
        raise ValueError(f"missing payload files: {sorted(set(modes) - seen)}")
    if platform.machine() != "x86_64":
        raise ValueError("requires x86_64")
    for name in ELFS:
        header = (root / name).read_bytes()[:20]
        if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\x00":
            raise ValueError(f"expected ELF64 little-endian x86-64: {name}")
    if [s for s in (root / "MANIFEST.txt").read_text().splitlines()
            if s.startswith("Bundle profile:")] != ["Bundle profile: " + PROFILE]:
        raise ValueError("incorrect bundle profile")
    return {"profile": PROFILE, "files": hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("stage", "index", "verify"))
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    root = args.bundle
    index = root / INDEX
    if args.operation == "stage":
        packaging = Path(__file__).resolve().parent.parent
        for name, source, mode in packaging_files():
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(packaging / source, dest)
            dest.chmod(mode)
        return
    if args.operation == "index":
        index.touch(exist_ok=False)
    expected = json.dumps(inventory(root), indent=2, sort_keys=True) + "\n"
    if args.operation == "index":
        index.write_text(expected)
    elif index.read_bytes() != expected.encode():
        raise ValueError("inventory mismatch")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
