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
import secrets
import shlex
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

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


def discover(root, selected=None):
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
        if selected and (vid,pid,serial) != (selected["vid"],selected["pid"],selected["serial"]):
            continue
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
                 "systemd-inhibit getent getfacl setfacl groupdel sha256sum tar awk od sed install sync diff find tr cmp mktemp grep cut head "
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


COMPAT = {"device_protocol": 1, "wake_extension": 1, "dbus_interface": "org.cecinjector.Mate1",
          "api_major": 1, "minimum_api_minor": 1, "configuration_schema": 1}


def plugin_members():
    members = set("""LICENSE dist/index.js licenses/dbus-next.txt licenses/decky-api.txt
        licenses/template.txt licenses/tslib.txt main.py package.json plugin.json product.json""".split())
    for module in ("client","contract","diagnostics"):
        members.add("py_modules/mate_decky/" + module + ".py")
    for module in """__init__ __version__ _private/__init__ _private/address _private/constants
            _private/lazy_etree _private/marshaller _private/unmarshaller _private/util
            aio/__init__ aio/message_bus aio/proxy_object auth constants errors glib/__init__
            glib/message_bus glib/proxy_object introspection message message_bus proxy_object
            service signature validators""".split():
        members.add("py_modules/dbus_next/" + module + ".py")
    return {APP + "/" + name for name in members}


def validate_plugin_layout(entries):
    require(sorted(e.filename for e in entries) == sorted(plugin_members()),
            "Unexpected Decky package layout")


def bounded_copy(source, dest, limit):
    # The extracted download directory remains writable by the desktop user.
    fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as stream:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= limit, "Invalid kit input: " + source.name)
        data = stream.read(st.st_size + 1)
        require(len(data) == st.st_size, "Kit file changed while staging: " + source.name)
        with dest.open("xb") as output:
            output.write(data)


def integrated_payload(kit, work, key, development):
    """Copy verified inputs into private staging before parsing component archives."""
    manifest = work / "kit.json"
    signature = work / "kit.sig"
    for src, dest, limit in ((kit/"kit.json", manifest, 65536), (kit/"kit.json.sig", signature, 64)):
        bounded_copy(src, dest, limit)
    run("openssl", "pkeyutl", "-verify", "-pubin", "-inkey", key, "-rawin",
        "-in", manifest, "-sigfile", signature, stdout=subprocess.DEVNULL)
    obj = json.loads(manifest.read_bytes())
    canonical = (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
    require(canonical == manifest.read_bytes() and obj["schema"] == 1 and obj["product"] == APP
            and obj["distribution"] == "steamos-x86_64-decky" and obj["compatibility"] == COMPAT,
            "Unsupported signed installer inventory")
    sha = obj["source_sha"]
    version = obj["version"]
    require(re.fullmatch("[a-f0-9]{40}", sha) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[1-9][0-9]*|-dev\+g[a-f0-9]{40})?", version),
            "Invalid kit build identity")
    require((development and obj["channel"] == "development" and version.endswith("-dev+g" + sha) and obj["tag"] is None)
            or (not development and obj["channel"] == ("candidate" if "-rc." in version else "stable")
                and "-dev" not in version and obj["tag"] == "v" + version), "Unexpected kit channel")
    names = {"runtime": f"{APP}-{version}-steamos-x86_64.tar.zst", "source": f"{APP}-{version}-source.tar.zst",
             "decky": f"{APP}-decky-{version}.zip"}
    required = set(names.values()) | {"Install Mate.desktop", "mate-install.py", "LICENSE", "THIRD_PARTY.md",
                                       f"{APP}-{version}-steamos-guide.md"}
    require(set(obj["files"]) == required and set(obj["components"]) == set(names), "Incomplete kit")
    for name in sorted(required):
        src = kit / name
        dest = work / name
        bounded_copy(src, dest, 32*1024**2)
        require(digest(dest) == obj["files"][name], "Kit checksum mismatch: " + name)
    for role, name in names.items():
        r = obj["components"][role]
        require(all(r[k] == obj[k] for k in ("product","version","source_sha","tag","channel","distribution"))
                and r["component"] == role and r["filename"] == name and r["sha256"] == obj["files"][name]
                and r["size"] == (work/name).stat().st_size, "Component mismatch: " + role)
    frontend = work / "frontend"
    frontend.mkdir()
    with zipfile.ZipFile(work/names["decky"]) as archive:
        entries = archive.infolist()
        validate_plugin_layout(entries)
        require(0 < len(entries) <= 128 and sum(e.file_size for e in entries) <= 4*1024**2, "Oversized Decky ZIP")
        for e in entries:
            parts = e.filename.split("/")
            require(len(parts) >= 2 and parts[0] == APP and all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", p)
                    for p in parts) and e.external_attr >> 16 == 0o100644, "Unsafe Decky ZIP entry")
            path = frontend.joinpath(*parts[1:])
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(archive.read(e))
            path.chmod(0o644)
    for directory in (frontend, *(p for p in frontend.rglob("*") if p.is_dir())):
        directory.chmod(0o755)
    product = json.loads((frontend/"product.json").read_bytes())
    package = json.loads((frontend/"package.json").read_bytes())
    require(product == {k:obj[k] for k in ("product","version","source_sha","tag","channel")}
            and package["source_sha"] == sha and package["version"] == version
            and json.loads((frontend/"plugin.json").read_bytes())["flags"] == [], "Decky identity mismatch")
    for name in ("dist/index.js","main.py","LICENSE","licenses/dbus-next.txt"):
        require((frontend/name).stat().st_size, "Missing plugin file: " + name)
    return obj, work/names["runtime"]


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
        for d in discover(Path("/"), device):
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
            found = selected_device(device)
            if found:
                for path in (Path("/sys/class/tty") / found["tty"], Path("/sys/bus/usb/devices") / found["port"]):
                    run("udevadm","trigger","--action=change",path.resolve())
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
    retained = rooted(root, RETAINED)
    if retained.exists() and not any(rooted(root,p).exists() for p in (LIVE,BACKUP)):
        record = read_record(retained)
        for item, key in ((LIVE,"policy"), (BACKUP,"backup")):
            write(rooted(stage,item), bytes.fromhex(record[key]))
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


def desktop_home(root, desktop):
    require(isinstance(desktop, str) and re.fullmatch(r"[A-Za-z0-9_-]+", desktop) and desktop != "root",
            "Select a non-root desktop session")
    return Path(pwd.getpwnam(desktop).pw_dir) if root == Path("/") else root/"home"/desktop


def loader_location(unit, home, desktop):
    if unit["LoadState"] == "not-found":
        return None
    require(unit["LoadState"] == "loaded" and not unit.get("EnvironmentFiles"),
            "Unsupported Loader service configuration")
    env = dict(v.split("=", 1) for v in shlex.split(unit["Environment"]) if "=" in v)
    working = Path(unit["WorkingDirectory"])
    require(working.is_absolute() and working.name == "services", "Unrecognized Loader service layout")
    default = Path(env["PLUGIN_PATH"]).parent if "PLUGIN_PATH" in env else working.parent
    user_base = Path(env.get("UNPRIVILEGED_PATH", str(default)))
    require(env.get("UNPRIVILEGED_USER",desktop) == desktop and
            ("UNPRIVILEGED_USER" in env or home in user_base.parents), "Loader belongs to another desktop user")
    base = Path(env.get("PRIVILEGED_PATH", str(user_base)))
    require(base.is_absolute() and ".." not in base.parts, "Invalid configured Loader location")
    if home in base.parents:
        return str(base.relative_to(home)/"plugins")
    require(Path("/opt") in base.parents or Path("/var/lib") in base.parents,
            "External Loader location requires a supported persistent installation root")
    return str(base/"plugins")


def plugin_parent(root, desktop, location):
    path = Path(location)
    if path.is_absolute():
        require(".." not in path.parts and path.name=="plugins" and
                (Path("/opt") in path.parents or Path("/var/lib") in path.parents),
                "Invalid external Loader location")
        return rooted(root,path)
    rel = relative_name(location)
    require(rel.name=="plugins" and len(rel.parts)>=2, "Invalid recorded Loader directory")
    return desktop_home(root,desktop)/rel


def loader_root(root, desktop):
    home = desktop_home(root, desktop)
    if root == Path("/"):
        values = run("systemctl","show","plugin_loader.service","-p","LoadState","-p","Environment",
                     "-p","WorkingDirectory","-p","EnvironmentFiles",capture_output=True,text=True).stdout
        unit = dict(line.split("=",1) for line in values.splitlines())
    else:
        marker = rooted(root, Path("/etc/systemd/system/plugin_loader.service"))
        if not marker.exists():
            return None
        unit = json.loads(marker.read_bytes())
        home = Path("/home")/desktop
    location = loader_location(unit,home,desktop)
    if location:
        require(plain(plugin_parent(root,desktop,location)).is_dir(), "Decky plugins directory is unavailable")
    return location


@contextlib.contextmanager
def plugin_directory(root, desktop, location):
    parent = plugin_parent(root,desktop,location)
    with pinned_parent(parent/APP) as fd:
        st = os.fstat(fd)
        require(st.st_uid == os.geteuid() and not st.st_mode & 0o022, "Loader plugin root must be administrator-controlled")
        yield Path("/proc/self/fd")/str(fd), [st.st_dev, st.st_ino]


def check_plugin(path, inventory, partial=False):
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o022,
            "Unexpected plugin directory owner or mode")
    actual = contents(path)
    require(all(inventory.get(n) == value for n,value in actual.items()) and (partial or actual == inventory),
            "Foreign or modified content inside Mate plugin directory")


def live_runtime(receipt):
    def call(destination, path, interface, method, *args):
        data = run("busctl","--system","--timeout=5s","--json=short","call",destination,path,
                   interface,method,*args,capture_output=True,text=True)
        return json.loads(data.stdout)["data"][0]
    def owner():
        return call("org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus",
                    "GetNameOwner","s","org.cecinjector.Mate")
    sender = owner()
    require(re.fullmatch(r":[0-9]+\.[0-9]+", sender), "Invalid service owner")
    def snapshot(method):
        return call(sender,"/org/cecinjector/Mate","org.cecinjector.Mate1",method)
    def field(data,key,signature):
        v = data[key]
        require(v["type"] == signature, "Invalid Mate reply: " + key)
        return v["data"]
    version = snapshot("GetVersionInfo")
    require(field(version,"source_sha","s") == receipt["source_sha"] and
            field(version,"product_version","s") == receipt["version"] and
            field(version,"api_major","u") == 1 and field(version,"api_minor","u") >= 1 and
            field(version,"configuration_schema","u") == 1 and
            {"configuration.cas","actions.async","status.discovery","events.cec"} <= set(field(version,"features","as")),
            "Installed Mate is incompatible with this frontend")
    revision = field(snapshot("GetConfiguration"),"revision","t")
    state = snapshot("GetStatus")
    unit = run("systemctl","show",UNITS[0],"-p","InvocationID","-p","MainPID",capture_output=True,text=True).stdout
    properties = dict(line.split("=",1) for line in unit.splitlines())
    require(re.fullmatch("[1-9][0-9]*",properties["MainPID"]) and re.fullmatch("[0-9a-f]{32}",properties["InvocationID"]),
            "Main service has no active invocation")
    require(owner() == sender, "Mate service owner changed")
    return sender, revision, properties, field(state,"session_state","s"), state.get("device_id")


def activate_plugin(tx, journal, receipt, previous, kit, work, location):
    runtime = kit["components"]["runtime"]
    frontend = kit["components"]["decky"]
    def component(rec, location):
        return {**{k:rec[k] for k in ("version","source_sha","sha256")}, "location":location,
                "build_identity": f"{rec['channel']}:{rec['version']}:{rec['source_sha']}",
                "compatibility":kit["compatibility"]}
    components = dict(previous.get("components", {}))
    if receipt["runtime_sha256"] == runtime["sha256"]:
        components["runtime"] = component(runtime, receipt["release_directory"])
    elif not isinstance(components.get("runtime"), dict):
        require(previous["runtime_sha256"] and previous["source_sha"], "Missing previous runtime provenance")
        channel = "development" if "-dev+" in previous["version"] else ("candidate" if "-rc." in previous["version"] else "stable")
        installed = dict(version=previous["version"], source_sha=previous["source_sha"],
                         sha256=previous["runtime_sha256"], channel=channel)
        components["runtime"] = component(installed, receipt["release_directory"])
    old_frontend = components.get("decky", {})
    if old_frontend.get("source_sha") == frontend["source_sha"]:
        require(old_frontend["sha256"] == frontend["sha256"], "Conflicting frontend under the same source identity")
    components["installer"] = component(dict(runtime, sha256=digest(work/"kit.json")), str(STATE/"receipt.json"))
    components["installer"]["digest_subject"] = "signed kit inventory"
    receipt["components"] = components
    old = previous.get("decky")
    components["installer"]["entry_sha256"] = kit["files"]["mate-install.py"]
    if location is None:
        require(not old, "Previously installed frontend requires its recorded Loader directory")
        components["decky"] = dict(component(frontend,None), state="deferred")
        return
    desktop = receipt["desktop_user"]
    if old:
        require(old.get("location") == location, "Recorded Decky installation location has changed")
    source = work/"frontend"
    files = contents(source)
    with plugin_directory(tx.root, desktop, location) as (base, identity):
        dest = base/APP
        exists = os.path.lexists(dest)
        if exists:
            require(old and old.get("directory_identity") == identity, "Plugin name belongs to another installation")
            check_plugin(dest, old["files"])
        plugin = dict(id=APP, created=True, location=location, files=files, directory_identity=identity)
        receipt["decky"] = plugin
        components["decky"] = dict(component(frontend, str(plugin_parent(tx.root,desktop,location)/APP)), state="installed")
        if exists and files == old["files"]:
            return
        token = secrets.token_hex(12)
        journal["plugin"] = dict(desktop=desktop, location=location, identity=identity, token=token,
                                 old=old["files"] if exists else None, new=files)
        save(tx.journal, journal)
        # Loader enumerates every direct child containing plugin.json, even
        # dot-prefixed directories. Keep both inactive copies one level deeper.
        scratch = base/(".mate-transaction-" + token)
        scratch.mkdir(mode=0o700)
        sync(base)
        pending, backup = scratch/"new", scratch/"previous"
        shutil.copytree(source, pending)
        check_plugin(pending, files)
        for path in pending.rglob("*"):
            if path.is_file():
                with path.open("rb") as f:
                    os.fsync(f.fileno())
            else:
                sync(path)
        sync(pending)
        sync(scratch)
        if exists:
            dest.rename(backup)
            sync(scratch)
            sync(base)
        pending.rename(dest)
        sync(base)
        sync(scratch)
        check_plugin(dest, files)


def reconcile_plugin(tx, j):
    plan = j["plugin"]
    token = plan["token"]
    require(re.fullmatch("[a-f0-9]{24}", token), "Invalid frontend transaction")
    with plugin_directory(tx.root, plan["desktop"], plan["location"]) as (base, identity):
        require(plan["identity"] == identity, "Decky plugin root replaced during transaction")
        scratch = base/(".mate-transaction-" + token)
        if os.path.lexists(scratch):
            st = scratch.lstat()
            require(stat.S_ISDIR(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode & 0o077
                    and {p.name for p in scratch.iterdir()} <= {"new","previous"}, "Unowned frontend scratch directory")
        pending, backup, active = scratch/"new", scratch/"previous", base/APP
        if j["phase"] == "committed":
            check_plugin(active, plan["new"])
            if os.path.lexists(backup):
                check_plugin(backup, plan["old"], partial=True)
                shutil.rmtree(backup)
        else:
            if os.path.lexists(backup) or plan["old"] is None:
                if os.path.lexists(active):
                    check_plugin(active, plan["new"], partial=True)
                    shutil.rmtree(active)
                if os.path.lexists(backup):
                    check_plugin(backup, plan["old"])
                    backup.rename(active)
                    sync(base)
                    sync(scratch)
            elif plan["old"] is not None:
                check_plugin(active, plan["old"])
            if os.path.lexists(pending):
                # A power loss can leave a short file inside our random staging
                # directory. Only remove listed regular files/dirs owned by the
                # installer inside the pinned administrator-controlled root.
                st = pending.lstat()
                require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o022,
                        "Unowned frontend staging directory")
                for child in pending.rglob("*"):
                    name = child.relative_to(pending).as_posix()
                    st = child.lstat()
                    require(name in plan["new"] and st.st_uid == os.geteuid() and not st.st_mode & 0o022 and
                            (stat.S_ISDIR(st.st_mode) if plan["new"][name][1] is None else
                             stat.S_ISREG(st.st_mode) and st.st_nlink == 1), "Unexpected staging residual")
                shutil.rmtree(pending)
        if scratch.exists():
            scratch.rmdir()
        sync(base)


class Transaction:
    def __init__(self, root, services):
        self.root = root
        self.system = services
        self.state = plain(rooted(root, STATE))
        self.receipt = self.state / "receipt.json"
        self.journal = self.state / "transaction.json"

    @contextlib.contextmanager
    def lock(self):
        # A stable inode serializes creation and final removal of installer state.
        self.state.parent.mkdir(parents=True,exist_ok=True)
        parent = os.open(self.state.parent,os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(parent,fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.state.mkdir(mode=0o700, exist_ok=True)
            st = self.state.stat()
            require(st.st_uid == os.geteuid() and st.st_mode & 0o077 == 0, "Unsafe installer state directory")
            lock = plain(self.state / "lock")
            with lock.open("a") as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield
            if set(self.state.iterdir()) == {lock}:
                lock.unlink()
                self.state.rmdir()
                os.fsync(parent)
        finally:
            os.close(parent)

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
        if "plugin" in j:
            reconcile_plugin(self, j)
        if j["phase"] == "frontend":
            save(self.receipt, j["previous_receipt"])
            self.journal.unlink()
            sync(self.state)
            return
        if j["phase"] == "remove":
            remove_installation(self,j["action"],replay=True)
            return
        if j["phase"] == "repair":
            repair(self)
            return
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

    def frontend(self, previous, kit, work, location, fault=lambda phase: None, live=True):
        receipt = dict(previous)
        before = live_runtime(previous) if live else None
        journal = dict(phase="frontend", previous_receipt=previous)
        save(self.journal, journal)
        try:
            activate_plugin(self, journal, receipt, previous, kit, work, location)
            fault("frontend")
            if live:
                require(before == live_runtime(previous), "Live service or configuration changed during frontend update")
            save(self.receipt, receipt)
            journal["phase"] = "committed"
            save(self.journal, journal)
        finally:
            self.restore()
        return receipt

    def install(self, bundle, rec, selection, desktop, work, fault=lambda phase: None, kit=None, location=None):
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
            if kit:
                require(not previous.get("desktop_user") or desktop == previous["desktop_user"], "Different installed desktop identity")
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
                # The pre-handshake Mate1 policy is a known historical installation asset.
                if (str(item) == "/etc/dbus-1/system.d/org.cecinjector.Mate.conf"
                        and digest(p) == "ce06ffe637ed57c604dab3bf8dc0c88fe599be3597d3be1746568ca0cba208ba"):
                    continue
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
                require(existing.pw_uid > 0 and existing.pw_gid > 0 and existing.pw_dir == str(DATA)
                        and existing.pw_shell.endswith("/nologin") and grp.getgrgid(existing.pw_gid).gr_name == APP,
                        "Unrecognized existing service account")
                if not prior:
                    require(not DATA.exists(), "Existing service home requires ownership review")
                    # A retained historical identity can be reused only after checking exclusivity.
                    check_exclusive_account(existing.pw_uid, existing.pw_gid)
        if previous and previous["source_sha"] == rec["source_sha"]:
            require(previous["runtime_sha256"] == rec["sha256"], "Conflicting archive for installed release identity")
        if previous and previous["runtime_sha256"] == rec["sha256"] and prior == device and all(
                rooted(root, Path(p)).is_file() for p in previous["integration"]) and (
                not device or (all(rooted(root,p).is_file() for p in (LIVE,BACKUP)) and rooted(root, LIVE).read_bytes() == rooted(root, BACKUP).read_bytes()
                               and (not online or states["active"] and all(states["enabled"])))):
            if online:
                self.system.health()
            if kit:
                # The normal Install menu can also resolve to a frontend-only
                # activation. It must use the same live handshake as the
                # dedicated command when adding or replacing plugin bytes.
                recorded = previous.get("components", {}).get("decky", {})
                change = location and (recorded.get("state") != "installed"
                                       or recorded.get("sha256") != kit["components"]["decky"]["sha256"]
                                       or not os.path.lexists(plugin_parent(root,desktop,location)/APP))
                return self.frontend(previous, kit, work, location, fault, live=bool(change))
            return previous
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not device:
            require(not any(os.path.lexists(rooted(root,p)) for p in managed_directories()),
                    "Unexpected pre-existing service directories for unpaired setup")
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
            original_usb = previous.get("original_usb") if prior else usb_policy(root,device)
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
                           original_usb=original_usb, applied_usb=usb_policy(root,device), owned_cache=previous.get("owned_cache", migration or not rooted(root,CACHE).exists()),
                           current=str(CURRENT), target="releases/" + rec["source_sha"], device=device,
                           desktop_user=desktop, account=account, services=self.system.state(),
                           historical_desktop_files=gui, account_uid_gid=owner,
                           enablement_links=enable_links, receipt_path=str(STATE / "receipt.json"),
                           preservation_registration=str(REG) if device else None,
                           release_directory=str(BASE / "releases" / rec["source_sha"]),
                           units=list(UNITS) if device else [], configuration="reconciled" if device else "deferred",
                           retained_releases=previous_inventory, previous_release=prev, historical=migration or previous.get("historical",False),
                           transaction="committed", components={"runtime":rec["source_sha"]})
            if kit:
                activate_plugin(self, journal, receipt, previous, kit, work, location)
                fault("frontend")
                if online and root == Path("/"):
                    live_runtime(receipt)
            else:
                require(not previous.get("decky"), "Integrated installation requires the matching kit")
            save(self.receipt, receipt)
            journal["phase"] = "committed"
            save(self.journal, journal)
            self.restore()
            if device:
                rooted(root,RETAINED).unlink(missing_ok=True)
            return receipt
        except Exception:
            self.restore()
            raise


RETAINED = STATE / "retained-settings.json"
CACHE = DATA / "physical-address"


def read_record(path):
    st = plain(path).stat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid() and
            stat.S_IMODE(st.st_mode) == 0o600 and st.st_nlink == 1,
            f"Unsafe maintenance record: {path}")
    return json.loads(path.read_bytes())


def verified_release(root, receipt):
    sha = receipt["source_sha"]
    require(receipt["schema"] == 1 and re.fullmatch("[a-f0-9]{40}", sha)
            and receipt["target"] == "releases/" + sha and receipt["current"] == str(CURRENT),
            "Invalid runtime receipt")
    return plain(rooted(root, BASE / "releases" / sha))


def relative_name(name):
    require(isinstance(name, str) and name and all(x not in ("", ".", "..") for x in name.split("/")),
            "Unsafe inventory path")
    return Path(name)


def regular_hash(path, uid):
    st = plain(path).lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_uid == uid and st.st_nlink == 1,
            f"Unexpected type or ownership: {path}")
    return digest(path)


def account_removal(receipt):
    if receipt.get("account") != "created":
        return
    uid, gid = receipt["account_uid_gid"]
    return check_exclusive_account(uid,gid)


def check_exclusive_account(uid,gid):
    require(uid > 0 and gid > 0, "Invalid service UID/GID")
    try:
        user = pwd.getpwnam(APP)
    except KeyError:
        user = None
    try:
        group = grp.getgrgid(gid)
    except KeyError:
        group = None
    if group:
        require(group.gr_name == APP and not (set(group.gr_mem) - {APP}) and
                not any(p.pw_gid == gid and p.pw_name != APP for p in pwd.getpwall()),
                "Shared or reassigned group; administrator review required")
    if user:
        require(group and (user.pw_uid, user.pw_gid) == (uid, gid) and user.pw_dir == str(DATA)
                and user.pw_shell.endswith("/nologin") and os.getgrouplist(APP, gid) == [gid],
                "Changed service account; administrator review required")
    return user, group


def node_policy(path):
    s = path.stat()
    acl = run("getfacl","-cpn",path,capture_output=True,text=True).stdout.strip()
    require(stat.S_ISCHR(s.st_mode), f"Unexpected device node: {path}")
    return dict(uid=s.st_uid,gid=s.st_gid,mode=stat.S_IMODE(s.st_mode),acl=acl,
                inode=s.st_ino,rdev=s.st_rdev)


def selected_device(device):
    # Udev can remove a device between enumeration and the targeted trigger.
    try:
        return next((d for d in discover(Path("/"), device) if identity(d) == device), None)
    except FileNotFoundError:
        return None


def usb_policy(root, device):
    if root != Path("/") or not device:
        return None
    found = selected_device(device)
    if not found:
        return None
    usb = Path("/sys/bus/usb/devices") / found["port"]
    return dict(wake=(usb / "power/wakeup").read_text().strip(), port=found["port"],
                enumeration=(usb / "devnum").read_text().strip(), boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                tty=node_policy(Path("/dev") / found["tty"]), uinput=node_policy(Path("/dev/uinput")))


def restore_node(path, before, applied):
    if not before or not applied or not path.exists():
        return
    actual = node_policy(path)
    if actual == before or actual != applied or any(before[k] != actual[k] for k in ("rdev","inode")):
        return
    # O_PATH pins the character device without opening its serial/input endpoint.
    fd = os.open(path,os.O_PATH | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        require(stat.S_ISCHR(st.st_mode) and st.st_rdev == actual["rdev"] and st.st_ino == actual["inode"],
                f"Device changed during permission recovery: {path}")
        pinned = Path("/proc/self/fd") / str(fd)
        os.chown(pinned,before["uid"],before["gid"])
        os.chmod(pinned,before["mode"])
        run("setfacl","--set-file=-",pinned,input=before["acl"]+"\n",text=True,pass_fds=(fd,))
    finally:
        os.close(fd)
    require(node_policy(path) == before,f"Stock ACL verification failed: {path}")


def restore_device_policy(tx, receipt):
    device = receipt.get("device")
    if not device:
        return
    tx.system.reload(device)
    if tx.root != Path("/"):
        return
    before = receipt.get("original_usb")
    now = usb_policy(tx.root, device)
    applied = receipt.get("applied_usb")
    if before and applied and before["boot"] == Path("/proc/sys/kernel/random/boot_id").read_text().strip():
        restore_node(Path("/dev/uinput"),before["uinput"],applied["uinput"])
    if now and before and all(now[k] == before[k] for k in ("port","enumeration","boot")):
        found = selected_device(device)
        if found and applied:
            restore_node(Path("/dev") / found["tty"], before["tty"], applied["tty"])
        if now["wake"] == "enabled" and before["wake"] in ("enabled","disabled"):
            tx.system.wake_state(device, before["wake"])
        if usb_policy(tx.root, device) == before:
            print("Selected tty, uinput ACL and wake state match the pre-install snapshot.")
            return
    print("Stock policy needs confirmation. Reconnect the selected Injector and inspect tty/uinput ACLs and wake.")
    if receipt.get("account") == "created":
        uid,gid = receipt["account_uid_gid"]
        for p in [Path("/dev/uinput"), *[Path("/dev")/d["tty"] for d in discover(tx.root,device) if identity(d)==device]]:
            if p.exists():
                effective = node_policy(p)
                require(effective["uid"] != uid and effective["gid"] != gid and
                        f"user:{uid}:" not in effective["acl"] and f"group:{gid}:" not in effective["acl"],
                        f"Device still references the service identity: {p}. Re-enumerate under stock rules, then recover.")


def removal_inventory(tx, r, replay=False):
    root = tx.root
    release = verified_release(root, r)
    pointer_value = current(root) if os.path.lexists(rooted(root, CURRENT)) else None
    require(pointer_value == r["target"] or replay and pointer_value is None, "Active release differs from receipt")
    uid = os.geteuid()
    files = {}
    dirs = set()
    def record(path, sha, owner=uid):
        if os.path.lexists(path):
            require(regular_hash(path, owner) == sha, f"Modified owned file: {path}")
            files[path] = (sha, owner)
    def tree(base, inventory, owner):
        plain(base)
        require(isinstance(inventory, dict) and inventory, "Missing component inventory")
        expected = {relative_name(name): spec for name, spec in inventory.items()}
        if base.exists():
            require(base.is_dir() and base.stat().st_uid == owner, f"Unexpected component root: {base}")
            for p in base.rglob("*"):
                rel = p.relative_to(base)
                require(rel in expected, f"Foreign entry requires review: {p}")
                mode, sha = expected[rel]
                require(stat.S_IMODE(p.lstat().st_mode) == mode, f"Mode changed: {p}")
                if sha is None:
                    require(plain(p).is_dir() and p.stat().st_uid == owner, f"Unexpected directory: {p}")
                    dirs.add(p)
                else:
                    record(p, sha, owner)
            dirs.add(base)
    releases = dict(r.get("retained_releases", {}))
    releases[r["target"]] = r["release_files"]
    for name, inventory in releases.items():
        require(re.fullmatch("releases/[0-9a-f]{40}", name), "Invalid retained release path")
        tree(release.parent.parent / name, inventory, uid)
    if release.parent.exists():
        for p in release.parent.iterdir():
            require("releases/" + p.name in releases, f"Unreceipted historical release: {p}")
    integration = r["integration"]
    require(set(integration) == ({str(p) for p in FILES} if r["device"] else set()),
            "Invalid integration inventory")
    require(r.get("account") in (None,"created","preexisting"), "Invalid account provenance")
    service_uid = (r.get("account_uid_gid") or [uid])[0]
    for name, sha in integration.items():
        item = Path(name)
        p = rooted(root, item)
        if item in (LIVE, BACKUP) and os.path.lexists(p):
            sha = regular_hash(p, service_uid)
        record(p, sha, service_uid if item in (LIVE, BACKUP) else uid)
    cache = rooted(root, CACHE)
    if os.path.lexists(cache):
        # C1 records the concrete cache argument in the attested service unit.
        cache_claim = r.get("owned_cache")
        if cache_claim is None and r["device"]:
            unit = plain(rooted(root,Path("/etc/systemd/system")/UNITS[0]))
            cache_claim = unit.exists() and digest(unit) == integration[str(Path("/etc/systemd/system")/UNITS[0])] and ("--pa-cache " + str(CACHE) + " ") in unit.read_text()
        require(r["device"] and cache_claim, f"Unverified cache: {cache}")
        sha = regular_hash(cache, service_uid)
        require(cache.stat().st_size < 4096 and re.fullmatch(
            rb"version=2\naddress=[0-9A-Fa-f]{4}\ntopology=topology-v1:[0-9a-f]{16}\n",cache.read_bytes()), "Unrecognized cache contents")
        record(cache, sha, service_uid)
    if r.get("historical"):
        for rel in (".bashrc",".bash_logout",".bash_profile","Desktop/Return.desktop"):
            p = rooted(root,DATA/rel)
            if os.path.lexists(p):
                template = plain(rooted(root,Path("/etc/skel")/rel))
                record(p, regular_hash(template,uid), service_uid)
                if rel.startswith("Desktop/"):
                    dirs.add(p.parent)
    links = {}
    for unit in UNITS:
        unit_path = Path("/etc/systemd/system") / unit
        p = rooted(root, unit_path.parent / "multi-user.target.wants" / unit)
        plain(p.parent)
        if os.path.lexists(p):
            require(r["device"] and p.is_symlink() and p.lstat().st_uid == uid and
                    os.readlink(p) in (str(unit_path), "../"+unit), f"Unowned enablement link: {p}")
            links[p] = os.readlink(p)
    desktop = r.get("desktop_user")
    if desktop and (r.get("historical_desktop_files") or r.get("decky")):
        require(re.fullmatch("[A-Za-z0-9_-]+",desktop) and desktop != "root", "Invalid desktop identity")
        home = Path(pwd.getpwnam(desktop).pw_dir) if root == Path("/") else root / "home" / desktop
        desktop_uid = pwd.getpwnam(desktop).pw_uid if root == Path("/") else uid
        for name, sha in r.get("historical_desktop_files", {}).items():
            p = Path(name)
            rel = p.relative_to(home / ".local/share").as_posix()
            require(rel == "applications/cec-injector-mate.desktop" or re.fullmatch(
                r"icons/hicolor/(16x16|32x32|48x48|64x64|128x128|256x256|512x512)/apps/cec-injector-mate\.png",rel),
                "Unexpected desktop integration path")
            record(p, sha, desktop_uid)
        plugin = r.get("decky")
        if plugin:
            require(plugin["id"] == APP and plugin["created"] is True, "Unrecognized Decky component")
            if "location" in plugin:
                with plugin_directory(root,desktop,plugin["location"]) as (_, identity):
                    require(identity == plugin["directory_identity"], "Replaced Decky root")
                tree(plugin_parent(root,desktop,plugin["location"]) / APP, plugin["files"], uid)
            else:
                tree(home / "homebrew/plugins" / APP, plugin["files"], desktop_uid)
    else:
        require(not r.get("historical_desktop_files") and not r.get("decky"), "Missing desktop owner")
    if not r["device"]:
        require(not any(os.path.lexists(rooted(root,p)) for p in (*managed_directories(),Path("/run")/APP)),
                "Unpaired receipt has unexpected service data")
    for directory in (*managed_directories(), BASE/"releases", BASE, Path("/run")/APP):
        dirs.add(plain(rooted(root,directory)))
    allowed = set(files) | dirs | set(links) | {rooted(root,CURRENT)}
    for p in dirs:
        if p.exists():
            require(p.is_dir(), f"Expected directory: {p}")
            for child in p.iterdir():
                require(child in allowed, f"Unidentified residual: {child}")
    if root == Path("/"):
        account_removal(r)
    return files, dirs, links


def legacy_receipt(tx, catalog, work):
    """Reconstruct ownership from an independently authenticated historical inventory."""
    root = tx.root
    require(not tx.receipt.exists() and not tx.journal.exists(), "Maintenance state already exists")
    old = current(root)
    require(old, "No active historical release")
    device, desktop = historical(root,old)
    releases = {}
    for line in catalog.splitlines():
        sha, name = line.split("  ",1)
        require(re.fullmatch(r"\./[0-9a-f]{40}/.+",name) and re.fullmatch("[0-9a-f]{64}",sha),
                "Malformed historical inventory")
        commit, rel = name[2:].split("/",1)
        relative_name(rel)
        files = releases.setdefault("releases/"+commit,{})
        require(rel not in files, "Duplicate historical inventory entry")
        files[rel] = sha
    trees = {}
    base = rooted(root,BASE)
    for p in plain(base / "releases").iterdir():
        name = "releases/" + p.name
        require(name in releases and plain(p).is_dir(), f"Unrecognized historical release: {p}")
        inventory = contents(p)
        actual = {k:v[1] for k,v in inventory.items() if v[1] is not None}
        require(actual == releases[name], f"Historical release differs from verified catalog: {p}")
        permitted = {str(d) for k in actual for d in Path(k).parents}
        require(all(v[1] is not None or k in permitted for k,v in inventory.items()), "Unexpected historical directory")
        trees[name] = inventory
    release = base / old
    stage = render(root,release,work,device,desktop)
    integration = {}
    for item in FILES:
        p = plain(rooted(root,item))
        if item not in (LIVE,BACKUP):
            require(p.read_bytes() == rooted(stage,item).read_bytes(), f"Historical integration mismatch: {p}")
        integration[str(item)] = digest(p)
    if root == Path("/"):
        user = pwd.getpwnam(APP)
        require(user.pw_dir == str(DATA) and user.pw_shell.endswith("/nologin")
                and grp.getgrgid(user.pw_gid).gr_name == APP, "Unexpected historical account")
        owner = [user.pw_uid,user.pw_gid]
        home = Path(pwd.getpwnam(desktop).pw_dir) if desktop else None
    else:
        owner = [os.geteuid(),os.getegid()]
        home = root/"home"/desktop
    return dict(schema=1,version="historical",source_sha=release.name,current=str(CURRENT),target=old,
                release_files=trees.pop(old),retained_releases=trees,device=device,desktop_user=desktop,
                historical_desktop_files=legacy_gui(release,desktop,home), integration=integration,
                historical=True,account="preexisting",account_uid_gid=owner,owned_cache=True,
                services=tx.system.state(),units=list(UNITS),components={"runtime":release.name})


def authenticated_catalog(kit,key,work):
    meta = work / "historical-inventory"
    sig = work / "historical-signature"
    shutil.copyfile(kit/"release-inventory.sha256",meta)
    shutil.copyfile(kit/"release-inventory.sha256.sig",sig)
    run("openssl","pkeyutl","-verify","-rawin","-pubin","-inkey",key,"-in",meta,"-sigfile",sig)
    return meta.read_text()


@contextlib.contextmanager
def pinned_parent(path):
    """Traverse directory descriptors without following aliases in a user home."""
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in path.parent.parts[1:]:
            nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        yield fd
    finally:
        os.close(fd)


def remove_verified(path, sha, owner):
    with pinned_parent(path) as fd:
        with os.fdopen(os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
            s = os.fstat(f.fileno())
            require(stat.S_ISREG(s.st_mode) and s.st_uid == owner and s.st_nlink == 1
                    and hashlib.sha256(f.read()).hexdigest() == sha, f"File changed during removal: {path}")
            require(os.path.samestat(s,os.stat(path.name,dir_fd=fd,follow_symlinks=False)), f"File replaced: {path}")
            os.unlink(path.name,dir_fd=fd)
            os.fsync(fd)


def retained_policy(tx, receipt):
    bundle = verified_release(tx.root,receipt)
    require(contents(bundle) == receipt["release_files"], "Cannot verify configuration validator")
    live, backup = (rooted(tx.root,p) for p in (LIVE,BACKUP))
    run(bundle / "installation/linux/runtime-config-file.sh","check",live,backup)
    authority = live if live.exists() else backup
    require(authority.exists(), "No valid configuration to retain")
    data = authority.read_bytes().hex()
    return dict(schema=1,policy=data,backup=data)


def remove_installation(tx, action, *, dry=False, replay=False, fault=lambda _: None):
    require(action in ("purge","uninstall"), "Invalid removal operation")
    retained = rooted(tx.root, RETAINED)
    if tx.state.exists():
        allowed = {"lock","receipt.json","transaction.json",RETAINED.name}
        extra = [p for p in tx.state.iterdir() if p.name not in allowed]
        require(not extra, f"Unrecognized installer-state residual: {extra}")
    if not tx.receipt.exists() and not replay:
        leftovers = [rooted(tx.root,p) for p in (BASE, CONF, DATA, Path("/run") / APP, *FILES) if os.path.lexists(rooted(tx.root,p))]
        require(not leftovers, f"No ownership receipt; review historical or residual paths: {leftovers}")
        if retained.exists() and action == "purge":
            read_record(retained)
            print("Remove retained policy:", retained)
            if not dry:
                retained.unlink()
                sync(tx.state)
        return
    r = read_record(tx.journal)["receipt"] if replay else read_record(tx.receipt)
    files, dirs, links = removal_inventory(tx, r, replay)
    for path in sorted(set(files) | dirs | set(links) | {rooted(tx.root,CURRENT)}):
        print("Remove if owned:",path)
    print("Service identity:",r.get("account") or "absent")
    print("Retained settings:", "remove" if action == "purge" else "preserve under " + str(RETAINED))
    if action == "uninstall" and r["device"] and not replay:
        retained_policy(tx,r)
    if dry:
        return
    if r.get("account") == "preexisting":
        print("Preserve historical or pre-existing account/group:", APP)
    if not replay:
        if rooted(tx.root,CACHE) in files:
            r["owned_cache"] = True
        save(tx.journal,dict(phase="remove", action=action, receipt=r))
    if r["device"]:
        if tx.root == Path("/"):
            if Path("/etc/systemd/system",UNITS[1]).exists():
                boot = run("systemctl","show","--property=ActiveState","--value",UNITS[1],
                           capture_output=True,text=True).stdout.strip()
                require(boot in ("inactive","failed"), "Wait for the Boot service to finish before removal")
            for unit in UNITS:
                fragment = run("systemctl","show","-p","FragmentPath","--value",unit,capture_output=True,text=True).stdout.strip() if rooted(tx.root,Path("/etc/systemd/system")/unit).exists() else ""
                require(fragment in ("","/etc/systemd/system/"+unit), f"Foreign effective unit: {unit}")
                if fragment:
                    overrides = run("systemctl","show","-p","DropInPaths","--value",unit,capture_output=True,text=True)
                    require(not overrides.stdout.strip(), f"Review service overrides before removal: {unit}")
        if tx.system.state()["active"]:
            require(tx.root != Path("/") or Path("/etc/systemd/system",UNITS[0]).is_file(),
                    "Active service has no owned definition")
            tx.system.stop()
        fault("stop")
        if tx.root != Path("/") and any(tx.system.state()["enabled"]):
            tx.system.enable([False,False])
    files, dirs, links = removal_inventory(tx,r,True)
    if action == "uninstall" and r["device"]:
        journal = read_record(tx.journal)
        if not journal.get("settings_saved"):
            save(retained,retained_policy(tx,r))
            journal["settings_saved"] = True
            save(tx.journal,journal)
        else:
            read_record(retained)
    for p,target in links.items():
        require(p.is_symlink() and os.readlink(p) == target, f"Changed enablement link: {p}")
        p.unlink()
        sync(p.parent)
    active = rooted(tx.root,CURRENT)
    if os.path.lexists(active):
        pointer(tx.root,None)
    for p,(sha,owner) in files.items():
        remove_verified(p,sha,owner)
        fault("file")
    for p in sorted(dirs,key=lambda p:-len(p.parts)):
        if p.is_dir():
            with pinned_parent(p) as fd:
                os.rmdir(p.name,dir_fd=fd)
                os.fsync(fd)
    restore_device_policy(tx,r)
    if tx.root == Path("/") and r.get("account") == "created":
        user, group = account_removal(r)
        if user:
            run("userdel",APP)
        _, group = account_removal(r)
        if group:
            run("groupdel",APP)
    if action == "purge":
        retained.unlink(missing_ok=True)
    tx.receipt.unlink(missing_ok=True)
    sync(tx.state)
    tx.journal.unlink()
    sync(tx.state)


def repair(tx):
    r = read_record(tx.receipt)
    release = verified_release(tx.root,r)
    active = current(tx.root)
    require(active in (None,r["target"]) and contents(release) == r["release_files"],
            "Repair requires an intact installed release and an unambiguous active pointer")
    plugin = r.get("decky")
    if plugin and "location" in plugin:
        with plugin_directory(tx.root,r["desktop_user"],plugin["location"]) as (base, identity):
            require(identity == plugin["directory_identity"], "Replaced Loader directory")
            if os.path.lexists(base/APP):
                check_plugin(base/APP,plugin["files"])
            else:
                r["components"]["decky"]["state"] = "absent"
                save(tx.receipt,r)
                print("Mate frontend is absent. Use install-frontend with the authenticated kit.")
    if not r["device"]:
        require(not r["integration"] and not any(os.path.lexists(rooted(tx.root,p)) for p in FILES),
                "Unexpected paired integration in an unpaired installation")
        if active is None:
            save(tx.journal,dict(phase="repair"))
            pointer(tx.root,r["target"])
            print("Restored active pointer:",r["target"])
        tx.journal.unlink(missing_ok=True)
        sync(tx.state)
        print("Verified unpaired runtime.")
        return
    require(set(r["integration"]) == {str(p) for p in FILES}, "Invalid repair inventory")
    if tx.root == Path("/"):
        user = pwd.getpwnam(APP)
        require(r["account_uid_gid"] == [user.pw_uid,user.pw_gid] and user.pw_dir == str(DATA),
                "Changed service account")
        visible = selected_device(r["device"])
        print("Paired Injector:", "present" if visible else "disconnected")
    require(any(rooted(tx.root,p).is_file() for p in (LIVE,BACKUP)), "Both configuration copies missing")
    with tx.workspace() as work:
        stage = render(tx.root,release,work,r["device"],r["desktop_user"])
        planned = []
        for item in FILES:
            p = plain(rooted(tx.root,item))
            desired = rooted(stage,item)
            if item not in (LIVE,BACKUP):
                require(digest(desired) == r["integration"][str(item)], f"Receipt mismatch: {item}")
            if p.exists():
                expected_owner = (r.get("account_uid_gid") or [os.geteuid()])[0] if item in (LIVE,BACKUP) else os.geteuid()
                regular_hash(p,expected_owner)
                require(stat.S_IMODE(p.stat().st_mode) == stat.S_IMODE(desired.stat().st_mode),
                        f"Unexpected mode: {p}")
                if p.read_bytes() == desired.read_bytes():
                    continue
            require(not p.exists() or item == BACKUP, f"Externally modified integration: {p}")
            planned.append(item)
        journal = read_record(tx.journal) if tx.journal.exists() else dict(
            phase="repair", resume=tx.system.state()["active"] and any(i in planned for i in (LIVE,BACKUP)))
        save(tx.journal,journal)
        if journal.get("resume") and tx.system.state()["active"]:
            tx.system.stop()
            shutil.rmtree(stage)
            stage = render(tx.root,release,work,r["device"],r["desktop_user"])
        if active is None:
            pointer(tx.root,r["target"])
            print("Restored active pointer:",r["target"])
        for item in planned:
            p = rooted(tx.root,item)
            src = rooted(stage,item)
            if item in (LIVE,BACKUP) and not p.parent.exists():
                plain(p.parent).mkdir(parents=True,mode=0o700)
                if r["account_uid_gid"]:
                    os.chown(p.parent,*r["account_uid_gid"])
            write(p,src.read_bytes(),stat.S_IMODE(src.stat().st_mode),r["account_uid_gid"] if item in (LIVE,BACKUP) else None)
            print("Repaired",p)
        if tx.root == Path("/"):
            tx.system.reload(r["device"])
            for unit, enabled in zip(UNITS,r["services"]["enabled"]):
                link = Path("/etc/systemd/system/multi-user.target.wants") / unit
                if os.path.lexists(link):
                    require(link.is_symlink() and os.readlink(link) in ("/etc/systemd/system/"+unit,"../"+unit),
                            f"Unowned enablement link: {link}")
                elif enabled:
                    run("systemctl","enable",unit)
                    print("Restored enablement:",unit)
        if journal.get("resume") and not tx.system.state()["active"]:
            tx.system.start()
        tx.journal.unlink()
        sync(tx.state)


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
    globals()["__file__"] = str(code)
    exec(compile(code.read_bytes(),str(code),"exec"))
"""


def elevate(args, kit, selection=None):
    key = DEV_TRUST if args.development else TRUST
    code = Path(__file__).read_bytes()
    sig = (kit / "mate-install.py.sig").read_bytes()
    require(len(sig) == 64, "Expected Ed25519 installer signature")
    argv = ["sudo","--","/usr/bin/python3","-I","-c",PRIVILEGED_BOOTSTRAP,str(key),sig.hex(),
            args.action,"--kit",str(kit)]
    if args.yes or args.action in ("install","finish-pairing"):
        argv.append("--yes")
    if args.confirm:
        argv.extend(["--confirm", args.confirm])
    if args.defer_frontend:
        argv.append("--defer-frontend")
    if args.development:
        argv.append("--development")
    argv.extend(["--serial", selection["serial"]] if selection else ["--unpaired"])
    subprocess.run(argv, check=True, input=code, env=ENV)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install","finish-pairing","install-frontend","inspect","status","recover","repair","uninstall","purge","dry-run-cleanup","adopt-historical","inspect-historical","menu"), default="install", nargs="?")
    parser.add_argument("--kit", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--serial")
    group.add_argument("--unpaired", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--defer-frontend", action="store_true", help="Explicitly install Mate only")
    parser.add_argument("--development", action="store_true")
    parser.add_argument("--confirm",choices=("purge","uninstall"))
    args = parser.parse_args()
    if args.action == "menu":
        actions = ("install","finish-pairing","install-frontend","inspect","status","repair","dry-run-cleanup","uninstall","purge","recover")
        print("Choose an operation:", ", ".join(actions))
        args.action = input("Operation [install]: ").strip() or "install"
        require(args.action in actions, "Unknown operation")
    kit = args.kit.resolve()
    root = Path("/")
    tx = Transaction(root, Services())
    if args.action in ("adopt-historical","inspect-historical"):
        if os.geteuid() != 0:
            elevate(args,kit)
            return
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            catalog = authenticated_catalog(kit, DEV_TRUST if args.development else TRUST, work)
            with tx.lock() if args.action == "adopt-historical" else contextlib.nullcontext():
                record = legacy_receipt(tx,catalog,work)
                files,dirs,links = removal_inventory(tx,record)
                print("Verified historical inventory:", *sorted(set(files)|dirs|set(links)),sep="\n")
                if args.action == "adopt-historical":
                    save(tx.receipt,record)
        return
    if args.action in ("repair","uninstall","purge","dry-run-cleanup"):
        if args.action in ("uninstall","purge") and args.yes:
            require(args.confirm == args.action, "Noninteractive removal requires --yes --confirm ACTION")
        if os.geteuid() != 0:
            elevate(args,kit)
            return
        if args.action == "dry-run-cleanup":
            remove_installation(tx,"purge",dry=True)
            return
        with tx.lock():
            require(not tx.journal.exists(), "Pending transaction: use recover first")
            if args.action == "repair":
                repair(tx)
            else:
                remove_installation(tx,args.action,dry=True)
                if not args.yes:
                    with open("/dev/tty") as tty:
                        print("Type " + args.action + " to proceed: ",end="",flush=True)
                        require(tty.readline().strip() == args.action, "Removal cancelled")
                remove_installation(tx,args.action)
                print("Completed:", args.action)
        return
    if args.action in ("status", "recover") and tx.state.exists() and os.geteuid() != 0:
        elevate(args, kit)
        return
    if args.action == "recover":
        if tx.state.exists():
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
    desktop = os.environ.get("SUDO_USER") if os.geteuid() == 0 else pwd.getpwuid(os.getuid()).pw_name
    integrated = (kit/"kit.json").exists()
    location = loader_root(root,desktop) if integrated else None
    if integrated:
        print("Decky Loader:", location or "not detected for the selected desktop user")
        if args.action == "install-frontend":
            require(location and not args.defer_frontend, "Frontend-only installation requires Decky Loader")
        elif location is None and not args.defer_frontend and args.action != "inspect":
            require(not args.yes and input("Install Mate only and defer the frontend? [y/N] ").lower() == "y",
                    "Frontend deferred only with explicit consent")
            args.defer_frontend = True
        if args.defer_frontend:
            location = None
    else:
        require(args.action != "install-frontend", "Frontend installation requires an integrated kit")

    def payload(work):
        if integrated:
            meta, archive = integrated_payload(kit, work, key, args.development)
            require(digest(Path(__file__)) == meta["files"]["mate-install.py"], "Running installer differs from signed kit")
            return meta, meta["components"]["runtime"], archive
        rec, archive = authenticate(kit, work, key, args.development)
        return None, rec, archive

    if args.action == "inspect" or os.geteuid() != 0:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            meta, rec, archive = payload(work)
            bundle = extract(archive, work, rec["source_sha"])
            run("/lib64/ld-linux-x86-64.so.2", "--list", bundle / "bin" / APP)
            print("Verified candidate", rec["version"], "release directory", BASE / "releases" / rec["source_sha"])
            print("Paired integration paths:", *(str(p) for p in FILES), sep="\n  ")
        if args.action == "inspect":
            return
    if args.action == "install-frontend":
        if not args.yes:
            require(input("Apply the verified frontend to this Loader? [y/N] ").lower() == "y", "Cancelled")
            args.yes = True
        if os.geteuid() != 0:
            elevate(args,kit)
            return
        with tx.lock():
            require(not tx.journal.exists(), "Pending transaction: recover first")
            with tx.workspace() as work:
                meta, _, _ = payload(work)
                previous = read_record(tx.receipt)
                require(previous["desktop_user"] == desktop and current(root) == previous["target"]
                        and contents(verified_release(root,previous)) == previous["release_files"],
                        "Installed runtime or desktop owner differs from receipt")
                tx.frontend(previous, meta, work, location, live=True)
        print("Verified Decky frontend installed. Open Gaming Mode and refresh the plugin list.")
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
        if tx.journal.exists():
            require(read_record(tx.journal).get("phase") not in ("remove","repair"),
                    "Finish the pending maintenance operation with recover before installing")
        tx.restore()
        with tx.workspace() as work:
            meta, rec, archive = payload(work)
            bundle = extract(archive, work, rec["source_sha"])
            run("/lib64/ld-linux-x86-64.so.2", "--list", bundle / "bin" / APP, stdout=subprocess.DEVNULL)
            if args.action == "finish-pairing":
                require(tx.receipt.is_file() and json.loads(tx.receipt.read_bytes())["runtime_sha256"] == rec["sha256"],
                        "Finish pairing requires the installed runtime kit")
            result = tx.install(bundle, rec, selection, desktop, work, kit=meta, location=location)
            if integrated:
                print("Decky frontend:", result["components"]["decky"]["state"])
                if location:
                    print("Installed files verified. Open Gaming Mode to check Loader discovery.")
            print("Installed", result["version"], "paired" if result["device"] else "unpaired; rerun finish-pairing with this kit")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, EOFError, OSError, KeyError, subprocess.SubprocessError, tarfile.TarError) as exc:
        sys.exit(f"Mate installation: {exc}")
