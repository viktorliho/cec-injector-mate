"""Run with MATE_TEST_COMPONENTS pointing to the controlled build's components."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("installer", Path(__file__).resolve().parents[1] / "mate-install.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Services:
    def __init__(self):
        self.active = False
        self.enabled = [False, False]
        self.fail = False
        self.starts = 0

    def state(self):
        return dict(active=self.active, enabled=self.enabled.copy())

    def enable(self, flags):
        self.enabled = flags.copy()

    def reload(self, device):
        pass

    def start(self):
        self.active = True
        self.starts += 1

    def stop(self):
        self.active = False

    def health(self):
        if self.fail:
            raise ValueError("injected health failure")


class Installation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.kit = Path(cls.temp.name)
        components = Path(os.environ["MATE_TEST_COMPONENTS"])
        record = next(components.glob("*steamos-x86_64.tar.zst.record.json"))
        cls.rec = json.loads(record.read_bytes())
        # Use an explicitly development-only signed envelope even for a tagged CI build.
        cls.rec.update(channel="development", tag=None)
        (cls.kit / "runtime.record.json").write_text(json.dumps(cls.rec))
        shutil.copy(components / cls.rec["filename"], cls.kit)
        key = cls.kit / "private"
        cls.pub = cls.kit / "public"
        m.run("openssl","genpkey","-algorithm","ED25519","-out",key)
        m.run("openssl","pkey","-in",key,"-pubout","-out",cls.pub)
        m.run("openssl","pkeyutl","-sign","-rawin","-inkey",key,"-in",cls.kit / "runtime.record.json",
              "-out",cls.kit / "runtime.record.json.sig")
        work = cls.kit / "authenticated"
        work.mkdir()
        _, archive = m.authenticate(cls.kit, work, cls.pub, True)
        cls.bundle = m.extract(archive, work, cls.rec["source_sha"])

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.host = Services()
        self.tx = m.Transaction(self.root, self.host)
        self.put("/usr/lib/rauc/atomic-update-keep.conf","/etc/atomic-update.conf.d/*.conf\n")
        self.put("/usr/lib/holo/holo-sync-var",'ATOMIC_UPDATE_CONF_D=/etc/atomic-update.conf.d\n--include="*/" --include-from="${config}"')
        self.sentinel = self.put("/etc/unrelated", "untouched")
        self.addCleanup(lambda: self.assertEqual(self.sentinel.read_text(),"untouched"))

    def put(self, path, value):
        p = self.root / str(path).lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value)
        return p

    def usb(self, port="1-1", serial="FIRST", tty="ttyACM0"):
        path = "/sys/bus/usb/devices/" + port
        for name,value in dict(idVendor="cafe", idProduct="cec1", serial=serial).items():
            self.put(path + "/" + name, value)
        interface = self.put(path + "/interface/bInterfaceClass","02").parent
        link = self.root / "sys/class/tty" / tty / "device"
        link.parent.mkdir(parents=True)
        link.symlink_to(interface)
        node = self.put("/dev/" + tty, "")
        stable = self.root / "dev/serial/by-id"
        stable.mkdir(parents=True, exist_ok=True)
        (stable / ("usb-injector-" + serial + "-" + port)).symlink_to(node)
        return dict(vid="cafe",pid="cec1",serial=serial)

    def install(self, device=None, fault=lambda p: None):
        with self.tx.lock(), tempfile.TemporaryDirectory(dir=self.root) as temp:
            self.tx.restore()
            return self.tx.install(self.bundle,self.rec,device,"deck",Path(temp),fault)

    def test_unpaired(self):
        r = self.install()
        self.assertIsNone(r["device"])
        self.assertFalse(any(m.rooted(self.root,p).exists() for p in m.FILES))
        self.assertEqual(r,self.install())

    def test_finish_pairing_and_retry(self):
        self.install()
        dev = self.usb()
        paired = self.install(dev)
        self.assertEqual(dev, paired["device"])
        self.assertEqual(paired,self.install(dev))
        self.assertEqual(1,self.host.starts)
        self.assertEqual(m.rooted(self.root,m.REG).read_bytes(),
                         (self.bundle/"installation/steamos/cec-injector-mate.conf").read_bytes())

    def test_multiple_ports(self):
        self.usb()
        self.usb("2-2","SECOND","ttyACM1")
        self.assertEqual(len(m.discover(self.root)),2)

    def test_duplicate(self):
        self.usb()
        self.usb("2-2","FIRST","ttyACM1")
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            m.discover(self.root)

    def test_disappeared(self):
        with self.assertRaisesRegex(ValueError,"disappeared"):
            self.install(dict(vid="cafe",pid="cec1",serial="GONE"))

    def test_unplugged(self):
        r = self.install(self.usb())
        shutil.rmtree(self.root / "sys")
        self.assertEqual(self.install()["device"],r["device"])

    def test_conflicting_identity(self):
        self.install()
        (m.rooted(self.root,m.CURRENT)/"packages.tsv").write_text("modified")
        with self.assertRaisesRegex(ValueError,"Different installed bytes"):
            self.install()

    def test_concurrent(self):
        with self.tx.lock(), self.assertRaises(BlockingIOError):
            self.install()

    def test_health_rollback(self):
        self.install()
        before = self.tx.receipt.read_bytes()
        self.host.fail = True
        with self.assertRaisesRegex(ValueError,"health failure"):
            self.install(self.usb())
        self.assertFalse(self.host.active)
        self.assertEqual(self.tx.receipt.read_bytes(),before)
        self.assertFalse(m.rooted(self.root,m.LIVE).exists())

    def test_interrupted_pointer(self):
        def crash(phase):
            if phase == "pointer":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.install(self.usb(), crash)
        self.assertTrue(self.tx.journal.exists())
        with self.tx.lock():
            self.tx.restore()
        self.assertIsNone(m.current(self.root))
        self.assertFalse(self.host.active)

    def test_staging_interrupted(self):
        def crash(phase):
            if phase == "staging":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.install(fault=crash)
        self.assertIsNone(m.current(self.root))
        self.install()

    def test_configuration(self):
        self.install(self.usb())
        live = m.rooted(self.root,m.LIVE)
        data = live.read_bytes() + b"revision=42\n"
        live.write_bytes(data)
        self.install()
        self.assertEqual(m.rooted(self.root,m.BACKUP).read_bytes(),data)
        self.assertEqual(live.read_bytes(),data)

    def test_bad_config(self):
        self.install(self.usb())
        self.put(m.LIVE,"corrupt")
        with self.assertRaises(subprocess.CalledProcessError):
            self.install()

    def test_newer_backup(self):
        self.install(self.usb())
        p = m.rooted(self.root,m.BACKUP)
        p.write_bytes(p.read_bytes() + b"revision=42\n")
        with self.assertRaises(subprocess.CalledProcessError):
            self.install()

    def test_unsafe_archive(self):
        for name, link in [("bundle/../outside",False), ("bundle/link",True)]:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=self.root) as temp:
                work = Path(temp)
                buf = io.BytesIO()
                with tarfile.open(fileobj=buf,mode="w") as tar:
                    ti = tarfile.TarInfo(name)
                    if link:
                        ti.type = tarfile.SYMTYPE
                        ti.linkname = "/etc/passwd"
                    tar.addfile(ti)
                archive = work/"bad.zst"
                archive.write_bytes(m.run("zstd","-c",input=buf.getvalue(),stdout=subprocess.PIPE).stdout)
                with self.assertRaises(ValueError):
                    m.extract(archive,work,self.rec["source_sha"])

    def test_preflight(self):
        self.assertIn("x86-64 is required",m.preflight(self.root,"arm64"))
        self.assertIn("SteamOS is required",m.preflight(self.root,"x86_64"))

    def test_corrupt_archive(self):
        kit = self.root / "kit"
        kit.mkdir()
        for name in ("runtime.record.json","runtime.record.json.sig",self.rec["filename"]):
            shutil.copy(self.kit/name,kit)
        (kit/self.rec["filename"]).write_bytes(bytes(self.rec["size"]))
        with self.assertRaisesRegex(ValueError,"digest"):
            m.authenticate(kit,self.root,self.pub,True)

    def test_historical_migration(self):
        source = Path(__file__).resolve().parents[4]
        gui = self.root/"old-bundle"
        gui.mkdir()
        old_sha = "1"*40
        lines = ["Mate commit: " + old_sha]
        for label, name in (("Executable","bin/cec-injector-mate"),("GUI executable","bin/cec-injector-mate-gui"),
                            ("libcec.so.7","lib/libcec.so.7"),("libp8-platform.so.2","lib/libp8-platform.so.2")):
            p = gui/name
            p.parent.mkdir(exist_ok=True)
            p.write_text(name)
            p.chmod(0o755)
            lines.append(label + " SHA-256: " + m.digest(p))
        shutil.copytree(source/"applications/gui/resources/icon/hicolor",gui/"share/icons/hicolor")
        (gui/"MANIFEST.txt").write_text("\n".join(lines)+"\n")
        env = dict(m.ENV, CEC_MATE_ROOT=str(self.root), CEC_MATE_DESKTOP_HOME=str(self.root/"home/deck"),
                   CEC_MATE_STEAMOS_TEST="1", CEC_MATE_STEAMOS_KEEP_CONF=str(self.root/"usr/lib/rauc/atomic-update-keep.conf"),
                   CEC_MATE_STEAMOS_SYNC_SCRIPT=str(self.root/"usr/lib/holo/holo-sync-var"))
        m.run(source/"packaging/linux/install.sh","--desktop-user","deck",gui,"cafe","cec1","FIRST",env=env)
        self.usb()
        live = m.rooted(self.root,m.LIVE)
        old_config = live.read_bytes() + b"revision=42\n"
        live.write_bytes(old_config)
        r = self.install()
        self.assertEqual(r["previous_release"],"releases/"+old_sha)
        self.assertTrue(r["historical_desktop_files"])
        self.assertTrue((m.rooted(self.root,m.BASE)/r["previous_release"]).is_dir())
        self.assertEqual(old_config,live.read_bytes())
        self.assertEqual(old_config,m.rooted(self.root,m.BACKUP).read_bytes())

    def test_receipt_tampering(self):
        self.install(self.usb())
        r = json.loads(self.tx.receipt.read_bytes())
        r["source_sha"] = "0"*40
        self.tx.receipt.write_text(json.dumps(r))
        with self.assertRaisesRegex(ValueError,"pointer disagree"):
            self.install()

    def test_foreign_integration(self):
        self.put(m.FILES[-1], "unowned unit")
        with self.assertRaisesRegex(ValueError,"Unowned"):
            self.install(self.usb())

    def test_backup_restored(self):
        self.install(self.usb())
        live = m.rooted(self.root,m.LIVE)
        live.unlink()
        self.install()
        self.assertEqual(live.read_bytes(),m.rooted(self.root,m.BACKUP).read_bytes())

    def test_same_revision_conflict(self):
        self.install(self.usb())
        backup = m.rooted(self.root,m.BACKUP)
        backup.write_bytes(backup.read_bytes().replace(b"power_on_boot=true",b"power_on_boot=false"))
        with self.assertRaises(subprocess.CalledProcessError):
            self.install()

    def test_no_boot_start(self):
        from unittest.mock import patch
        with patch.object(m, "run") as command:
            services = m.Services()
            services.enable([True, True])
            services.start()
            self.assertEqual(command.call_args_list[-1].args,("systemctl","start",m.UNITS[0]))
            self.assertFalse(any(c.args[1] in ("restart","start") and m.UNITS[1] in c.args for c in command.call_args_list))

    def test_disconnect_after_pointer_swap(self):
        dev = self.usb()
        def unplug(phase):
            if phase == "pointer":
                shutil.rmtree(self.root / "sys")
        with self.assertRaisesRegex(ValueError, "disconnected before activation"):
            self.install(dev, unplug)
        self.assertIsNone(m.current(self.root))
        self.assertFalse(self.host.active)
        self.assertFalse(any(self.host.enabled))

    def test_integrity_signature(self):
        kit = self.root / "kit"
        kit.mkdir()
        shutil.copyfile(self.kit / "runtime.record.json", kit / "runtime.record.json")
        (kit / "runtime.record.json.sig").write_bytes(bytes(64))
        with self.assertRaises(subprocess.CalledProcessError):
            m.authenticate(kit,self.root,self.pub,True)

    def test_acm_without_injector(self):
        self.usb()
        self.put("/sys/bus/usb/devices/1-1/idVendor", "1234")
        self.assertEqual(m.discover(self.root), [])

    def test_wrong_locator(self):
        self.usb()
        p, = (self.root / "dev/serial/by-id").iterdir()
        p.unlink()
        p.symlink_to(self.put("/dev/another",""))
        with self.assertRaisesRegex(ValueError, "stable tty locator"):
            m.discover(self.root)

    def test_rollback_active_upgrade(self):
        self.install(self.usb())
        before = self.tx.receipt.read_bytes()
        prior = m.current(self.root)
        self.rec = dict(self.rec, source_sha="2"*40, sha256="2"*64)
        self.host.fail = True
        with self.assertRaisesRegex(ValueError, "health failure"):
            self.install()
        self.assertEqual(prior, m.current(self.root))
        self.assertEqual(before, self.tx.receipt.read_bytes())
        self.assertTrue(self.host.active)
        self.assertEqual(self.host.enabled,[True,True])

    def test_systemd_foreign_link(self):
        unit = m.UNITS[0]
        link = self.root/"etc/systemd/system/multi-user.target.wants"/unit
        link.parent.mkdir(parents=True)
        link.symlink_to("/etc/unrelated")
        with self.assertRaisesRegex(ValueError,"enablement link"):
            self.install(self.usb())
