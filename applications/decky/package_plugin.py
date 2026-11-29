"""Build and verify the Decky release component from a clean Mate checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "packaging/release"))
from identity import checkout
from release import CATALOG, canonical, digest, load, record

WHEEL = "https://files.pythonhosted.org/packages/d2/fc/c0a3f4c4eaa5a22fbef91713474666e13d0ea2a69c84532579490a9f2cc8/dbus_next-0.2.3-py3-none-any.whl"
WHEEL_SHA = "58948f9aff9db08316734c0be2a120f6dc502124d9642f55e90ac82ffb16a18b"
PREFIX = "cec-injector-mate/"


def wheel_files(cache):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / "dbus_next-0.2.3.whl"
    if not path.exists():
        with urllib.request.urlopen(WHEEL, timeout=30) as response:
            data = response.read(1024 * 1024)
        if hashlib.sha256(data).hexdigest() != WHEEL_SHA:
            raise ValueError("Untrusted D-Bus client wheel")
        path.write_bytes(data)
    if digest(path) != WHEEL_SHA:
        raise ValueError("Incorrect cached wheel digest")
    with zipfile.ZipFile(path) as wheel:
        files = {"py_modules/" + n: wheel.read(n) for n in wheel.namelist()
                 if n.startswith("dbus_next/") and n.endswith(".py")}
        files["licenses/dbus-next.txt"] = wheel.read("dbus_next-0.2.3.dist-info/LICENSE")
    # The embedded Loader lacks ElementTree. The fixed Mate interface uses no
    # XML introspection. Defer only this upstream optional API and annotations.
    direct_import = b"import xml.etree.ElementTree as ET"
    for module in ("introspection", "proxy_object", "message_bus", "aio/proxy_object", "glib/proxy_object"):
        name = "py_modules/dbus_next/" + module + ".py"
        if files[name].count(direct_import) != 1:
            raise ValueError("Unexpected dbus-next XML import")
        files[name] = b"from __future__ import annotations\n" + files[name].replace(
            direct_import, b"from dbus_next._private import lazy_etree as ET")
    files["py_modules/dbus_next/_private/lazy_etree.py"] = (HERE / "packaging/lazy_etree.py").read_bytes()
    return files


def payload(identity, cache):
    installed = HERE / "node_modules/@decky/api"
    corresponding = ROOT / "third_party/decky-api-1.1.3"
    for directory in (installed, corresponding):
        if not (directory / "src").is_dir():
            raise ValueError("Missing Decky API corresponding source")
    def materials(directory):
        return {p.relative_to(directory): p.read_bytes() for p in
                [directory / "LICENSE", directory / "package.json", *(directory / "src").rglob("*")] if p.is_file()}
    if materials(installed) != materials(corresponding):
        raise ValueError("Decky API corresponding source differs from locked package")
    files = wheel_files(cache)
    metadata = load(HERE / "plugin.json")
    if metadata["flags"] != [] or metadata["api_version"] != 1:
        raise ValueError("Unexpected Loader privileges or API")
    files["plugin.json"] = canonical(metadata)
    files["package.json"] = canonical({"name": "cec-injector-mate", "type": "module",
                                       "version": identity["version"], "source_sha": identity["source_sha"]})
    files["product.json"] = canonical(identity)
    names = {"LICENSE": ROOT / "LICENSE", "licenses/template.txt": HERE / "TEMPLATE-LICENSE",
             "licenses/decky-api.txt": HERE / "node_modules/@decky/api/LICENSE",
             "licenses/tslib.txt": HERE / "node_modules/tslib/LICENSE.txt"}
    for name in ("main.py", "py_modules/mate_decky/client.py", "py_modules/mate_decky/contract.py", "py_modules/mate_decky/diagnostics.py"):
        names[name] = HERE / name
    files.update({name: path.read_bytes() for name, path in names.items()})
    js = (HERE / "dist/index.js").read_bytes()
    if js.count(b"__MATE_PACKAGED_VERSION__") != 1:
        raise ValueError("Invalid frontend version placeholder")
    files["dist/index.js"] = js.replace(b"__MATE_PACKAGED_VERSION__", identity["version"].encode()).split(b"//# sourceMappingURL=")[0]
    if any(b"PRIVATE KEY-----" in data for data in files.values()):
        raise ValueError("Private key marker in payload")
    return {PREFIX + name: data for name, data in files.items()}


def validate(path, expected):
    with zipfile.ZipFile(path) as archive:
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError("Unexpected, duplicate or missing ZIP entry")
        for entry in archive.infolist():
            if (entry.external_attr >> 16 != 0o100644 or entry.file_size != len(expected[entry.filename])
                    or archive.read(entry) != expected[entry.filename]):
                raise ValueError("Component content or mode mismatch: " + entry.filename)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--tag")
    args = parser.parse_args()
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError("Package from a clean checkout")
    identity = checkout(args.tag)
    subprocess.run(["corepack", "pnpm", "install", "--frozen-lockfile"], cwd=HERE, check=True)
    subprocess.run(["corepack", "pnpm", "build"], cwd=HERE, check=True)
    files = payload(identity, ROOT / "build/decky-cache")
    row = next(r for r in load(CATALOG)["distributions"] if r["id"] == "steamos-x86_64-decky")
    path = args.output / row["components"]["decky"].format(version=identity["version"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_STORED)
    validate(path, files)
    provenance = {"recipe": "applications/decky/package_plugin.py", "inputs": {
        "pnpm_lock_sha256": digest(HERE / "pnpm-lock.yaml"), "dbus_next_wheel_sha256": WHEEL_SHA,
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
        "pnpm": load(HERE / "package.json")["packageManager"]}}
    meta = record(path, identity, row["id"], "decky", provenance)
    Path(str(path) + ".record.json").write_bytes(canonical(meta))
    print(path, meta["size"], meta["sha256"])


if __name__ == "__main__":
    main()
