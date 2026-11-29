import hashlib
import importlib.util
import io
import shlex
import json
from pathlib import Path
import subprocess
import tarfile
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desktop
from identity import product
from release import canonical, load, CATALOG

path = Path(__file__).resolve().parents[2]/"steamos/installer/verify-first-install.py"
spec = importlib.util.spec_from_file_location("first_install",path)
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class Bootstrap(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.key=self.base/"private"
        self.pub=self.base/"public"
        self.openssl("genpkey","-algorithm","ED25519","-out",self.key)
        self.openssl("pkey","-in",self.key,"-pubout","-out",self.pub)
        self.fp=hashlib.sha256(self.openssl("pkey","-in",self.key,"-pubout","-outform","DER")).hexdigest()
        self.identity=product("0.1.0","a"*40)
        self.row=load(CATALOG)["distributions"][0]
        names={k:v.format(**self.identity) for k,v in self.row["components"].items()}
        self.archive=self.base/names["installer"]
        self.files={n:b"fixture" for n in ["Install Mate.desktop","LICENSE","THIRD_PARTY.md","mate-install.py"]}
        self.records={}
        for role in ("runtime","source","decky","guide"):
            n=names[role]
            data=role.encode()
            self.files[n]=data
            self.records[role]=self.record(role,n,data)
        self.kit=dict(schema=1,**self.identity,distribution=self.row["id"],compatibility=self.row["compatibility"],
                      components={r:self.records[r] for r in ("source","runtime","decky")},
                      files={n:hashlib.sha256(v).hexdigest() for n,v in self.files.items()})
        self.files["kit.json"]=canonical(self.kit)
        for n in ("kit.json","mate-install.py"):
            self.files[n+".sig"]=self.sign(self.files[n])
        self.pack()

    def openssl(self,*args):
        return subprocess.check_output(["openssl",*args])

    def sign(self,data):
        msg=self.base/"message"
        msg.write_bytes(data)
        return self.openssl("pkeyutl","-sign","-inkey",self.key,"-rawin","-in",msg)

    def record(self,role,name,data):
        return dict(**self.identity,distribution=self.row["id"],component=role,filename=name,size=len(data),sha256=hashlib.sha256(data).hexdigest())

    def pack(self):
        buf=io.BytesIO()
        with tarfile.open(fileobj=buf,mode="w") as tar:
            for n,data in self.files.items():
                entry=tarfile.TarInfo("CEC Injector Mate/"+n)
                entry.mode=0o755 if n=="Install Mate.desktop" else 0o644
                entry.size=len(data)
                tar.addfile(entry,io.BytesIO(data))
        data=subprocess.check_output(["zstd","-qc"],input=buf.getvalue())
        self.archive.write_bytes(data)
        self.records["installer"]=self.record("installer",self.archive.name,data)
        self.release=dict(schema=1,**self.identity,distributions=[self.row],artifacts=list(self.records.values()))
        self.release_signature()

    def release_signature(self):
        data=canonical(self.release)
        (self.base/"release.json").write_bytes(data)
        (self.base/"release.sig").write_bytes(self.sign(data))

    def check(self,key=None,fp=None,archive=None,dev=True):
        with tempfile.TemporaryDirectory() as work:
            return verify.verify(self.base,archive or self.archive,key or self.pub,fp or self.fp,Path(work),dev)

    def test_valid_offline(self):
        self.assertEqual(self.check(),self.identity["version"])

    def test_desktop_consent_precedes_enrollment_and_wizard(self):
        args = ["verify-first-install.py", "--development", "--install", "--key", str(self.pub),
                "--fingerprint", self.fp, str(self.archive)]
        run = subprocess.run
        events = []

        def observe(argv, **kwargs):
            if argv[0] == "/usr/bin/sudo":
                self.assertEqual(argv[1:5], ("--", "/usr/bin/python3", "-I", "-c"))
                self.assertEqual(argv[-2:], ("development", self.fp))
                self.assertEqual(kwargs["input"], self.pub.read_bytes())
                events.append("enroll")
            elif argv[0:2] == ["/usr/bin/python3", "-I"]:
                self.assertEqual(argv[2].read_bytes(), self.files["mate-install.py"])
                self.assertEqual(argv[3:5], ["menu", "--kit"])
                self.assertEqual(argv[-1], "--development")
                events.append("wizard")
            else:
                return run(argv, **kwargs)
            return subprocess.CompletedProcess(argv, 0)

        with patch.object(sys, "argv", args), patch.object(verify.os, "geteuid", return_value=1000), \
             patch.object(verify, "installation_host"), patch.object(subprocess, "run", side_effect=observe):
            with patch("builtins.input", return_value="n"), self.assertRaisesRegex(ValueError, "Cancelled"):
                verify.main()
            self.assertEqual(events, [])
            with patch("builtins.input", return_value="y"):
                verify.main()
            self.assertEqual(events, ["enroll", "wizard"])

    def test_offline_desktop_entry_and_tampering(self):
        launcher = self.base / desktop.NAME
        args = (self.archive, self.pub, self.identity, self.row, list(self.records.values()))
        data = desktop.render(*args)
        self.assertEqual(data, desktop.render(*args))
        launcher.write_bytes(data)
        line, = [line for line in data.decode().splitlines() if line.startswith("Exec=")]
        argv = shlex.split(line.removeprefix("Exec="))
        self.assertEqual(argv.pop(), "%k")
        argv.extend([str(launcher), "--verify-only"])
        result = subprocess.run(argv, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        argv[-2] = launcher.as_uri()
        self.assertEqual(subprocess.run(argv,capture_output=True).returncode, 0)
        launcher.write_bytes(data[:-6] + b"AAAA\n")
        self.assertNotEqual(subprocess.run(argv,capture_output=True).returncode, 0)

    def test_identity_and_fingerprint(self):
        with self.assertRaises(ValueError): self.check(fp="0"*64)
        with self.assertRaises(ValueError): self.check(dev=False)
        with self.assertRaises(FileNotFoundError): self.check(key=self.base/"absent")
        other=self.base/"other"
        self.openssl("genpkey","-algorithm","ED25519","-out",other)
        self.openssl("pkey","-in",other,"-pubout","-out",self.pub)
        with self.assertRaises(ValueError): self.check()

    def test_outer_tamper(self):
        with self.assertRaises(ValueError): self.check(archive=self.base/"different.tar.zst")
        self.archive.write_bytes(b"changed")
        with self.assertRaises(ValueError): self.check()
        (self.base/"release.json").write_text("{}")
        with self.assertRaises(subprocess.CalledProcessError): self.check()
        (self.base/"release.sig").unlink()
        with self.assertRaises(FileNotFoundError): self.check()

    def test_authenticated_but_inconsistent_origin(self):
        self.records["decky"]["source_sha"]="b"*40
        self.release_signature()
        with self.assertRaises(ValueError): self.check()

    def test_entry_signature(self):
        self.files["mate-install.py"]=b"altered"
        self.pack()
        with self.assertRaises(subprocess.CalledProcessError): self.check()
        del self.files["mate-install.py.sig"]
        self.pack()
        with self.assertRaises(ValueError): self.check()

    def test_unsafe_member(self):
        self.files["../../escape"]=b"x"
        self.pack()
        with self.assertRaises(ValueError): self.check()

    def test_missing_tool(self):
        with patch.object(verify,"ZSTD","/absent"), self.assertRaises(ValueError):
            self.check()

    def test_unsupported_openssl(self):
        old = subprocess.CompletedProcess([],0,stdout=b"OpenSSL 1.1.1")
        with patch.object(verify,"command",return_value=old), self.assertRaisesRegex(ValueError,"OpenSSL 3"):
            self.check()

    def test_wrong_host_cannot_enroll(self):
        for os_release,arch in (("ID=cachyos","x86_64"),("ID=steamos","aarch64")):
            with self.subTest(os=os_release,arch=arch), self.assertRaisesRegex(ValueError,"SteamOS x86-64"):
                verify.installation_host(os_release,arch)
