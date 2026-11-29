"""Build the offline SteamOS kit from independently produced component records."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import zipfile

from identity import ROOT, checkout
from release import CATALOG, canonical, load, record, regular, require, verify_decky_identity, verify_signature

DIST = "steamos-x86_64-decky"
INSTALLER = ROOT / "packaging/steamos/installer"
ROLES = ("runtime", "source", "decky")


GUIDE = "packaging/steamos/installer/README.md"
ENTRY = "packaging/steamos/installer/mate-install.py"
DESKTOP = "packaging/steamos/installer/Install Mate.desktop"
NATIVE_NOTICES = {"bundle/licenses/" + n for n in
                  ("GPL-2","GPL-3","Mate-LICENSE","THIRD_PARTY.md","libCEC-LICENSE","libCEC-copyright","p8-LICENSE","p8-copyright")}
SOURCE_FILES = {"source/mate/" + n for n in (GUIDE, ENTRY, DESKTOP, "LICENSE", "THIRD_PARTY.md",
                "packaging/release/identity.py", "packaging/linux/debian12/build-bundle.sh",
                "third_party/libcec/libcec-7.1.1-project-adapter-v1.patch")}
SOURCE_FILES.update(("source/libcec/LICENSE.md","source/p8-platform/LICENSE.md"))


def archive_files(path, required):
    files = {}
    total = 0
    with subprocess.Popen(["zstd","-dc",path], stdout=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout,mode="r|") as archive:
                for entry in archive:
                    total += entry.size
                    require(total <= 256*1024**2,"Oversized producer archive")
                    if entry.name in required:
                        require(entry.isfile() and 0 < entry.size <= 2*1024**2 and entry.name not in files,
                                "Invalid required archive file " + entry.name)
                        files[entry.name] = archive.extractfile(entry).read()
            padding = proc.stdout.read(32769)
            require(len(padding)<=32768 and not padding.strip(b"\0") and proc.wait()==0,"Trailing producer archive data")
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
    require(set(files)==required, "Missing producer materials: " + ", ".join(sorted(required-set(files))))
    return files


def build(native, frontend, output, identity, signatures=None, key=None):
    row = next(r for r in load(CATALOG)["distributions"] if r["id"] == DIST)
    names = {role: pattern.format(**identity) for role, pattern in row["components"].items()}
    assets = {}
    components = {}
    for role in ROLES:
        directory = frontend if role == "decky" else native
        path = regular(directory / names[role])
        receipt = load(regular(directory / (path.name + ".record.json")))
        require(receipt == record(path, identity, DIST, role, receipt["provenance"]), "Invalid producer record: " + role)
        assets[path.name] = path.read_bytes()
        components[role] = receipt
    native_files = archive_files(native/names["runtime"], NATIVE_NOTICES | {"bundle/MANIFEST.txt"})
    embedded = [json.loads(line.removeprefix("Product identity: ")) for line in
                native_files["bundle/MANIFEST.txt"].decode().splitlines() if line.startswith("Product identity: ")]
    require(embedded == [identity], "Wrong embedded runtime identity")
    source = archive_files(native/names["source"],SOURCE_FILES)
    marker = ('archived_sha = "' + identity["source_sha"] + '"').encode()
    require(marker in source["source/mate/packaging/release/identity.py"], "Wrong corresponding-source revision")
    plugin = frontend / names["decky"]
    verify_decky_identity(plugin, identity)
    with zipfile.ZipFile(plugin) as archive:
        for name in ("LICENSE", "licenses/template.txt", "licenses/decky-api.txt", "licenses/tslib.txt", "licenses/dbus-next.txt"):
            require(archive.read("cec-injector-mate/" + name).strip(), "Missing Decky notice " + name)
    for name in (ENTRY, DESKTOP, "LICENSE", "THIRD_PARTY.md", GUIDE):
        require(source["source/mate/"+name] == (ROOT/name).read_bytes(), "Installer checkout differs from source component: " + name)
    assets.update({Path(n).name: source["source/mate/"+n] for n in (ENTRY,DESKTOP)})
    if identity["channel"] == "development":
        assets["Install Mate.desktop"] = assets["Install Mate.desktop"].replace(b"'menu', '--kit'", b"'menu', '--development', '--kit'")
    assets["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    assets["THIRD_PARTY.md"] = (ROOT / "THIRD_PARTY.md").read_bytes()
    guide = (INSTALLER / "README.md").read_bytes()
    require(all(word in guide for word in (b"Install Mate.desktop",b"install-frontend",b"uninstall",b"purge",b"recover")),
            "Incomplete Desktop Mode installation guide")
    assets[names["guide"]] = guide
    inventory = dict(schema=1, **identity, distribution=DIST, compatibility=row["compatibility"],
                     components=components, files={n: hashlib.sha256(b).hexdigest() for n,b in assets.items()})
    assets["kit.json"] = canonical(inventory)
    if signatures:
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("kit.json","mate-install.py"):
                message = Path(tmp)/name
                message.write_bytes(assets[name])
                signature = signatures/(name + ".sig")
                verify_signature(message, signature, key)
                assets[name + ".sig"] = signature.read_bytes()
    provenance = {"recipe": "packaging/release/kit.py", "inputs": {role: r["sha256"] for role,r in components.items()}}
    require(not output.exists(), "Expected a fresh kit output directory")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        with tarfile.open(Path(tmp) / "kit.tar", "w", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in sorted(assets.items()):
                item = tarfile.TarInfo("CEC Injector Mate/" + name)
                item.mode = 0o755 if name == "Install Mate.desktop" else 0o644
                item.size = len(data)
                archive.addfile(item, io.BytesIO(data))
        subprocess.run(["zstd", "-q", "-19", "-T1", Path(tmp)/"kit.tar", "-o", stage/names["installer"]], check=True)
        (stage/names["guide"]).write_bytes(guide)
        for role in ("installer", "guide"):
            path = stage/names[role]
            (stage/(path.name + ".record.json")).write_bytes(canonical(record(path, identity, DIST, role, provenance)))
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("native", "frontend", "output"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--tag")
    parser.add_argument("--signatures", type=Path)
    parser.add_argument("--trusted-key", type=Path)
    args = parser.parse_args()
    if bool(args.signatures) != bool(args.trusted_key):
        parser.error("Signatures require an independently trusted verification key")
    if subprocess.check_output(["git","status","--porcelain"], cwd=ROOT):
        parser.error("Assemble product components from a clean checkout")
    build(args.native, args.frontend, args.output, checkout(args.tag), args.signatures, args.trusted_key)
