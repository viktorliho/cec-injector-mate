#!/usr/bin/python3 -I
"""Desktop installation of a locally authenticated SteamOS runtime."""
import argparse
import contextlib
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

APP = "cec-injector-mate"
BASE = Path("/opt") / APP
STATE = Path("/var/lib/cec-injector-mate-installer")
CURRENT = BASE / "current"
CONF = Path("/etc") / APP
DATA = Path("/var/lib") / APP
LIVE = CONF / "runtime/config.conf"
BACKUP = DATA / "runtime-config.backup"
IDENT = CONF / "installation.conf"
IDENT_COPY = DATA / "installation/installation.conf"
REG = Path("/etc/atomic-update.conf.d") / (APP + ".conf")
UNITS = (APP + ".service", APP + "-boot.service")
RULES = ("71-cec-injector-mate-wakeup", "80-cec-injector-mate-device",
         "80-cec-injector-mate-platform")
FILES = (LIVE, BACKUP, IDENT, IDENT_COPY, REG,
         Path("/etc/dbus-1/system.d/org.cecinjector.Mate.conf"),
         Path("/etc/polkit-1/rules.d/49-cec-injector-mate-suspend.rules"),
         *(Path("/etc/udev/rules.d") / (r + ".rules") for r in RULES),
         *(Path("/etc/systemd/system") / u for u in UNITS))
USB = {("cafe", "cec1"): "CEC Injector RP2040 reference adapter"}
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}
TRUST = Path("/var/lib/cec-injector-mate-installer-trust/publisher.pem")
DEV_TRUST = Path("/var/lib/cec-injector-mate-installer-trust/development.pem")


def require(value, message):
    if not value:
        raise ValueError(message)


def run(*args, **kw):
    return subprocess.run(args, check=True, timeout=60, env=kw.pop("env", ENV), **kw)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def rooted(root, path):
    return root / path.relative_to("/")


def plain(path):
    for part in (path, *path.parents):
        require(not part.is_symlink(), f"Unexpected symlink: {part}")
    return path


def sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, data, mode=0o600, owner=None):
    plain(path.parent).mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            if owner:
                os.fchown(out.fileno(), *owner)
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
        os.replace(name, path)
        sync(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def save(path, obj):
    write(path, (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode())


def discover(root):
    devices = []
    candidates = []
    serials = set()
    ttydir = rooted(root, Path("/sys/class/tty"))
    for link in sorted(rooted(root, Path("/sys/bus/usb/devices")).glob("*")):
        usb = link.resolve()
        if not (usb / "idVendor").exists() or not (usb / "idProduct").exists():
            continue
        vid, pid = ((usb / field).read_text().strip().lower() for field in ("idVendor", "idProduct"))
        if (vid, pid) not in USB:
            continue
        serial = (usb / "serial").read_text().strip()
        require(re.fullmatch(r"[A-Za-z0-9._:-]{1,126}", serial), "Unsupported USB serial")
        require(serial not in serials, f"Duplicate Injector identity at port {link.name}")
        serials.add(serial)
        candidates.append((usb, link.name, vid, pid, serial))
    for usb, port, vid, pid, serial in candidates:
        ports = []
        for tty in ttydir.glob("ttyACM*"):
            interface = (tty / "device").resolve()
            if usb in interface.parents and (interface / "bInterfaceClass").is_file():
                if (interface / "bInterfaceClass").read_text().strip() == "02":
                    ports.append(tty.name)
        require(len(ports) == 1, f"Injector at {port} has no unique CDC tty")
        stable = rooted(root, Path("/dev/serial/by-id"))
        locators = [p for p in stable.glob("*") if p.is_symlink() and serial in p.name]
        require(len(locators) == 1 and locators[0].resolve() == rooted(root, Path("/dev") / ports[0]),
                f"Injector at {port} has no unique stable tty locator")
        devices.append(dict(vid=vid, pid=pid, serial=serial, port=port,
                            tty=ports[0], description=USB[vid, pid]))
    return devices


def preflight(root, arch):
    errors = []
    release = rooted(root, Path("/etc/os-release"))
    if not release.exists() or not re.search(r'^ID="?steamos"?$', release.read_text(), re.M):
        errors.append("SteamOS is required")
    if arch != "x86_64":
        errors.append("x86-64 is required")
    for name in ("systemctl udevadm busctl sudo openssl zstd python3 useradd runuser journalctl "
                 "systemd-inhibit getent sha256sum tar awk od sed install sync diff find tr cmp mktemp grep cut head "
                 "sort wc cat chmod chown cp mv ln rm rmdir id dirname basename tail userdel uniq rsync stat date sleep readlink").split():
        if not shutil.which(name, path=ENV["PATH"]):
            errors.append("Missing utility " + name)
    for name in ("/run/systemd/system", "/run/udev", "/run/dbus/system_bus_socket",
                 "/lib64/ld-linux-x86-64.so.2", "/usr/lib/rauc/atomic-update-keep.conf",
                 "/usr/lib/holo/holo-sync-var"):
        if not rooted(root, Path(name)).exists():
            errors.append("Missing " + name)
    for directory in ("/opt", "/etc", "/var/lib"):
        p = rooted(root, Path(directory))
        if not p.is_dir() or os.statvfs(p).f_flag & os.ST_RDONLY:
            errors.append("Writable filesystem required at " + directory)
        elif shutil.disk_usage(p).free < 64 * 1024**2:
            errors.append("64 MiB free space required at " + directory)
    if root == Path("/") and not errors:
        for cmd in (("busctl","--system","list"), ("udevadm","control","--ping"),
                    ("systemctl","show","--property=Version")):
            # udev control is privileged. Check the running daemon as a desktop user.
            if cmd[0] == "udevadm" and os.geteuid() != 0:
                cmd = ("systemctl","is-active","systemd-udevd.service")
            try:
                run(*cmd, stdout=subprocess.DEVNULL)
            except subprocess.SubprocessError:
                errors.append("Unavailable system facility: " + cmd[0])
        for unit in ("linux-hdmi-cec.service", UNITS[1]):
            if subprocess.run(["systemctl","is-active","--quiet",unit],env=ENV,timeout=10).returncode == 0:
                errors.append("Conflicting active service: " + unit)
        if not Path("/usr/share/dbus-1/system.conf").read_text().count("<includedir>/etc/dbus-1/system.d</includedir>"):
            errors.append("System bus policy include is missing")
        try:
            grp.getgrnam("video")
        except KeyError:
            errors.append("Missing DRM video group")
    return errors


def authenticate(kit, work, key, development):
    meta = work / "metadata"
    signature = work / "signature"
    src = "runtime.record.json" if development else "release.json"
    for name, dest in ((src, meta), (src + ".sig" if development else "release.sig", signature)):
        p = kit / name
        require(p.is_file() and p.stat().st_size < 2**20, "Invalid " + name)
        shutil.copyfile(p, dest)
    run("openssl", "pkeyutl", "-verify", "-pubin", "-inkey", key, "-rawin",
        "-in", meta, "-sigfile", signature, stdout=subprocess.DEVNULL)
    obj = json.loads(meta.read_bytes())
    if not development:
        canonical = (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
        require(meta.read_bytes() == canonical, "Noncanonical release metadata")
        require(obj["schema"] == 1 and obj["tag"] == "v" + obj["version"] and
                obj["channel"] in ("stable", "candidate"), "Unsupported signed product metadata")
    records = [obj] if development else obj["artifacts"]
    matches = [r for r in records if r["component"] == "runtime" and r["distribution"] == "steamos-x86_64-decky"]
    require(len(matches) == 1, "Expected one authenticated runtime")
    rec = matches[0]
    require(rec["product"] == APP and re.fullmatch("[0-9a-f]{40}", rec["source_sha"]) and
            all(rec.get(k) == obj.get(k) for k in ("product", "source_sha", "tag", "version", "channel")) and
            ((rec["channel"] == "development") == development), "Incompatible runtime identity")
    require(re.fullmatch(r"[a-zA-Z0-9+. _-]+\.tar\.zst", rec["filename"]), "Unsafe archive name")
    archive = work / "runtime.zst"
    source = kit / rec["filename"]
    require(source.is_file() and 0 < source.stat().st_size == rec["size"] <= 32*1024**2,
            "Unexpected runtime size")
    shutil.copyfile(source, archive)
    require(digest(archive) == rec["sha256"], "Runtime digest mismatch")
    return rec, archive


def extract(archive, work, sha):
    seen = set()
    size = 0
    with subprocess.Popen(["zstd", "-dc", archive], stdout=subprocess.PIPE, env=ENV) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                for member in tar:
                    parts = member.name.split("/")
                    require(parts[0] == "bundle" and all(p not in ("", ".", "..") for p in parts)
                            and member.name not in seen, "Unsafe or duplicate archive path")
                    seen.add(member.name)
                    size += member.size
                    require(len(seen) <= 512 and size <= 48*1024**2, "Oversized payload")
                    path = work.joinpath(*parts)
                    if member.isdir():
                        path.mkdir(mode=0o755)
                        path.chmod(0o755)
                    else:
                        require(member.isfile() and member.mode in (0o644, 0o755), "Unsupported archive member")
                        with path.open("xb") as out:
                            shutil.copyfileobj(tar.extractfile(member), out)
                        path.chmod(member.mode)
            padding = proc.stdout.read(32769)
            require(len(padding) <= 32768 and not padding.strip(b"\0"), "Unexpected trailing archive data")
            require(proc.wait() == 0, "Invalid zstd stream")
        finally:
            proc.stdout.close()
    bundle = work / "bundle"
    run("/usr/bin/python3", "-I", bundle / "installation/linux/headless-payload.py", "verify", bundle)
    require("Mate commit: " + sha in (bundle / "MANIFEST.txt").read_text().splitlines(), "Manifest SHA mismatch")
    return bundle


def contents(path):
    result = {}
    for p in sorted(path.rglob("*")):
        s = p.lstat()
        if os.geteuid() == 0:
            require(s.st_uid == 0 and not s.st_mode & 0o022, f"Unsafe release ownership: {p}")
        require(stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode), f"Unexpected release entry {p}")
        result[str(p.relative_to(path))] = [stat.S_IMODE(s.st_mode), None if p.is_dir() else digest(p)]
    return result


def identity(device):
    return {k: device[k] for k in ("vid", "pid", "serial")} if device else None


def current(root):
    path = rooted(root, CURRENT)
    if not os.path.lexists(path):
        return None
    require(path.is_symlink(), "Current release is not a pointer")
    link = os.readlink(path)
    require(re.fullmatch("releases/[0-9a-f]{40}", link), "Unexpected current release pointer")
    require(plain(path.parent / link).is_dir(), "Current release missing")
    return link


def pointer(root, target):
    path = rooted(root, CURRENT)
    if target is None:
        path.unlink(missing_ok=True)
    else:
        require(re.fullmatch("releases/[0-9a-f]{40}", target), "Invalid pointer target")
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            p = Path(tmp) / "current"
            p.symlink_to(target)
            os.replace(p, path)
    sync(path.parent)


class Services:
    def state(self):
        def query(cmd, unit):
            return subprocess.run(["systemctl", cmd, "--quiet", unit], env=ENV, timeout=10).returncode == 0
        return {"active": query("is-active", UNITS[0]), "enabled": [query("is-enabled", u) for u in UNITS]}

    def stop(self):
        run("systemctl", "stop", UNITS[0])

    def wake_state(self, device, restore=None):
        if not device:
            return None
        for d in discover(Path("/")):
            if identity(d) == device:
                attr = Path("/sys/bus/usb/devices") / d["port"] / "power/wakeup"
                if attr.exists():
                    if restore in ("enabled", "disabled"):
                        attr.write_text(restore)
                    return attr.read_text().strip()
        return None

    def reload(self, device):
        run("systemctl", "daemon-reload")
        run("busctl", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig")
        run("udevadm", "control", "--reload-rules")
        if device:
            for sub in ("tty", "usb"):
                args = ["--subsystem-match=" + sub]
                if sub == "usb":
                    args.extend("--attr-match=" + k + "=" + device[v] for k, v in
                                (("idVendor","vid"), ("idProduct","pid"), ("serial","serial")))
                run("udevadm", "trigger", "--action=change", *args)
            run("udevadm", "trigger", "--action=change", "--subsystem-match=misc", "--sysname-match=uinput")
            run("udevadm", "settle", "--timeout=10")

    def enable(self, flags):
        for unit, enabled in zip(UNITS, flags):
            if enabled or (Path("/etc/systemd/system") / unit).exists():
                run("systemctl", "enable" if enabled else "disable", unit)

    def start(self):
        run("systemctl", "start", UNITS[0])

    def health(self):
        limit = time.monotonic() + 35
        while time.monotonic() < limit:
            if subprocess.run([CURRENT / "libexec/health-check"], env=ENV, timeout=10,
                              stdout=subprocess.DEVNULL).returncode == 0:
                run(CURRENT / "libexec/frontend-health", stdout=subprocess.DEVNULL)
                return
            time.sleep(1)
        raise ValueError("Passive main service health check failed")


def historical(root, old):
    p = plain(rooted(root, IDENT))
    backup = plain(rooted(root, IDENT_COPY))
    require(p.is_file() and backup.is_file() and p.read_bytes() == backup.read_bytes(),
            "Historical installation identity and protected copy must agree")
    fields = dict(line.split("=", 1) for line in p.read_text().splitlines())
    device = dict(zip(("vid", "pid", "serial"), (fields["CEC_MATE_" + k] for k in ("VENDOR","PRODUCT","SERIAL"))))
    require((device["vid"], device["pid"]) in USB and re.fullmatch(r"[A-Za-z0-9._:-]{1,126}", device["serial"])
            and fields["CEC_MATE_DEVICE_ID"] == "linux-usb-serial-v1:" + device["serial"].encode().hex().upper()
            and old == "releases/" + fields["CEC_MATE_RELEASE"], "Historical identity mismatch")
    release = rooted(root, BASE) / old
    manifest = dict(line.split(": ", 1) for line in plain(release / "MANIFEST.txt").read_text().splitlines() if ": " in line)
    require(manifest["Mate commit"] == fields["CEC_MATE_RELEASE"], "Historical manifest mismatch")
    if manifest.get("Bundle profile") == "steamos-x86_64-headless-v1":
        index = json.loads(plain(release / "inventory.json").read_bytes())
        for name in ("bin/cec-injector-mate", "lib/libcec.so.7", "lib/libp8-platform.so.2"):
            require(digest(plain(release / name)) == index["files"][name]["sha256"], "Historical runtime hash mismatch")
        return device, fields["CEC_MATE_DESKTOP_USER"]
    for label, path in (("Executable","bin/cec-injector-mate"), ("GUI executable","bin/cec-injector-mate-gui"),
                        ("libcec.so.7","lib/libcec.so.7"), ("libp8-platform.so.2","lib/libp8-platform.so.2")):
        require(digest(plain(release / path)) == manifest[label + " SHA-256"], "Historical hash mismatch: " + path)
    return device, fields["CEC_MATE_DESKTOP_USER"]


def render(root, bundle, work, device, desktop):
    stage = work / "integration"
    stage.mkdir()
    for item in (LIVE, BACKUP):
        src = plain(rooted(root, item))
        if src.exists():
            write(rooted(stage, item), src.read_bytes())
    if current(root) and rooted(root, IDENT).exists():
        require(any(rooted(stage, p).exists() for p in (LIVE, BACKUP)), "Both runtime configuration copies are missing")
    env = dict(ENV, CEC_MATE_ROOT=str(stage), CEC_MATE_STEAMOS_TEST="1",
               CEC_MATE_STEAMOS_KEEP_CONF=str(rooted(root, Path("/usr/lib/rauc/atomic-update-keep.conf"))),
               CEC_MATE_STEAMOS_SYNC_SCRIPT=str(rooted(root, Path("/usr/lib/holo/holo-sync-var"))))
    args = ["--desktop-user", desktop] if desktop else []
    run(bundle / "installation/linux/install.sh", *args, bundle, device["vid"], device["pid"], device["serial"],
        env=env, stdout=subprocess.DEVNULL)
    return stage


def managed_directories():
    return (CONF, LIVE.parent, DATA, IDENT_COPY.parent)


def legacy_gui(release, desktop, home):
    if not desktop or not (release / "bin/cec-injector-mate-gui").exists():
        return {}
    share = home / ".local/share"
    assets = [(release / "installation/linux/cec-injector-mate.desktop",
               share / "applications/cec-injector-mate.desktop")]
    for icon in release.glob("share/icons/hicolor/*/apps/cec-injector-mate.png"):
        assets.append((icon, share / icon.relative_to(release / "share")))
    result = {}
    for src, dst in assets:
        if os.path.lexists(dst):
            require(plain(dst).is_file() and digest(dst) == digest(plain(src)), f"Unknown legacy desktop asset: {dst}")
            result[str(dst)] = digest(dst)
    return result


class Transaction:
    def __init__(self, root, services):
        self.root = root
        self.system = services
        self.state = plain(rooted(root, STATE))
        self.receipt = self.state / "receipt.json"
        self.journal = self.state / "transaction.json"

    @contextlib.contextmanager
    def lock(self):
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        s = self.state.stat()
        require(s.st_uid == os.geteuid() and s.st_mode & 0o077 == 0, "Unsafe installer state directory")
        with (self.state / "lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    @contextlib.contextmanager
    def workspace(self):
        # A process killed during authentication or rendering leaves private scratch.
        # Only the lock holder uses this fixed directory.
        path = plain(self.state / "workspace")
        if path.exists():
            shutil.rmtree(path)
        path.mkdir(mode=0o700)
        try:
            yield path
        finally:
            shutil.rmtree(path)

    def restore(self):
        if not self.journal.exists():
            return
        j = json.loads(self.journal.read_bytes())
        if j["phase"] == "committed":
            self.journal.unlink()
            sync(self.state)
            return
        if j["phase"] == "activation":
            if self.system.state()["active"]:
                self.system.stop()
            self.system.enable(j["services"]["enabled"])
            for path in (*FILES, STATE / "receipt.json"):
                p = plain(rooted(self.root, path))
                old = j["files"][str(path)]
                if old is None:
                    p.unlink(missing_ok=True)
                else:
                    write(p, bytes.fromhex(old["hex"]), old["mode"], (old["uid"], old["gid"]))
            pointer(self.root, j["previous"])
            self.system.reload(j["device"])
            if self.root == Path("/"):
                self.system.wake_state(j["device"], j.get("wake"))
                if j.get("create_account"):
                    try:
                        user = pwd.getpwnam(APP)
                    except KeyError:
                        pass
                    else:
                        require(user.pw_dir == str(DATA) and user.pw_shell.endswith("/nologin")
                                and grp.getgrgid(user.pw_gid).gr_name == APP, "Rollback account identity mismatch")
                        run("userdel", APP)
            for directory, data in j.get("directories", {}).items():
                require(Path(directory) in managed_directories(), "Unknown journal directory")
                p = plain(rooted(self.root, Path(directory)))
                if data and p.is_dir():
                    os.chmod(p, data[0])
                    os.chown(p, data[1], data[2])
            for directory in sorted(managed_directories(), key=lambda p: -len(p.parts)):
                p = rooted(self.root, directory)
                if j.get("directories", {}).get(str(directory)) is None and p.is_dir():
                    try:
                        p.rmdir()
                    except OSError:
                        pass
        if j["created"]:
            require(re.fullmatch("[0-9a-f]{40}", j["candidate"]), "Invalid journal release")
            releases = plain(rooted(self.root, BASE) / "releases")
            dest = releases / j["candidate"]
            if dest.exists() and current(self.root) != "releases/" + j["candidate"]:
                require(contents(dest) == j["tree"], "Rollback found externally modified staged release")
                shutil.rmtree(dest)
            if "stage" in j:
                require(re.fullmatch(r"tmp[a-zA-Z0-9_]+", j["stage"]), "Invalid staging directory")
                stage = plain(releases / j["stage"])
                if stage.exists():
                    shutil.rmtree(stage)
            sync(releases)
        if j["services"]["active"] and not self.system.state()["active"]:
            self.system.start()
        self.journal.unlink()
        sync(self.state)

    def install(self, bundle, rec, selection, desktop, work, fault=lambda phase: None):
        root = self.root
        prev = current(root)
        previous = json.loads(self.receipt.read_bytes()) if self.receipt.exists() else {}
        prior = previous.get("device")
        migration = bool(prev and not previous)
        gui = previous.get("historical_desktop_files", {})
        if migration:
            prior, desktop = historical(root, prev)
            if desktop:
                home = Path(pwd.getpwnam(desktop).pw_dir) if root == Path("/") else root / "home" / desktop
                gui = legacy_gui(rooted(root, BASE) / prev, desktop, home)
        if previous:
            desktop = previous["desktop_user"] or desktop
            require(prev == "releases/" + previous["source_sha"], "Receipt and active pointer disagree")
        if prior and selection:
            require(prior == selection, "Existing installation is paired to another Injector")
        device = prior or selection
        connected = [identity(d) for d in discover(root)]
        require(not selection or selection in connected, "Selected Injector disappeared; retry discovery")
        online = bool(device and device in connected)
        tree = contents(bundle)
        dest = plain(rooted(root, BASE) / "releases" / rec["source_sha"])
        if root == Path("/"):
            for p in (dest, *dest.parents):
                if p.exists():
                    st = p.stat()
                    require(st.st_uid == 0 and not st.st_mode & 0o022, f"Unsafe release directory: {p}")
        if dest.exists():
            require(contents(dest) == tree, "Different installed bytes under the same release identity")
        if prev and previous:
            require(contents(rooted(root, BASE) / prev) == previous["release_files"], "Active payload integrity mismatch")
        previous_inventory = previous.get("retained_releases", {})
        if prev and prev != "releases/" + rec["source_sha"]:
            previous_inventory[prev] = contents(rooted(root, BASE) / prev)
        stage = render(root, bundle, work, device, desktop) if device else None
        for item in FILES:
            p = plain(rooted(root, item))
            if not p.exists():
                continue
            require(p.is_file(), f"Unexpected integration type: {p}")
            if item in (LIVE, BACKUP) and (migration or previous):
                continue
            if migration and item in (IDENT, IDENT_COPY):
                continue
            if migration:
                candidate = rooted(stage, item)
                require(candidate.is_file() and candidate.read_bytes() == p.read_bytes(),
                        f"Unrecognized historical integration: {p}")
            else:
                require(digest(p) == previous.get("integration", {}).get(str(item)), f"Unowned or modified integration: {p}")
        for rule in ("70-cec-injector-mate-device.rules", "70-cec-injector-mate-platform.rules"):
            require(not os.path.lexists(rooted(root, Path("/etc/udev/rules.d") / rule)),
                    f"Review obsolete device permissions before migration: {rule}")
        states = self.system.state()
        require(prev or not (states["active"] or any(states["enabled"])), "Unowned service integration")
        enable_links = {}
        for unit in UNITS:
            unit_path = Path("/etc/systemd/system") / unit
            link = unit_path.parent / "multi-user.target.wants" / unit
            p = rooted(root, link)
            if os.path.lexists(p):
                require(p.is_symlink() and os.readlink(p) in (str(unit_path), "../" + unit) and prev,
                        f"Unexpected enablement link: {p}")
            if device:
                enable_links[str(link)] = str(unit_path)
            require(not rooted(root, unit_path.parent / (unit + ".d")).exists(),
                    f"Review local unit overrides before installation: {unit}")
        if root == Path("/") and device:
            for unit in UNITS:
                result = subprocess.run(["systemctl","show","-p","LoadState","-p","FragmentPath",
                                         "-p","DropInPaths",unit], env=ENV,timeout=10,capture_output=True,text=True)
                props = dict(line.split("=",1) for line in result.stdout.splitlines() if "=" in line)
                if props.get("LoadState") == "not-found" and not prior:
                    continue
                require(result.returncode == 0 and props.get("DropInPaths") == "" and
                        props.get("FragmentPath") == "/etc/systemd/system/" + unit and prior,
                        f"Review unexpected systemd unit source or drop-ins: {unit}")
        if root == Path("/") and device:
            try:
                existing = pwd.getpwnam(APP)
            except KeyError:
                require(not migration, "Historical service account missing")
                try:
                    grp.getgrnam(APP)
                except KeyError:
                    pass
                else:
                    raise ValueError("Service group exists without matching account")
            else:
                require(prior and existing.pw_uid > 0 and existing.pw_gid > 0 and existing.pw_dir == str(DATA) and existing.pw_shell.endswith("/nologin")
                        and grp.getgrgid(existing.pw_gid).gr_name == APP, "Unrecognized existing service account")
        if previous and previous["source_sha"] == rec["source_sha"]:
            require(previous["runtime_sha256"] == rec["sha256"], "Conflicting archive for installed release identity")
        if previous and previous["runtime_sha256"] == rec["sha256"] and prior == device and all(
                rooted(root, Path(p)).is_file() for p in previous["integration"]) and (
                not device or (all(rooted(root,p).is_file() for p in (LIVE,BACKUP)) and rooted(root, LIVE).read_bytes() == rooted(root, BACKUP).read_bytes()
                               and (not online or states["active"] and all(states["enabled"])))):
            if online:
                self.system.health()
            return previous
        dest.parent.mkdir(parents=True, exist_ok=True)
        journal = dict(phase="staging", previous=prev, services=states, device=device,
                       candidate=rec["source_sha"], created=not dest.exists(), tree=tree)
        save(self.journal, journal)
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                journal["stage"] = Path(tmp).name
                save(self.journal, journal)
                candidate = Path(tmp) / "verified"
                shutil.copytree(bundle, candidate)
                require(contents(candidate) == tree, "Staging mismatch")
                run("sync", "-f", candidate)
                fault("staging")
                os.rename(candidate, dest)
                sync(dest.parent)
        journal["phase"] = "quiesce"
        save(self.journal, journal)
        try:
            if states["active"]:
                self.system.stop()
            if stage:
                shutil.rmtree(stage)
                stage = render(root, bundle, work, device, desktop)
            files = {}
            for item in (*FILES, STATE / "receipt.json"):
                p = plain(rooted(root, item))
                s = p.stat() if p.exists() else None
                files[str(item)] = dict(hex=p.read_bytes().hex(), mode=stat.S_IMODE(s.st_mode),
                                        uid=s.st_uid, gid=s.st_gid) if s else None
            directories = {}
            for directory in managed_directories():
                p = plain(rooted(root, directory))
                st = p.stat() if p.exists() else None
                directories[str(directory)] = [stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid] if st else None
            journal.update(phase="activation", files=files, directories=directories)
            if root == Path("/") and device:
                journal["wake"] = self.system.wake_state(device)
                try:
                    pwd.getpwnam(APP)
                except KeyError:
                    journal["create_account"] = True
            save(self.journal, journal)
            integration = {}
            account = previous.get("account")
            owner = None
            if device and root == Path("/"):
                try:
                    user = pwd.getpwnam(APP)
                except KeyError:
                    require(not migration, "Historical service account missing")
                    run("useradd", "--system", "--home-dir", DATA, "--no-create-home", "--shell",
                        "/usr/bin/nologin", "--user-group", APP)
                    user = pwd.getpwnam(APP)
                    account = "created"
                require(user.pw_dir == str(DATA) and user.pw_shell.endswith("/nologin")
                        and grp.getgrgid(user.pw_gid).gr_name == APP, "Unexpected service account")
                account = account or "preexisting"
                owner = (user.pw_uid, user.pw_gid)
            if device:
                for item in FILES:
                    src = rooted(stage, item)
                    p = plain(rooted(root, item))
                    write(p, src.read_bytes(), stat.S_IMODE(src.stat().st_mode), owner if item in (LIVE, BACKUP) else None)
                    integration[str(item)] = digest(p)
                if owner:
                    os.chmod(IDENT_COPY.parent, 0o700)
                    for path in (DATA, LIVE.parent):
                        os.chmod(path, 0o700)
                        os.chown(path, *owner)
            pointer(root, "releases/" + rec["source_sha"])
            fault("pointer")
            if device:
                self.system.reload(device)
                self.system.enable([True, True])
                if root == Path("/"):
                    run(bundle / "installation/linux/steamos-preservation.sh", "verify")
                    report = run("/usr/lib/holo/holo-sync-var", "--dry-run", "all", capture_output=True, text=True)
                    require(not any(line.strip() in {str(p) for p in FILES} for line in report.stdout.splitlines()),
                            "SteamOS preservation dry-run would discard integration")
                    if online:
                        require(self.system.wake_state(device) == "enabled", "USB wake rule was not applied")
                if online:
                    require(device in [identity(d) for d in discover(root)], "Injector disconnected before activation")
                    self.system.start()
                    self.system.health()
            receipt = dict(schema=1, version=rec["version"], source_sha=rec["source_sha"],
                           runtime_sha256=rec["sha256"], release_files=tree, integration=integration,
                           current=str(CURRENT), target="releases/" + rec["source_sha"], device=device,
                           desktop_user=desktop, account=account, services=self.system.state(),
                           historical_desktop_files=gui, account_uid_gid=owner,
                           enablement_links=enable_links, receipt_path=str(STATE / "receipt.json"),
                           preservation_registration=str(REG) if device else None,
                           release_directory=str(BASE / "releases" / rec["source_sha"]),
                           units=list(UNITS) if device else [], configuration="reconciled" if device else "deferred",
                           retained_releases=previous_inventory, previous_release=prev, historical=migration or previous.get("historical",False),
                           transaction="committed", components={"runtime":rec["source_sha"]})
            save(self.receipt, receipt)
            journal["phase"] = "committed"
            save(self.journal, journal)
            self.restore()
            return receipt
        except Exception:
            self.restore()
            raise


def choose(devices, args):
    if args.serial:
        matches = [identity(d) for d in devices if d["serial"] == args.serial]
        require(len(matches) == 1, "Selected serial is not present")
        return matches[0]
    if args.unpaired:
        return None
    require(not args.yes, "Noninteractive installation requires --serial or --unpaired")
    while True:
        for i, d in enumerate(devices, 1):
            print(f"{i}. {d['description']}    USB {d['port']}    {d['tty']}    …{d['serial'][-8:]}")
        if len(devices) == 1:
            return identity(devices[0])
        if not devices:
            if input("No Injector connected. [r]etry or [d]efer pairing? ").lower() == "d":
                return None
            devices = discover(Path("/"))
            continue
        answer = input("Select the USB port number: ")
        require(answer.isdecimal() and 1 <= int(answer) <= len(devices), "Invalid selection")
        return identity(devices[int(answer)-1])


# The desktop user authenticates the original kit before launching it. Recheck
# the exact entry-point bytes in a private directory across sudo's boundary.
PRIVILEGED_BOOTSTRAP = """
import os, pathlib, subprocess, sys, tempfile
key = sys.argv.pop(1)
with tempfile.TemporaryDirectory(dir="/run") as tmp:
    code = pathlib.Path(tmp) / "entry.py"
    signature = pathlib.Path(tmp) / "signature"
    signature.write_bytes(bytes.fromhex(sys.argv.pop(1)))
    code.write_bytes(sys.stdin.buffer.read(1024 * 1024))
    subprocess.run(["/usr/bin/openssl","pkeyutl","-verify","-pubin","-inkey",key,
                    "-rawin","-in",code,"-sigfile",signature], check=True)
    exec(compile(code.read_bytes(),str(code),"exec"))
"""


def elevate(args, kit, selection=None):
    key = DEV_TRUST if args.development else TRUST
    code = Path(__file__).read_bytes()
    sig = (kit / "mate-install.py.sig").read_bytes()
    require(len(sig) == 64, "Expected Ed25519 installer signature")
    argv = ["sudo","--","/usr/bin/python3","-I","-c",PRIVILEGED_BOOTSTRAP,str(key),sig.hex(),
            args.action,"--kit",str(kit),"--yes"]
    if args.development:
        argv.append("--development")
    argv.extend(["--serial", selection["serial"]] if selection else ["--unpaired"])
    subprocess.run(argv, check=True, input=code, env=ENV)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install","finish-pairing","inspect","status","recover"), default="install", nargs="?")
    parser.add_argument("--kit", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--serial")
    group.add_argument("--unpaired", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--development", action="store_true")
    args = parser.parse_args()
    kit = args.kit.resolve()
    root = Path("/")
    tx = Transaction(root, Services())
    if args.action in ("status", "recover") and tx.state.exists() and os.geteuid() != 0:
        elevate(args, kit)
        return
    if args.action == "recover":
        if tx.journal.exists():
            with tx.lock():
                tx.restore()
        print("No incomplete transaction remains.")
        return
    if args.action == "status":
        for p in (tx.journal, tx.receipt):
            print(p, json.loads(p.read_bytes()).get("phase", "installed") if p.exists() else "absent")
        return
    problems = preflight(root, platform.machine())
    devices = discover(root)
    print("SteamOS x86-64 candidate. Hardware and SteamOS version qualification pending.")
    print("Current release:", current(root), "Eligible ports:", [d["port"] for d in devices])
    print("Plan: verify runtime, stage /opt release, record ownership under", STATE)
    print("Paired installs also reconcile policy, exact USB rules, D-Bus, polkit and system services.")
    if problems:
        raise ValueError("\n".join(problems))
    key = DEV_TRUST if args.development else TRUST
    plain(key)
    for path in (key, *key.parents):
        s = path.stat()
        require(s.st_uid == 0 and not s.st_mode & 0o022, "Trust anchor must be administrator-controlled")
    print("Configuration:", LIVE, "Protected copy:", BACKUP)
    print("Persistent receipt:", tx.receipt, "Active release pointer:", CURRENT)
    if not devices:
        print("Warning: hardware health checks are deferred until the paired Injector is connected.")
    if args.action == "inspect" or os.geteuid() != 0:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            rec, archive = authenticate(kit, work, key, args.development)
            bundle = extract(archive, work, rec["source_sha"])
            run("/lib64/ld-linux-x86-64.so.2", "--list", bundle / "bin" / APP)
            print("Verified candidate", rec["version"], "release directory", BASE / "releases" / rec["source_sha"])
            print("Paired integration paths:", *(str(p) for p in FILES), sep="\n  ")
        if args.action == "inspect":
            return
    if not args.yes and not args.serial and not args.unpaired and IDENT.is_file():
        # This is a read-only hint for the wizard. Activation validates both copies.
        fields = dict(line.split("=", 1) for line in IDENT.read_text().splitlines())
        serial = fields.get("CEC_MATE_SERIAL", "")
        require(re.fullmatch(r"[A-Za-z0-9._:-]{1,126}", serial), "Invalid historical pairing")
        print("Retaining existing pairing ending", serial[-8:])
        devices = [d for d in devices if d["serial"] == serial]
        if not devices and args.action == "install":
            args.unpaired = True
    selection = choose(devices, args)
    if selection:
        print("Selected adapter:", selection["vid"] + ":" + selection["pid"], "serial ending", selection["serial"][-8:])
    else:
        print("Existing pairing will be retained. A new installation will be unpaired.")
    if args.action == "finish-pairing":
        require(selection, "Finish pairing requires a connected Injector")
    if not args.yes:
        require(input("Install this runtime and apply the described integration? [y/N] ").lower() == "y",
                "Installation cancelled")
    if os.geteuid() != 0:
        elevate(args, kit, selection)
        return
    with tx.lock():
        tx.restore()
        with tx.workspace() as work:
            rec, archive = authenticate(kit, work, key, args.development)
            bundle = extract(archive, work, rec["source_sha"])
            run("/lib64/ld-linux-x86-64.so.2", "--list", bundle / "bin" / APP, stdout=subprocess.DEVNULL)
            if args.action == "finish-pairing":
                require(tx.receipt.is_file() and json.loads(tx.receipt.read_bytes())["runtime_sha256"] == rec["sha256"],
                        "Finish pairing requires the installed runtime kit")
            result = tx.install(bundle, rec, selection, os.environ.get("SUDO_USER",""), work)
            print("Installed", result["version"], "paired" if result["device"] else "unpaired; rerun finish-pairing with this kit")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, EOFError, OSError, KeyError, subprocess.SubprocessError, tarfile.TarError) as exc:
        sys.exit(f"Mate installation: {exc}")
