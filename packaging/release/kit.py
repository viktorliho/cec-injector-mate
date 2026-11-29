"""Build the offline SteamOS kit from independently produced component records."""
import argparse
import hashlib
import io
import importlib.util
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import zipfile

import desktop
from identity import ROOT, checkout
from release import CATALOG, canonical, load, record, regular, require, stream_hash, unique, verify_decky_identity, verify_signature

DIST = "steamos-x86_64-decky"
INSTALLER = ROOT / "packaging/steamos/installer"
ROLES = ("runtime", "source", "decky")


GUIDE = "packaging/steamos/installer/README.md"
ENTRY = "packaging/steamos/installer/mate-install.py"
DESKTOP = "packaging/steamos/installer/Install Mate.desktop"
NATIVE_NOTICES = {"bundle/licenses/" + n for n in
                  ("GPL-2","GPL-3","Mate-LICENSE","THIRD_PARTY.md","libCEC-LICENSE","libCEC-copyright","p8-LICENSE","p8-copyright")}
SOURCE_FILES = {"source/mate/" + n for n in (GUIDE, ENTRY, DESKTOP, "LICENSE", "THIRD_PARTY.md",
                "packaging/release/desktop.py", "packaging/steamos/installer/desktop-entry.py",
                "packaging/steamos/installer/verify-first-install.py", "packaging/release/identity.py", "packaging/linux/debian12/build-bundle.sh",
                "third_party/libcec/libcec-7.1.1-project-adapter-v1.patch", "third_party/libcec/steamos-without-adl.patch")}
SOURCE_FILES.update("source/mate/third_party/decky-api-1.1.3/" + name for name in
                    ("LICENSE", "package.json", "src/index.ts", "src/types.ts", "src/types.d.ts"))
SOURCE_FILES.update(("source/libcec/LICENSE.md","source/p8-platform/LICENSE.md"))


def archive_files(path, required):
    files = {}
    total = 0
    with subprocess.Popen(["zstd","-dc",path], stdout=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout,mode="r|") as archive:
                for entry in archive:
                    require("src/libcec/platform/adl" not in entry.name and Path(entry.name).name.lower() not in
                            {"adl_sdk.h","adl_defines.h","adl_structures.h"},
                            "Historical ADL directory in corresponding source")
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


def installer_contract():
    # Load only the reviewed checkout. Never import a producer archive.
    spec = importlib.util.spec_from_file_location("mate_installer",ROOT/ENTRY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_integrated(folder, row, records, identity, key=None):
    by_role = {r["component"]:r for r in records if r["distribution"] == row["id"]}
    base = folder / by_role["installer"]["filename"]
    names = {r["filename"] for role,r in by_role.items() if role != "installer"}
    names.update(("Install Mate.desktop","mate-install.py","LICENSE","THIRD_PARTY.md"))
    optional = {"kit.json.sig","mate-install.py.sig"}
    data = {}
    hashes = {}
    with subprocess.Popen(["zstd","-dc",base], stdout=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout,mode="r|") as archive:
                for entry in archive:
                    prefix = "CEC Injector Mate/"
                    name = entry.name.removeprefix(prefix)
                    require(entry.name == prefix+name and name in names | optional | {"kit.json"} and
                            entry.isfile() and entry.mode == (0o755 if name=="Install Mate.desktop" else 0o644)
                            and name not in hashes and 0 < entry.size <= 32*1024**2, "Unsafe integrated kit entry")
                    stream = archive.extractfile(entry)
                    if name in ("mate-install.py","kit.json",*optional):
                        require(entry.size <= 1024**2, "Oversized installer metadata")
                        data[name] = stream.read()
                        hashes[name] = hashlib.sha256(data[name]).hexdigest()
                    else:
                        hashes[name] = stream_hash(stream)
            padding = proc.stdout.read(32769)
            require(len(padding)<=32768 and not padding.strip(b"\0") and proc.wait()==0, "Trailing kit data")
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
    require(set(hashes) >= names | {"kit.json"}, "Missing integrated kit asset")
    meta = json.loads(data["kit.json"],object_pairs_hook=unique)
    require(data["kit.json"] == canonical(meta) and meta["schema"]==1 and meta["distribution"]==row["id"]
            and all(meta.get(k)==v for k,v in identity.items()) and meta["compatibility"]==row["compatibility"],
            "Integrated compatibility or identity mismatch")
    require(meta["files"]=={n:hashes[n] for n in names} and
            meta["components"]=={k:by_role[k] for k in ("runtime","decky","source")},
            "Integrated component record mismatch")
    for role in ("runtime","decky","source","guide"):
        r = by_role[role]
        require(hashes[r["filename"]]==r["sha256"], "Embedded component digest mismatch: "+role)
    source = archive_files(folder/by_role["source"]["filename"],SOURCE_FILES)
    runtime = archive_files(folder/by_role["runtime"]["filename"],NATIVE_NOTICES | {"bundle/MANIFEST.txt"})
    require([json.loads(line.removeprefix("Product identity: ")) for line in runtime["bundle/MANIFEST.txt"].decode().splitlines()
             if line.startswith("Product identity: ")] == [identity], "Embedded runtime mismatch")
    for entry, asset in ((GUIDE,by_role["guide"]["filename"]),(ENTRY,"mate-install.py"),("LICENSE","LICENSE"),
                         ("THIRD_PARTY.md","THIRD_PARTY.md"),(DESKTOP,"Install Mate.desktop")):
        material = source["source/mate/"+entry]
        if entry == DESKTOP and identity["channel"] == "development":
            material = material.replace(b"'menu', '--kit'", b"'menu', '--development', '--kit'")
        require(hashlib.sha256(material).hexdigest() == hashes[asset], "Kit differs from corresponding source: " + asset)
    require(all(word in source["source/mate/"+GUIDE] for word in
                (b"Install Mate.desktop",b"install-frontend",b"uninstall",b"purge",b"recover")), "Incomplete guide")
    with zipfile.ZipFile(folder/by_role["decky"]["filename"]) as archive:
        installer_contract().validate_plugin_layout(archive.infolist())
    if key or optional & set(data):
        require(optional <= set(data), "Missing kit signature")
        if key:
            with tempfile.TemporaryDirectory() as tmp:
                for name,value in data.items():
                    (Path(tmp)/name).write_bytes(value)
                for name in ("mate-install.py","kit.json"):
                    verify_signature(Path(tmp)/name,Path(tmp)/(name+".sig"),key)


def build(native, frontend, output, identity, signatures=None, key=None, signing_key=None):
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
        installer_contract().validate_plugin_layout(archive.infolist())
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
    if signatures or signing_key:
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("kit.json","mate-install.py"):
                message = Path(tmp)/name
                message.write_bytes(assets[name])
                if signing_key:
                    signature = message.with_suffix(".sig")
                    subprocess.run(["openssl","pkeyutl","-sign","-rawin","-inkey",signing_key,
                                    "-in",message,"-out",signature],check=True)
                else:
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
        records = list(components.values())
        for role in ("installer", "guide"):
            path = stage/names[role]
            receipt = record(path, identity, DIST, role, provenance)
            records.append(receipt)
            (stage/(path.name + ".record.json")).write_bytes(canonical(receipt))
        if signatures or signing_key:
            launcher = stage / desktop.NAME
            launcher.write_bytes(desktop.render(stage / names["installer"], key, identity, row, records))
            launcher.chmod(0o755)
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("native", "frontend", "output"):
        parser.add_argument(argument, type=Path)
    parser.add_argument("--tag")
    signing = parser.add_mutually_exclusive_group()
    signing.add_argument("--signatures", type=Path)
    signing.add_argument("--sign-with", type=Path, help="Local maintainer key; never supplied to CI")
    parser.add_argument("--trusted-key", type=Path)
    args = parser.parse_args()
    if bool(args.signatures or args.sign_with) != bool(args.trusted_key):
        parser.error("Signatures require an independently trusted verification key")
    if subprocess.check_output(["git","status","--porcelain"], cwd=ROOT):
        parser.error("Assemble product components from a clean checkout")
    build(args.native, args.frontend, args.output, checkout(args.tag), args.signatures, args.trusted_key, args.sign_with)
