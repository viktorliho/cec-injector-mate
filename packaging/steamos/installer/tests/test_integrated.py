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
        key = base/"private"
        public = base/"public"
        m.run("openssl","genpkey","-algorithm","ED25519","-out",key)
        m.run("openssl","pkey","-in",key,"-pubout","-out",public)
        m.run("openssl","pkeyutl","-sign","-rawin","-inkey",key,"-in",kit/"kit.json","-out",kit/"kit.json.sig")
        cls.work = base/"verified"
        cls.work.mkdir()
        cls.kit, archive = m.integrated_payload(kit, cls.work, public, json.loads((kit/"kit.json").read_bytes())["channel"]=="development")
        subprocess.run(["/usr/bin/python3","-I",cls.work/"mate-install.py","--help"],check=True,capture_output=True)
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
        config = dict(LoadState="loaded",WorkingDirectory="/home/deck/homebrew/services",
                      Environment="UNPRIVILEGED_PATH=/home/deck/homebrew PRIVILEGED_PATH=/home/deck/custom-loader")
        unit.write_text(json.dumps(config))
        self.assertEqual(m.loader_root(self.root,"deck"),self.location)
        with self.assertRaises(ValueError):
            m.loader_root(self.root,"other")

    def test_external_privileged_plugin_root(self):
        unit = dict(LoadState="loaded",WorkingDirectory="/home/deck/custom/services",
                    Environment="PRIVILEGED_PATH=/opt/loader UNPRIVILEGED_USER=deck")
        location = m.loader_location(unit,Path("/home/deck"),"deck")
        plugins = self.root/"opt/loader/plugins"
        plugins.mkdir(parents=True)
        self.install(location)
        self.assertTrue((plugins/m.APP/"plugin.json").exists())
        with self.tx.lock():
            m.remove_installation(self.tx,"purge")
        self.assertEqual(list(plugins.iterdir()),[])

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
                discoverable = [entry.name for entry in self.plugins.iterdir() if (entry/"plugin.json").is_file()]
                self.assertEqual(discoverable,[m.APP])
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

    def test_live_handshake_checks_service_identity(self):
        from types import SimpleNamespace
        owner = ":1.23"
        version = {k:{"type":t,"data":v} for k,t,v in (
            ("product_version","s",self.runtime["version"]),("source_sha","s",self.runtime["source_sha"]),
            ("api_major","u",1),("api_minor","u",1),("configuration_schema","u",1),
            ("features","as",["configuration.cas","actions.async","status.discovery","events.cec"]))}
        state = {"session_state":{"type":"s","data":"connected"}}
        def replies():
            wire = [owner,version,{"revision":{"type":"t","data":2**63}},state]
            return [*(SimpleNamespace(stdout=json.dumps({"data":[v]})) for v in wire),
                    SimpleNamespace(stdout="MainPID=10\nInvocationID="+"a"*32),
                    SimpleNamespace(stdout=json.dumps({"data":[owner]}))]
        with patch.object(m,"run",side_effect=replies()):
            self.assertEqual(m.live_runtime(self.runtime)[1],2**63)
        for key,value in (("source_sha","a"*40),("api_major",2),("api_minor",0),("configuration_schema",2),("features",[])):
            with self.subTest(key=key), patch.dict(version[key],data=value), patch.object(m,"run",side_effect=replies()):
                with self.assertRaisesRegex(ValueError,"incompatible"):
                    m.live_runtime(self.runtime)

    def test_normal_install_cannot_skip_deferred_frontend_handshake(self):
        original = self.install(None)
        with patch.object(m,"live_runtime",side_effect=ValueError("offline")) as handshake:
            with self.assertRaisesRegex(ValueError,"offline"):
                self.install(self.location)
            handshake.assert_called_once_with(original)
        self.assertEqual(original,m.read_record(self.tx.receipt))
        self.assertFalse((self.plugins/m.APP).exists())
