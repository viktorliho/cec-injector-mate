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

    def historical_fixture(self):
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
        return old_sha, live, old_config

    def test_historical_migration(self):
        old_sha, live, old_config = self.historical_fixture()
        template = Path(__file__).resolve().parents[4] / "packaging/linux/org.cecinjector.Mate.conf"
        policy = self.root / "etc/dbus-1/system.d/org.cecinjector.Mate.conf"
        policy.write_bytes(b"".join(line for line in template.read_bytes().splitlines(True)
                                    if b'GetVersionInfo' not in line))
        self.put(m.CACHE,"version=2\naddress=2000\ntopology=topology-v1:0123456789abcdef\n")
        r = self.install()
        self.assertEqual(r["previous_release"],"releases/"+old_sha)
        self.assertTrue(r["historical_desktop_files"])
        self.assertTrue((m.rooted(self.root,m.BASE)/r["previous_release"]).is_dir())
        self.assertEqual(old_config,live.read_bytes())
        self.assertEqual(old_config,m.rooted(self.root,m.BACKUP).read_bytes())

        self.remove()
        self.assertFalse(m.rooted(self.root,m.BASE).exists())

    def test_historical_adoption(self):
        sha, _, _ = self.historical_fixture()
        base = m.rooted(self.root,m.BASE/"releases"/sha)
        lines = [f"{m.digest(p)}  ./{sha}/{p.relative_to(base)}" for p in base.rglob("*") if p.is_file()]
        with self.tx.lock(), self.tx.workspace() as work:
            r = m.legacy_receipt(self.tx,"\n".join(lines),work)
            m.save(self.tx.receipt,r)
        self.remove()
        self.assertFalse(base.exists())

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

    def remove(self, action="purge", **kwargs):
        with self.tx.lock():
            m.remove_installation(self.tx,action,**kwargs)

    def test_purge_cleanliness_and_reinstall(self):
        device = self.usb()
        # The OS provides these shared directories independently of Mate.
        for directory in ("/opt","/var/lib","/etc/systemd/system","/etc/udev/rules.d",
                          "/etc/polkit-1/rules.d","/etc/dbus-1/system.d","/etc/atomic-update.conf.d"):
            (self.root / directory[1:]).mkdir(parents=True,exist_ok=True)
        def snapshot():
            return {p.relative_to(self.root): (p.lstat().st_mode,
                    os.readlink(p) if p.is_symlink() else m.digest(p) if p.is_file() else None)
                    for p in self.root.rglob("*")}
        before = snapshot()
        self.install(device)
        self.remove()
        self.remove()
        self.assertEqual(before,snapshot())
        for path in (m.STATE,m.DATA,m.CONF,m.BASE):
            self.assertFalse(m.rooted(self.root,path).exists())
        self.assertEqual(self.install(device)["device"],device)

    def test_retain_reinstall(self):
        dev = self.usb()
        self.install(dev)
        policy = m.rooted(self.root,m.LIVE)
        policy.write_bytes(policy.read_bytes()+b"revision=62\n")
        expected = policy.read_bytes()
        self.remove("uninstall")
        self.remove("uninstall")
        self.assertEqual(set(self.tx.state.iterdir()),{self.tx.state/"lock",m.rooted(self.root,m.RETAINED)})
        self.install(dev)
        self.assertEqual(expected,policy.read_bytes())
        self.assertEqual(expected,m.rooted(self.root,m.BACKUP).read_bytes())

    def test_unpaired_purge(self):
        self.install()
        self.remove()
        self.assertFalse(self.tx.state.exists())
        self.assertEqual(0,self.host.starts)

    def test_missing_removal_receipt(self):
        self.install()
        self.tx.receipt.unlink()
        with self.assertRaisesRegex(ValueError,"No ownership receipt"):
            self.remove()

    def test_corrupt_removal_receipt(self):
        self.install()
        self.tx.receipt.write_text("bad")
        with self.assertRaises(ValueError):
            self.remove()
        self.assertIsNotNone(m.current(self.root))

    def test_receipt_path_escape(self):
        self.install()
        r=json.loads(self.tx.receipt.read_bytes())
        r["release_files"]["../../etc/unrelated"]=[420,m.digest(self.sentinel)]
        m.save(self.tx.receipt,r)
        with self.assertRaisesRegex(ValueError,"Unsafe inventory"):
            self.remove()

    def test_foreign_release_file(self):
        self.install()
        (m.rooted(self.root,m.CURRENT)/"foreign").write_text("keep")
        with self.assertRaisesRegex(ValueError,"Foreign entry"):
            self.remove()

    def test_removal_symlink_escape(self):
        self.install(self.usb())
        live=m.rooted(self.root,m.LIVE)
        live.unlink()
        live.symlink_to(self.sentinel)
        with self.assertRaisesRegex(ValueError,"symlink"):
            self.remove()

    def test_partial_repair(self):
        dev=self.usb()
        self.install(dev)
        starts=self.host.starts
        unit=m.rooted(self.root,m.FILES[-1])
        policy=m.rooted(self.root,m.LIVE)
        old=policy.read_bytes()
        expected=unit.read_bytes()
        unit.unlink()
        with self.tx.lock():
            m.repair(self.tx)
        self.assertEqual(expected,unit.read_bytes())
        self.assertEqual(old,policy.read_bytes())
        self.assertEqual(self.host.starts,starts)

    def test_interrupted_removals(self):
        for action in ("uninstall","purge"):
            with self.subTest(action=action):
                self.install(self.usb() if not (self.root/"sys").exists() else dict(vid="cafe",pid="cec1",serial="FIRST"))
                def crash(phase):
                    if phase=="file":
                        raise KeyboardInterrupt()
                with self.assertRaises(KeyboardInterrupt):
                    self.remove(action,fault=crash)
                with self.tx.lock():
                    self.tx.restore()
                    self.tx.restore()
                self.assertIsNone(m.current(self.root))
                self.assertFalse(self.host.active)

    def test_decky_cleanup(self):
        self.install()
        foreign=self.put("/home/deck/homebrew/plugins/NonSteamLaunchers/plugin.json","foreign")
        own=self.put("/home/deck/homebrew/plugins/"+m.APP+"/plugin.json","mate")
        r=json.loads(self.tx.receipt.read_bytes())
        r["decky"]=dict(id=m.APP,created=True,files=m.contents(own.parent))
        m.save(self.tx.receipt,r)
        self.remove()
        self.assertTrue(foreign.exists())
        self.assertFalse(own.parent.exists())

    def test_externally_removed_plugin(self):
        self.install()
        r=json.loads(self.tx.receipt.read_bytes())
        r["decky"]=dict(id=m.APP,created=True,files={"plugin.json":[420,"0"*64]})
        m.save(self.tx.receipt,r)
        self.remove()
        self.assertFalse(self.tx.receipt.exists())

    def test_wake_before_install(self):
        from unittest.mock import Mock, patch
        device=self.usb()
        root=m.Path("/")
        for initial in ("enabled","disabled"):
            with self.subTest(initial=initial):
                snap=dict(port="1-1",enumeration="4",boot="same",wake=initial)
                tx=Mock(root=root)
                with patch.object(m,"usb_policy",side_effect=[dict(snap,wake="enabled"),snap]), patch.object(m,"selected_device",return_value=None):
                    m.restore_device_policy(tx,dict(device=device,original_usb=snap))
                tx.system.wake_state.assert_called_once_with(device,initial)

    def test_disconnected_removal(self):
        self.install(self.usb())
        shutil.rmtree(self.root/"sys")
        self.remove()
        self.assertFalse(self.host.active)

    def test_changed_enumeration_preserves_wake(self):
        from unittest.mock import Mock, patch
        device=self.usb()
        tx=Mock(root=m.Path("/"))
        old=dict(port="1-1",enumeration="3",boot="same",wake="disabled")
        with patch.object(m,"usb_policy",return_value=dict(old,enumeration="5",wake="enabled")):
            m.restore_device_policy(tx,dict(device=device,original_usb=old))
        tx.system.wake_state.assert_not_called()

    def test_acl_change_after_install_preserved(self):
        from unittest.mock import patch
        node=self.put("/dev/ttyACM0","fixture")
        with patch.object(m,"node_policy",return_value={"inode":3,"rdev":4,"acl":"new"}), patch.object(m.os,"chown") as mutate:
            m.restore_node(node,{"inode":3,"rdev":4,"acl":"old"},{"inode":3,"rdev":4,"acl":"mate"})
            mutate.assert_not_called()

    def test_ownership_recovery_requires_stock_nodes(self):
        from unittest.mock import Mock, patch
        dev=self.usb()
        tx=Mock(root=m.Path("/"))
        with patch.object(m,"usb_policy",return_value=None), patch.object(m,"discover",return_value=[]), patch.object(m.Path,"exists",return_value=True), patch.object(m,"node_policy",return_value=dict(uid=974,gid=974,acl="")):
            with self.assertRaisesRegex(ValueError,"still references"):
                m.restore_device_policy(tx,dict(device=dev,account="created",account_uid_gid=[974,974]))

    def test_shared_group_and_collisions(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        r=dict(account="created",account_uid_gid=[100,101])
        user=SimpleNamespace(pw_gid=101,pw_uid=102,pw_name=m.APP,pw_dir=str(m.DATA),pw_shell="/bin/nologin")
        group=SimpleNamespace(gr_name=m.APP,gr_mem=["other"])
        with patch.object(m.pwd,"getpwnam",return_value=user),patch.object(m.grp,"getgrgid",return_value=group),patch.object(m.pwd,"getpwall",return_value=[user]):
            with self.assertRaisesRegex(ValueError,"Shared"):
                m.account_removal(r)
            group.gr_mem=[]
            with self.assertRaisesRegex(ValueError,"Changed"):
                m.account_removal(r)
            self.assertIsNone(m.account_removal(dict(account="preexisting")))

    def test_targeted_trigger_with_two_adapters(self):
        from unittest.mock import patch
        dev=self.usb()
        self.usb("2-2","SECOND","ttyACM1")
        self.assertEqual(["FIRST"],[d["serial"] for d in m.discover(self.root,dev)])
        with patch.object(m,"selected_device",return_value=dict(port="1-1",tty="ttyACM0")),patch.object(m,"run") as cmd:
            m.Services().reload(dev)
        triggers=[str(c.args) for c in cmd.call_args_list if "trigger" in c.args]
        self.assertEqual(len(triggers),3)
        self.assertFalse(any("--subsystem-match=tty" in s or "2-2" in s for s in triggers))

    def test_interrupted_stop(self):
        self.install(self.usb())
        def crash(phase):
            if phase=="stop":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.remove("purge",fault=crash)
        with self.tx.lock():
            self.tx.restore()
        self.assertFalse(self.tx.state.exists())
        self.assertEqual(1,self.host.starts)

    def test_dry_run_preserves_every_file(self):
        self.install(self.usb())
        snapshot=lambda: {p:m.digest(p) for p in self.root.rglob("*") if p.is_file()}
        before=snapshot()
        self.remove(dry=True)
        self.assertEqual(before,snapshot())
        self.assertTrue(self.host.active)

    def test_repair_missing_pointer_stays_unpaired(self):
        self.install()
        m.rooted(self.root,m.CURRENT).unlink()
        with self.tx.lock():
            m.repair(self.tx)
        self.assertIsNotNone(m.current(self.root))
        self.assertFalse(self.host.active)
        self.assertFalse(m.rooted(self.root,m.IDENT).exists())

    def test_interrupted_repair_reconciles_backup(self):
        from unittest.mock import patch
        self.install(self.usb())
        live=m.rooted(self.root,m.LIVE)
        expected=live.read_bytes()
        live.unlink()
        original=m.write
        def crash(path,*args,**kwargs):
            if path==live:
                raise KeyboardInterrupt()
            original(path,*args,**kwargs)
        with self.tx.lock(),patch.object(m,"write",side_effect=crash),self.assertRaises(KeyboardInterrupt):
            m.repair(self.tx)
        self.assertFalse(self.host.active)
        with self.tx.lock():
            self.tx.restore()
        self.assertEqual(live.read_bytes(),expected)
        self.assertTrue(self.host.active)

    def test_refuse_unexplained_state(self):
        self.install()
        foreign=self.tx.state/"outside-contract"
        foreign.write_text("user data")
        with self.assertRaisesRegex(ValueError,"residual"):
            self.remove()
        self.assertTrue(foreign.exists())

    def test_retained_purge_without_reinstall(self):
        self.install(self.usb())
        self.remove("uninstall")
        self.remove("purge")
        self.assertFalse(self.tx.state.exists())

    def test_user_export_preserved(self):
        export=self.put("/home/deck/Documents/cec-injector-diagnostics.tar.gz","user copy")
        self.install()
        self.remove()
        self.assertTrue(export.exists())

    def test_stock_acl_replay_on_same_node(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        node=self.put("/dev/test-node","inert")
        expected=dict(inode=node.stat().st_ino,rdev=10,mode=0o660,uid=0,gid=18,acl="user::rw-\ngroup::rw-\nother::---")
        applied=dict(expected,uid=962,gid=959,mode=0o600)
        st=SimpleNamespace(st_mode=0o020600,st_ino=expected["inode"],st_rdev=10)
        with patch.object(m,"node_policy",side_effect=[applied,expected]) as observe, patch.object(m.os,"fstat",return_value=st), patch.object(m.os,"chown") as chown, patch.object(m.os,"chmod") as chmod, patch.object(m,"run") as command:
            m.restore_node(node,expected,applied)
        self.assertEqual(chown.call_args.args[1:],(0,18))
        self.assertEqual(chmod.call_args.args[1],0o660)
        self.assertEqual(command.call_args.kwargs["input"],expected["acl"]+"\n")
        self.assertEqual(observe.call_count,2)

    def test_failed_file_removal_recovers(self):
        from unittest.mock import patch
        self.install(self.usb())
        with patch.object(m,"remove_verified",side_effect=PermissionError("denied")),self.assertRaises(PermissionError):
            self.remove()
        self.assertEqual(m.read_record(self.tx.journal)["action"],"purge")
        with self.tx.lock():
            self.tx.restore()
        self.assertFalse(self.tx.state.exists())
