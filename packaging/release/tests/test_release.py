import copy
import io
import tarfile
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit import NATIVE_NOTICES, SOURCE_FILES, build as build_kit, installer_contract
from identity import ROOT
from identity import product, write_header
from release import CATALOG, SECTIONS, assemble, canonical, digest, load, record, validate_evidence, verify


class VersionTests(unittest.TestCase):
    def test_channels(self):
        sha = "a" * 40
        self.assertEqual(product("0.1.0", sha)["version"], "0.1.0-dev+g" + sha)
        for version, channel in (("0.1.0", "stable"), ("0.1.0-rc.1", "candidate")):
            self.assertEqual(product(version, sha, "v" + version)["channel"], channel)

    def test_compiled_identity(self):
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / "identity.h"
            for version, tag in (("0.1.0", None), ("0.1.0", "v0.1.0"),
                                 ("0.1.0-rc.1", "v0.1.0-rc.1")):
                identity = product(version, sha, tag)
                write_header(header, identity)
                for key in ("channel", "version", "source_sha"):
                    self.assertIn(f'{key}[] = "{identity[key]}"', header.read_text())
        for invalid_sha in ("", "deadbeef"):
            with self.assertRaises(ValueError):
                product("0.1.0", invalid_sha)

    def test_invalid(self):
        for version in ["01.0.0", "1.0", "1.0.0-rc.01", "1.0.0-rc.0", "v0.1.0", "1.0.0+bad", "1.0.0\n"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                product(version, "a" * 40)

    def test_tag_mismatch(self):
        for tag in ("v1.0.0", "0.1.0", "../v0.1.0"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                product("0.1.0", "a" * 40, tag)


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.output = self.root / "release"
        self.catalog = load(CATALOG)
        self.row = self.catalog["distributions"][0]
        self.identity = product("0.1.0-rc.1", "a" * 40, "v0.1.0-rc.1")
        self.evidence = {}
        self.previous = []
        self.publisher = self.root/"fixture-public.pem"
        self.key = self.root/"fixture-private.pem"
        subprocess.run(["openssl","genpkey","-algorithm","ED25519","-out",self.key],check=True)
        subprocess.run(["openssl","pkey","-in",self.key,"-pubout","-out",self.publisher],check=True)
        self.populate(self.row)
        self.editorial = dict.fromkeys(SECTIONS, "Synthetic test text.")

    def populate(self, row):
        files = {}
        for role, template in row["components"].items():
            path = self.inputs / template.replace("{version}", self.identity["version"])
            path.write_text("Synthetic fixture " + role)
            if role in ("runtime","source"):
                payload = {name:b"fixture license" for name in NATIVE_NOTICES}
                payload["bundle/MANIFEST.txt"] = b"Product identity: " + canonical(self.identity)
                if role == "source":
                    payload = {name:(ROOT/name.removeprefix("source/mate/")).read_bytes()
                               if name.startswith("source/mate/") else b"fixture license" for name in SOURCE_FILES}
                    payload["source/mate/packaging/release/identity.py"] = ('archived_sha = "' + self.identity["source_sha"] + '"').encode()
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf,mode="w") as tar:
                    for name,data in sorted(payload.items()):
                        entry = tarfile.TarInfo(name)
                        entry.size = len(data)
                        tar.addfile(entry,io.BytesIO(data))
                path.write_bytes(subprocess.check_output(["zstd","-qc"],input=buf.getvalue()))
            if role == "decky":
                with zipfile.ZipFile(path, "w") as archive:
                    for name, data in {"main.py": b"# fixture", "dist/index.js": b"// fixture",
                                       **{n.split("/",1)[1]: b"fixture" for n in installer_contract().plugin_members()},
                                       "plugin.json": canonical({"flags": []}),
                                       "package.json": canonical(self.identity),
                                       "product.json": canonical(self.identity)}.items():
                        info = zipfile.ZipInfo("cec-injector-mate/" + name)
                        info.external_attr = 0o100644 << 16
                        archive.writestr(info, data)
            r = record(path, self.identity, row["id"], role, {"recipe": "synthetic-test", "inputs": {"fixture": 1}})
            files[path.name] = r["sha256"]
            (self.inputs / (path.name + ".record.json")).write_bytes(canonical(r))
        if row["id"] == "steamos-x86_64-decky":
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                out = Path(tmp)/"kit"
                build_kit(self.inputs,self.inputs,out,self.identity)
                subprocess.run(["tar","--zstd","-xf",next(out.glob("*.tar.zst")),"-C",tmp],check=True)
                kit = Path(tmp)/"CEC Injector Mate"
                for item in ("kit.json","mate-install.py"):
                    subprocess.run(["openssl","pkeyutl","-sign","-rawin","-inkey",self.key,
                                    "-in",kit/item,"-out",kit/(item+".sig")],check=True)
                out = Path(tmp)/"signed"
                build_kit(self.inputs,self.inputs,out,self.identity,kit,self.publisher)
                for file in out.iterdir():
                    file.replace(self.inputs/file.name)
                    if not file.name.endswith(".record.json"):
                        files[file.name] = digest(self.inputs/file.name)
        self.evidence[row["id"]] = {"source_sha": self.identity["source_sha"], "artifacts": files,
            "checks": {k: {"status": "success", "reference": "fixture"}
                       for k in row["jobs"] + row["evidence"] + row["stable_evidence"]}}

    def build(self):
        (self.inputs / "evidence.json").write_bytes(canonical(self.evidence))
        (self.inputs / "editorial.json").write_bytes(canonical(self.editorial))
        assemble(self.identity, self.catalog, self.inputs, self.output, self.previous, self.publisher)

    def path(self, role):
        return self.inputs / self.row["components"][role].replace("{version}", self.identity["version"])

    def test_required_components(self):
        for role in ("runtime", "source", "decky", "installer", "guide"):
            path = self.path(role)
            data = path.read_bytes()
            path.unlink()
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "missing"):
                self.build()
            path.write_bytes(data)

    def test_wrong_origin_or_version(self):
        p = self.path("runtime").with_name(self.path("runtime").name + ".record.json")
        original = load(p)
        for field in ("version", "source_sha"):
            p.write_bytes(canonical({**original, field: "wrong"}))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "mismatch"):
                self.build()

    def test_decky_embedded_revision(self):
        from release import verify_decky_identity
        with self.assertRaisesRegex(ValueError, "embedded Decky product mismatch"):
            verify_decky_identity(self.path("decky"), dict(self.identity, source_sha="f" * 40))

    def test_primary_launcher_required_and_bound_to_inputs(self):
        launcher = self.inputs/"Install-Mate.desktop"
        launcher.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.build()
        launcher.write_bytes(b"unexpected launcher")
        with self.assertRaisesRegex(ValueError, "launcher differs"):
            self.build()

    def test_changed_archive(self):
        self.path("installer").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.build()

    def test_source_rejects_historical_adl(self):
        from kit import archive_files
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf,mode="w") as archive:
            archive.addfile(tarfile.TarInfo("source/libcec/src/libcec/platform/adl/adl_sdk.h"))
        path = self.root/"foreign-source.tar.zst"
        path.write_bytes(subprocess.check_output(["zstd","-qc"],input=buf.getvalue()))
        with self.assertRaisesRegex(ValueError,"Historical ADL"):
            archive_files(path,set())

    def test_outstanding_rc_and_stable_clearance(self):
        row = self.row
        # No physical or legal success is manufactured for this check.
        results = {row["id"]: {"source_sha": self.identity["source_sha"], "artifacts": {}, "checks": {}}}
        for channel in ("candidate", "stable"):
            with self.subTest(channel=channel), self.assertRaises(ValueError) as failed:
                validate_evidence(dict(self.identity, channel=channel), [row], [], results)
            for gate in ("license-clearance", "decky-live-authorization", "clean-install-repair-purge", "private-steamos-qualification"):
                self.assertIn(gate, str(failed.exception))
            self.assertEqual("m17g-hardware-acceptance" in str(failed.exception), channel == "stable")

    def test_missing_evidence(self):
        self.evidence.clear()
        with self.assertRaises(KeyError):
            self.build()

    def test_duplicate_asset(self):
        self.row["components"]["installer"] = self.row["components"]["decky"]
        with self.assertRaisesRegex(ValueError, "duplicate artifact"):
            self.build()

    def test_unsafe_asset_or_symlink(self):
        name = self.row["components"]["runtime"]
        for unsafe in ("/tmp/x", "../escape", "slash/file", "release.sig"):
            self.row["components"]["runtime"] = unsafe
            with self.subTest(unsafe=unsafe), self.assertRaisesRegex(ValueError, "unsafe"):
                self.build()
        self.row["components"]["runtime"] = name
        self.path("decky").unlink()
        self.path("decky").symlink_to(self.path("runtime"))
        with self.assertRaisesRegex(ValueError, "unsafe"):
            self.build()

    def test_notes_required(self):
        del self.editorial["Uninstall"]
        with self.assertRaisesRegex(ValueError, "incomplete release notes"):
            self.build()

    def test_second_supported_distribution(self):
        self.identity = product("0.1.0", "a" * 40, "v0.1.0")
        self.row["status"] = "supported"
        self.populate(self.row)
        extra = copy.deepcopy(self.row)
        extra["id"] = "synthetic-target"
        extra["components"] = {k: "synthetic-" + v for k, v in extra["components"].items()}
        self.catalog["distributions"].append(extra)
        self.populate(extra)
        check = self.evidence[extra["id"]]["checks"]
        job = extra["jobs"][0]
        for state in ("failure", "skipped", None):
            if state:
                check[job]["status"] = state
            else:
                del check[job]
            with self.subTest(state=state), self.assertRaises((KeyError, ValueError)):
                self.build()
        self.populate(extra)
        self.build()
        self.assertEqual(len(load(self.output / "release.json")["distributions"]), 2)

    def test_removed_or_demoted(self):
        self.previous = [{"id": "retained-platform", "status": "supported"}]
        with self.assertRaisesRegex(ValueError, "removed or demoted"):
            self.build()

    def test_candidate_blocks_stable(self):
        self.identity = product("0.1.0", "a" * 40, "v0.1.0")
        with self.assertRaisesRegex(ValueError, "qualified"):
            self.build()

    def test_offline_verification(self):
        key = self.root / "private.pem"
        public = self.root / "public.pem"
        def openssl(*args):
            subprocess.run(["openssl", *args], check=True, capture_output=True)
        openssl("genpkey", "-algorithm", "ED25519", "-out", key)
        openssl("pkey", "-in", key, "-pubout", "-out", public)
        subprocess.run(["tar","--zstd","-xf",self.path("installer"),"-C",self.root],check=True)
        kit = self.root/"CEC Injector Mate"
        for name in ("mate-install.py","kit.json"):
            openssl("pkeyutl","-sign","-rawin","-inkey",key,"-in",kit/name,"-out",kit/(name+".sig"))
        signed = self.root/"signed"
        build_kit(self.inputs,self.inputs,signed,self.identity,kit,public)
        for file in signed.iterdir():
            file.replace(self.inputs/file.name)
        asset = self.path("installer")
        self.publisher = public
        self.evidence[self.row["id"]]["artifacts"]["Install-Mate.desktop"] = digest(self.inputs/"Install-Mate.desktop")
        self.evidence[self.row["id"]]["artifacts"][asset.name] = digest(asset)
        self.build()
        original = digest(self.output / "release.json")
        with self.assertRaisesRegex(ValueError, "missing"):
            verify(self.output, public)
        signature = self.output / "release.sig"
        openssl("pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", self.output / "release.json", "-out", signature)
        verify(self.output, public)
        self.assertIn(self.path("installer").name, (self.output / "release-notes.md").read_text())
        self.assertEqual(digest(self.output / "release.json"), original)
        signature.write_bytes(b"x" * 64)
        with self.assertRaises(subprocess.CalledProcessError):
            verify(self.output, public)
