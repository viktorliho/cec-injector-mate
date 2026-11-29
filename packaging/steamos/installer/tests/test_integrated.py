"""Offline installation with actual build outputs and an ephemeral publisher."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_installer import Services, m


@unittest.skipUnless(os.environ.get("MATE_TEST_KIT"), "requires both independently built components")
class Integrated(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        base = Path(cls.temp.name)
        archive, = Path(os.environ["MATE_TEST_KIT"]).glob("*.tar.zst")
        subprocess.run(["tar","--zstd","-xf",archive,"-C",base],check=True)
        kit = base/"CEC Injector Mate"
        subprocess.run(["/usr/bin/python3","-I",kit/"mate-install.py","--help"],check=True,capture_output=True)
        key = base/"private"
        public = base/"public"
        m.run("openssl","genpkey","-algorithm","ED25519","-out",key)
        m.run("openssl","pkey","-in",key,"-pubout","-out",public)
        m.run("openssl","pkeyutl","-sign","-rawin","-inkey",key,"-in",kit/"kit.json","-out",kit/"kit.json.sig")
        cls.work = base/"verified"
        cls.work.mkdir()
        cls.kit, archive = m.integrated_payload(kit, cls.work, public, json.loads((kit/"kit.json").read_bytes())["channel"]=="development")
        cls.runtime = cls.kit["components"]["runtime"]
        cls.bundle = m.extract(archive, cls.work, cls.kit["source_sha"])
        cls.public, cls.directory = public, kit

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.system = Services()
        self.tx = m.Transaction(self.root,self.system)
        self.location = "custom-loader/plugins"
        self.plugins = self.root/"home/deck"/self.location
        self.plugins.mkdir(parents=True)
        self.foreign = self.plugins/"NonSteamLaunchers"
        self.foreign.mkdir()
        (self.foreign/"sentinel").write_bytes(b"keep")
        self.addCleanup(lambda: self.assertEqual((self.foreign/"sentinel").read_bytes(),b"keep"))

    def install(self, location, fault=lambda _:None):
        with self.tx.lock():
            return self.tx.install(self.bundle,self.runtime,None,"deck",self.work,fault,kit=self.kit,location=location)

    def test_clean_and_remove(self):
        r = self.install(self.location)
        self.assertIsNone(r["device"])
        self.assertEqual(r["components"]["decky"]["state"],"installed")
        self.assertEqual(m.contents(self.plugins/m.APP),r["decky"]["files"])
        self.assertEqual(r,self.install(self.location))
        with self.tx.lock():
            m.remove_installation(self.tx,"purge")
        self.assertEqual(list(self.plugins.iterdir()),[self.foreign])
        self.assertFalse(self.tx.receipt.exists())
        self.assertFalse(self.tx.state.exists())
        self.assertEqual(self.system.starts,0)

    def test_deferred_then_frontend(self):
        previous = self.install(None)
        self.assertEqual(previous["components"]["decky"]["state"],"deferred")
        with self.tx.lock(), patch.object(m,"live_runtime",return_value=("owner",4,"pid/instance","connected","device")) as live:
            self.tx.frontend(previous,self.kit,self.work,self.location,live=True)
        self.assertEqual(live.call_count,2)
        self.assertEqual(self.system.starts,0)
        shutil.rmtree(self.plugins/m.APP)
        with self.tx.lock():
            m.remove_installation(self.tx,"uninstall")
        self.assertFalse(self.tx.receipt.exists())

    def test_loader_selection(self):
        self.assertIsNone(m.loader_root(self.root,"deck"))
        unit = self.root/"etc/systemd/system/plugin_loader.service"
        unit.parent.mkdir(parents=True)
        unit.write_text("/home/deck/custom-loader")
        self.assertEqual(m.loader_root(self.root,"deck"),self.location)
        with self.assertRaises(ValueError):
            m.loader_root(self.root,"other")

    def test_collision_rolls_back(self):
        (self.plugins/m.APP).mkdir()
        marker = self.plugins/m.APP/"marker"
        marker.touch()
        with self.assertRaisesRegex(ValueError,"another installation"):
            self.install(self.location)
        self.assertTrue(marker.exists())
        self.assertIsNone(m.current(self.root))
        self.assertFalse(self.tx.receipt.exists())

    def test_interrupted_pair_activation(self):
        def interrupt(phase):
            if phase == "frontend":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.install(self.location,interrupt)
        with self.tx.lock():
            self.tx.restore()
            self.tx.restore()
        self.assertFalse((self.plugins/m.APP).exists())
        self.assertFalse(self.tx.receipt.exists())
        self.assertIsNone(m.current(self.root))

    def test_incompatible_live_service(self):
        r = self.install(None)
        with self.tx.lock(), patch.object(m,"live_runtime",side_effect=ValueError("Incompatible")), self.assertRaises(ValueError):
            self.tx.frontend(r,self.kit,self.work,self.location,live=True)
        self.assertEqual(m.read_record(self.tx.receipt),r)
        self.assertFalse((self.plugins/m.APP).exists())

    def test_failed_live_postcheck_restores(self):
        r = self.install(None)
        with self.tx.lock(), patch.object(m,"live_runtime",side_effect=[1,2]), self.assertRaisesRegex(ValueError,"changed"):
            self.tx.frontend(r,self.kit,self.work,self.location,live=True)
        self.assertEqual(m.read_record(self.tx.receipt),r)
        self.assertFalse((self.plugins/m.APP).exists())

    def test_modified_embedded_zip(self):
        kit = self.root/"kit"
        shutil.copytree(self.directory,kit)
        with next(kit.glob("*.zip")).open("ab") as out:
            out.write(b"changed")
        work = self.root/"staging"
        work.mkdir()
        with self.assertRaisesRegex(ValueError,"checksum mismatch"):
            m.integrated_payload(kit,work,self.public,self.kit["channel"]=="development")

    def revised(self):
        # Synthetic second revision for journal/rollback tests. The separate
        # authentication tests exercise verification of actual producer bytes.
        meta = copy.deepcopy(self.kit)
        work = self.root/"next"
        shutil.copytree(self.work,work)
        for r in [meta,*meta["components"].values()]:
            r.update(source_sha="f"*40,version="0.1.0-dev+g"+"f"*40)
        for role in ("runtime","decky"):
            meta["components"][role]["sha256"] = hashlib.sha256(role.encode()).hexdigest()
        (work/"frontend/dist/index.js").write_bytes(b"// simulated new revision")
        (work/"kit.json").write_text(json.dumps(meta))
        return meta, work

    def test_coordinated_update_and_rollback(self):
        old = self.install(self.location)
        meta, work = self.revised()
        def attempt(fault):
            with self.tx.lock():
                return self.tx.install(work/"bundle",meta["components"]["runtime"],None,"deck",work,
                                       fault,kit=meta,location=self.location)
        def crash(phase):
            if phase=="frontend":
                raise RuntimeError("injected")
        with self.assertRaisesRegex(RuntimeError,"injected"):
            attempt(crash)
        self.assertEqual(old,m.read_record(self.tx.receipt))
        self.assertEqual(m.current(self.root),old["target"])
        self.assertEqual(m.contents(self.plugins/m.APP),old["decky"]["files"])
        new = attempt(lambda _:None)
        self.assertEqual(new["components"]["runtime"]["source_sha"],new["components"]["decky"]["source_sha"])
        self.assertEqual(m.current(self.root),new["target"])
        self.assertEqual(self.system.starts,0)

    def test_compatible_frontend_update(self):
        old = self.install(self.location)
        meta, work = self.revised()
        before = self.system.state()
        def update():
            with self.tx.lock():
                return self.tx.frontend(old,meta,work,self.location,live=True)
        with patch.object(m,"live_runtime",side_effect=["before","changed"]), self.assertRaises(ValueError):
            update()
        self.assertEqual(m.contents(self.plugins/m.APP),old["decky"]["files"])
        with patch.object(m,"live_runtime",return_value=("owner",42,"pid:invocation","ready","selected")):
            new = update()
        self.assertEqual(m.current(self.root),old["target"])
        self.assertEqual(new["components"]["runtime"],old["components"]["runtime"])
        self.assertEqual(new["components"]["decky"]["source_sha"],"f"*40)
        self.assertEqual(self.system.state(),before)
        self.assertEqual(self.system.starts,0)

    def test_modified_installed_plugin_is_preserved(self):
        old = self.install(self.location)
        path = self.plugins/m.APP/"unrelated"
        path.write_text("keep")
        with self.assertRaisesRegex(ValueError,"Foreign"):
            self.install(self.location)
        self.assertEqual(old,m.read_record(self.tx.receipt))
        self.assertEqual(path.read_text(),"keep")

    def test_absent_plugin_repair(self):
        self.install(self.location)
        shutil.rmtree(self.plugins/m.APP)
        with self.tx.lock():
            m.repair(self.tx)
        self.assertEqual(m.read_record(self.tx.receipt)["components"]["decky"]["state"],"absent")

    def test_zip_layout_is_closed(self):
        import zipfile
        archive = self.directory/self.kit["components"]["decky"]["filename"]
        with zipfile.ZipFile(archive) as z:
            entries = z.infolist()
            m.validate_plugin_layout(entries)
            for name in ("../escape","cec-injector-mate/extra.py","cec-injector-mate/dist/index.js"):
                with self.assertRaises(ValueError):
                    m.validate_plugin_layout([*entries,zipfile.ZipInfo(name)])
