"""Assemble exact, verified build outputs for one unified Mate release."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tarfile
import zipfile

from identity import checkout, product

CATALOG = Path(__file__).with_name("distributions.json")
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
RESERVED = {"release.json", "release.sig", "SHA256SUMS", "release-notes.md"}
SECTIONS = ("Highlights", "Known limitations", "Update and rollback", "Uninstall")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate key: {key}")
        result[key] = value
    return result


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                       allow_nan=False) + "\n").encode("ascii")


def digest(path):
    with path.open("rb") as handle:
        return stream_hash(handle)


def stream_hash(handle):
    result = hashlib.sha256()
    for block in iter(lambda: handle.read(1024 * 1024), b""):
        result.update(block)
    return result.hexdigest()


def safe_name(name):
    require(isinstance(name, str) and SAFE.fullmatch(name) and name not in RESERVED,
            f"unsafe or reserved name: {name}")
    return name


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"missing or unsafe file: {path.name}")
    return path


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def rows_for(catalog, identity, previous):
    require(catalog["schema"] == 1 and catalog["distributions"], "empty or unknown inventory")
    rows = {}
    names = set()
    for row in catalog["distributions"]:
        key = safe_name(row["id"])
        require(key not in rows, f"duplicate distribution {key}")
        require(all(nonempty(row[k]) for k in ("platform", "architecture", "type", "requirements")),
                f"incomplete target {key}")
        require(row["status"] in ("candidate", "supported"), "unknown support status")
        require(row["compatibility"] and isinstance(row["compatibility"], dict), "missing compatibility")
        for field in ("jobs", "evidence", "stable_evidence"):
            entries = row[field]
            require(isinstance(entries, list) and entries and len(entries) == len(set(entries)),
                    f"invalid {field}")
            for entry in entries:
                safe_name(entry)
        components = row["components"]
        require(row["primary"] in components and row["documentation"] in components, "incomplete distribution")
        for role, pattern in components.items():
            safe_name(role)
            name = safe_name(pattern.replace("{version}", identity["version"]))
            require(name not in names, f"duplicate artifact {name}")
            names.add(name)
        rows[key] = row
    prior = {r["id"] for r in previous if r["status"] == "supported"}
    supported = {k for k, row in rows.items() if row["status"] == "supported"}
    require(prior <= supported, "previously supported distribution removed or demoted")
    if identity["channel"] == "stable":
        require(supported, "stable release needs qualified distributions")
        return [r for r in rows.values() if r["status"] == "supported"]
    return list(rows.values())


def record(path, identity, distribution, role, provenance):
    regular(path)
    require(isinstance(provenance, dict) and nonempty(provenance.get("recipe")) and
            isinstance(provenance.get("inputs"), dict) and provenance["inputs"], "missing build provenance")
    return {**identity, "distribution": distribution, "component": role, "filename": path.name,
            "size": path.stat().st_size, "sha256": digest(path), "provenance": provenance}


def verify_decky_identity(path, identity):
    prefix = "cec-injector-mate/"
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = set(archive.namelist())
            require(len(names) == len(entries) <= 128, "unexpected Decky ZIP inventory")
            require(sum(entry.file_size for entry in entries) <= 4 * 1024 * 1024,
                    "oversize Decky component")
            for entry in entries:
                name = entry.filename
                require(name.startswith(prefix) and all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._+-]*", part)
                        for part in name.split("/")) and entry.external_attr >> 16 == 0o100644,
                        "unsafe Decky entry")
            for name in ("dist/index.js", "main.py", "product.json", "package.json", "plugin.json"):
                require(prefix + name in names, "missing Decky entry " + name)
            def metadata(name):
                return json.loads(archive.read(prefix + name), object_pairs_hook=unique)
            require(metadata("product.json") == identity, "embedded Decky product mismatch")
            package = metadata("package.json")
            require(package.get("version") == identity["version"] and
                    package.get("source_sha") == identity["source_sha"], "embedded Decky package mismatch")
            require(metadata("plugin.json").get("flags") == [], "unexpected Decky permissions")
    except zipfile.BadZipFile as error:
        raise ValueError("invalid Decky ZIP") from error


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
    if key or optional & set(data):
        require(optional <= set(data), "Missing kit signature")
        if key:
            with tempfile.TemporaryDirectory() as tmp:
                for name,value in data.items():
                    (Path(tmp)/name).write_bytes(value)
                for name in ("mate-install.py","kit.json"):
                    verify_signature(Path(tmp)/name,Path(tmp)/(name+".sig"),key)


def stage_headless(build, identity):
    target = build / "components"
    target.mkdir(exist_ok=True)
    require(not any(target.iterdir()), "use a fresh output directory for component receipts")
    row = next(row for row in load(CATALOG)["distributions"] if row["id"] == "steamos-x86_64-decky")
    require(load(build / "product.json") == identity, "runtime identity differs")
    manifest = (build / "bundle/MANIFEST.txt").read_text().splitlines()
    require(f"Mate commit: {identity['source_sha']}" in manifest, "incorrect runtime source")
    embedded = [json.loads(s.removeprefix("Product identity: ")) for s in manifest if s.startswith("Product identity: ")]
    require(embedded == [identity], "runtime version mismatch")
    for role, src in (("runtime", "cec-injector-mate-steamos-x86_64.tar.zst"), ("source", "corresponding-source.tar.zst")):
        name = row["components"][role].replace("{version}", identity["version"])
        path = target / safe_name(name)
        shutil.copyfile(build / src, path)
        provenance = {"recipe": "packaging/linux/debian12/build-bundle.sh",
                      "inputs": {k: v for k, v in (line.split(": ", 1) for line in manifest) if k != "Product identity"},
                      "package_inventory_sha256": digest(build / "bundle/packages.tsv"),
                      "abi_report_sha256": digest(build / "abi.json")}
        meta = record(path, identity, row["id"], role, provenance)
        (target / (name + ".record.json")).write_bytes(canonical(meta))


def notes(identity, rows, artifacts, editorial):
    parts = [f"# CEC Injector Mate {identity['version']}", "## Highlights", editorial["Highlights"],
             "## Distributions", ", ".join(f"{r['platform']} {r['architecture']} ({r['status']})" for r in rows),
             "## Downloads"]
    for row in rows:
        files = {a["component"]: a["filename"] for a in artifacts if a["distribution"] == row["id"]}
        guide = files[row["documentation"]]
        url = (f"https://github.com/viktorliho/cec-injector-mate/releases/download/{identity['tag']}/"
               if identity["tag"] else "./")
        primary = files[row["primary"]]
        parts.extend([f"### {row['platform']} {row['architecture']}", row["requirements"],
                      f"[Download the integrated kit]({url}{primary})",
                      f"[Installation and removal guide]({url}{guide})",
                      "Maintenance and source files: " + ", ".join(f"[{n}]({url}{n})" for n in files.values() if n not in (primary, guide))])
    parts.extend(["## Verification", "Verify release.sig over release.json using the independently trusted Mate key. Check the kit digest before launching the installer."])
    for section in SECTIONS[1:]:
        parts.extend(["## " + section, editorial[section]])
    return "\n\n".join(parts) + "\n"


def assemble(identity, catalog, inputs, output, previous):
    rows = rows_for(catalog, identity, previous)
    require(not output.exists(), "assembly output must be new")
    artifacts = []
    # Validate every build receipt against the actual bytes before accepting evidence.
    for row in rows:
        for role, pattern in row["components"].items():
            name = pattern.replace("{version}", identity["version"])
            path = regular(inputs / name)
            supplied = load(regular(inputs / (name + ".record.json")))
            expected = record(path, identity, row["id"], role, supplied["provenance"])
            require(expected == supplied and expected["size"] > 0, f"component identity or digest mismatch: {name}")
            if role == "decky":
                verify_decky_identity(path, identity)
            artifacts.append(expected)
        if row["id"] == "steamos-x86_64-decky":
            verify_integrated(inputs,row,artifacts,identity)
    artifacts.sort(key=lambda a: a["filename"])
    evidence = load(regular(inputs / "evidence.json"))
    for row in rows:
        expected_files = {a["filename"]: a["sha256"] for a in artifacts if a["distribution"] == row["id"]}
        result = evidence[row["id"]]
        require(result["source_sha"] == identity["source_sha"] and result["artifacts"] == expected_files,
                "evidence refers to different source or bytes")
        required = row["jobs"] + row["evidence"]
        if identity["channel"] == "stable":
            required += row["stable_evidence"]
        for key in required:
            check = result["checks"][key]
            require(check["status"] == "success" and nonempty(check["reference"]), f"missing successful {key}")
    editorial = load(regular(inputs / "editorial.json"))
    require(all(nonempty(editorial.get(k)) for k in SECTIONS), "incomplete release notes")
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        stage = Path(work) / "release"
        stage.mkdir()
        for a in artifacts:
            path = stage / a["filename"]
            shutil.copyfile(inputs / path.name, path)
            require(digest(path) == a["sha256"], "artifact changed during assembly")
        (stage / "release-notes.md").write_text(notes(identity, rows, artifacts, editorial), encoding="utf-8")
        checksums = "".join(f"{a['sha256']}  {a['filename']}\n" for a in artifacts)
        (stage / "SHA256SUMS").write_text(checksums, encoding="ascii")
        metadata = {"schema": 1, **identity, "distributions": rows, "artifacts": artifacts,
                    "evidence": evidence, "auxiliary": {n: digest(stage / n) for n in ("release-notes.md", "SHA256SUMS")}}
        (stage / "release.json").write_bytes(canonical(metadata))
        stage.rename(output)


def verify_signature(metadata, signature, key):
    subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", regular(key),
                    "-in", regular(metadata), "-sigfile", regular(signature)], check=True)


def verify(folder, key):
    meta = folder / "release.json"
    verify_signature(meta, folder / "release.sig", key)
    release = load(meta)
    require(release["schema"] == 1 and meta.read_bytes() == canonical(release), "unsupported metadata")
    tag = release["tag"]
    require(isinstance(tag, str) and tag.startswith("v"), "published releases require a product tag")
    identity = product(tag[1:], release["source_sha"], tag)
    require(all(release.get(k) == v for k, v in identity.items()), "wrong signed product identity")
    expected = set(RESERVED)
    for asset in release["artifacts"]:
        require(all(asset.get(k) == v for k, v in identity.items()), "mixed signed component identity")
        name = safe_name(asset["filename"])
        require(name not in expected, "duplicate artifact")
        expected.add(name)
        path = regular(folder / name)
        require(path.stat().st_size == asset["size"] and digest(path) == asset["sha256"], f"invalid {name}")
    require(set(release["auxiliary"]) == {"SHA256SUMS", "release-notes.md"}, "incomplete metadata")
    for name, sha in release["auxiliary"].items():
        require(digest(regular(folder / name)) == sha, f"modified {name}")
    require({p.name for p in folder.iterdir()} == expected, "unexpected release assets")
    for row in release["distributions"]:
        if row["id"] == "steamos-x86_64-decky":
            verify_integrated(folder,row,release["artifacts"],identity,key)
    return release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("stage-headless")
    stage.add_argument("build", type=Path)
    stage.add_argument("tag", nargs="?")
    dry = commands.add_parser("assemble")
    dry.add_argument("inputs", type=Path)
    dry.add_argument("output", type=Path)
    dry.add_argument("--tag")
    baseline = dry.add_mutually_exclusive_group(required=True)
    baseline.add_argument("--previous", type=Path)
    baseline.add_argument("--first-release", action="store_true")
    dry.add_argument("--trusted-key", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("folder", type=Path)
    check.add_argument("trusted_key", type=Path)
    args = parser.parse_args()
    if args.command == "verify":
        verify(args.folder, args.trusted_key)
    elif args.command == "stage-headless":
        stage_headless(args.build, checkout(args.tag))
    else:
        previous = []
        if args.previous:
            require(args.trusted_key is not None, "trusted key required for previous release")
            prior = verify(args.previous, args.trusted_key)
            require(prior["channel"] == "stable", "signed baseline must be a stable release")
            previous = prior["distributions"]
        assemble(checkout(args.tag), load(CATALOG), args.inputs, args.output, previous)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"release blocked: {error}")
