#!/usr/bin/python3 -I
"""Offline first-install verifier. Authenticate this file independently before running it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import platform
import stat
import subprocess
import sys
import tarfile
import tempfile

APP = "cec-injector-mate"
DIST = "steamos-x86_64-decky"
# Replacing this value requires the publisher's separate trust/custody approval.
PUBLISHER_FINGERPRINT = None
KEY_PREFIX = bytes.fromhex("302a300506032b6570032100")  # DER SubjectPublicKeyInfo, Ed25519
OPENSSL = "/usr/bin/openssl"
ZSTD = "/usr/bin/zstd"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=60, env={"PATH":"/usr/bin","LC_ALL":"C"}, **kwargs)


def prerequisites():
    require(os.access(ZSTD, os.X_OK) and os.access(OPENSSL, os.X_OK), "Stock zstd and OpenSSL 3 are required")
    version = re.match(rb"OpenSSL ([0-9]+)\.", command(OPENSSL,"version",capture_output=True).stdout)
    require(version and int(version[1]) >= 3, "OpenSSL 3 or later is required")


def installation_host(os_release, architecture):
    require(architecture == "x86_64" and re.search(r'^ID="?steamos"?$', os_release, re.MULTILINE),
            "First-install enrollment requires SteamOS x86-64")
    require(os.access("/usr/bin/sudo", os.X_OK), "Interactive sudo is required for enrollment")


def copy_input(path, dest, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit, "Invalid input: " + path.name)
        data = stream.read(info.st_size + 1)
        require(len(data) == info.st_size, "Input changed: " + path.name)
        dest.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def signed(path, signature, key):
    require(signature.stat().st_size == 64, "Expected an Ed25519 signature")
    command(OPENSSL, "pkeyutl", "-verify", "-pubin", "-inkey", key, "-rawin", "-in", path,
            "-sigfile", signature, stdout=subprocess.DEVNULL)


def metadata(path):
    raw = path.read_bytes()
    obj = json.loads(raw)
    canonical = (json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("ascii")
    require(raw == canonical, "Expected canonical metadata")
    return obj


def verify(downloads, archive, key, fingerprint, stage, development):
    prerequisites()
    require(re.fullmatch("[0-9a-f]{64}",fingerprint) and
            (development or fingerprint == PUBLISHER_FINGERPRINT), "Publisher fingerprint unavailable or unapproved")
    public = stage/"key.pem"
    copy_input(key, public, 8192)
    der = command(OPENSSL,"pkey","-pubin","-in",public,"-outform","DER",capture_output=True).stdout
    require(der.startswith(KEY_PREFIX) and len(der)==len(KEY_PREFIX)+32 and
            hashlib.sha256(der).hexdigest()==fingerprint, "Independent Ed25519 fingerprint mismatch")
    # Normalize before enrollment, dropping any appended PEM objects.
    public.write_bytes(command(OPENSSL,"pkey","-pubin","-inform","DER","-pubout",input=der,capture_output=True).stdout)
    for n,limit in (("release.json",1024**2),("release.sig",64)):
        copy_input(downloads/n,stage/n,limit)
    signed(stage/"release.json",stage/"release.sig",public)
    release = metadata(stage/"release.json")
    identity = {k:release[k] for k in ("product","version","source_sha","channel","tag")}
    version, sha = identity["version"], identity["source_sha"]
    number = r"(?:0|[1-9][0-9]*)"
    base = rf"{number}\.{number}\.{number}"
    require(release["schema"]==1 and identity["product"]==APP and re.fullmatch("[0-9a-f]{40}",sha), "Invalid release identity")
    if development:
        require(identity["channel"]=="development" and identity["tag"] is None and
                re.fullmatch(base+r"-dev\+g"+sha,version), "Expected a development identity")
    else:
        require(re.fullmatch(base+r"(?:-rc\.[1-9][0-9]*)?",version) and identity["tag"]=="v"+version and
                identity["channel"]==("candidate" if "-rc." in version else "stable"), "Invalid product tag")
    names = {"installer":f"{APP}-installer-{version}-steamos-x86_64.tar.zst","runtime":f"{APP}-{version}-steamos-x86_64.tar.zst",
             "source":f"{APP}-{version}-source.tar.zst","decky":f"{APP}-decky-{version}.zip","guide":f"{APP}-{version}-steamos-guide.md"}
    records = {}
    for record in release["artifacts"]:
        if record["distribution"] != DIST:
            continue
        role = record["component"]
        require(role in names and role not in records and record["filename"]==names[role] and
                all(record[k]==v for k,v in identity.items()) and re.fullmatch("[a-f0-9]{64}",record["sha256"]) and
                type(record["size"]) is int and 0 < record["size"] <= 96*1024**2, "Invalid release component")
        records[role]=record
    require(records.keys()==names.keys() and archive.name==names["installer"], "Wrong installer archive or incomplete release")
    payload=stage/"archive.zst"
    require(copy_input(archive,payload,records["installer"]["size"])==records["installer"]["sha256"]
            and payload.stat().st_size==records["installer"]["size"], "Installer digest mismatch")
    mandatory = {"Install Mate.desktop","mate-install.py","LICENSE","THIRD_PARTY.md",*(names[k] for k in ("source","runtime","guide","decky"))}
    expected = mandatory | {"kit.json","kit.json.sig","mate-install.py.sig"}
    output=stage/"kit"
    output.mkdir(mode=0o700)
    hashes={}
    total=0
    with subprocess.Popen([ZSTD,"-dc",payload],stdout=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout,mode="r|") as tar:
                for entry in tar:
                    name=entry.name.removeprefix("CEC Injector Mate/")
                    total+=entry.size
                    require(entry.name=="CEC Injector Mate/"+name and name in expected and name not in hashes
                            and entry.isfile() and entry.mode==(0o755 if name=="Install Mate.desktop" else 0o644)
                            and 0 < entry.size <= 32*1024**2 and total <= 96*1024**2, "Unsafe kit member")
                    data=tar.extractfile(entry).read()
                    hashes[name]=hashlib.sha256(data).hexdigest()
                    (output/name).write_bytes(data)
            tail=proc.stdout.read(32769)
            require(len(tail)<=32768 and not tail.strip(b"\0") and proc.wait()==0, "Invalid archive ending")
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
    require(hashes.keys()==expected, "Incomplete kit")
    for name in ("kit.json","mate-install.py"):
        signed(output/name, output/(name+".sig"), public)
    kit=metadata(output/"kit.json")
    rows=[r for r in release["distributions"] if r["id"]==DIST]
    require(len(rows)==1 and kit["compatibility"]==rows[0]["compatibility"] and kit["schema"]==1 and kit["distribution"]==DIST
            and all(kit[k]==v for k,v in identity.items()) and kit["files"]=={k:hashes[k] for k in mandatory}
            and kit["components"]=={k:records[k] for k in ("runtime","source","decky")}, "Kit identity mismatch")
    for role in ("source","runtime","guide","decky"):
        n=names[role]
        require(hashes[n]==records[role]["sha256"] and (output/n).stat().st_size==records[role]["size"], "Embedded component mismatch")
    return version


# No downloaded program or installer-selected path participates in enrollment.
ENROLL = """
import hashlib, os, pathlib, stat, subprocess, sys, tempfile
public = sys.stdin.buffer.read(8193)
der = subprocess.run(['/usr/bin/openssl','pkey','-pubin','-outform','DER'],input=public,check=True,capture_output=True).stdout
if len(public)>8192 or hashlib.sha256(der).hexdigest()!=sys.argv[2]: sys.exit('Key changed during enrollment')
base=pathlib.Path('/var/lib/cec-injector-mate-installer-trust')
try:
    base.mkdir(mode=0o755)
except FileExistsError:
    pass
else:
    base.chmod(0o755)  # Public key must remain readable with a restrictive sudo umask.
for directory in (base,*base.parents):
    s=directory.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid or s.st_mode & 0o022: sys.exit('Unsafe trust directory')
dest=base/({'development':'development.pem','publisher':'publisher.pem'}[sys.argv[1]])
with tempfile.NamedTemporaryFile(dir=base) as tmp:
    tmp.write(public); tmp.flush(); os.fchmod(tmp.fileno(),0o644); os.fsync(tmp.fileno())
    try: os.link(tmp.name,dest)
    except FileExistsError:
        s=dest.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid or s.st_mode & 0o022 or dest.read_bytes()!=public: sys.exit('Existing trust anchor differs')
fd=os.open(base,os.O_DIRECTORY); os.fsync(fd); os.close(fd)
"""


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("--key",required=True,type=Path)
    parser.add_argument("--fingerprint",required=True)
    parser.add_argument("--development",action="store_true")
    parser.add_argument("--install",action="store_true",help="Enroll the verified key and open the verified installer")
    args=parser.parse_args()
    require(os.geteuid()!=0, "Start verification as the desktop user")
    with tempfile.TemporaryDirectory() as tmp:
        stage=Path(tmp)
        version=verify(args.archive.parent,args.archive,args.key,args.fingerprint,stage,args.development)
        print("Verified",version,"Ed25519 fingerprint",args.fingerprint,flush=True)
        if args.install:
            installation_host(Path("/etc/os-release").read_text(), platform.machine())
            require(input("Enroll this key and open the installer? [y/N] ").lower()=="y","Cancelled")
            command("/usr/bin/sudo","--","/usr/bin/python3","-I","-c",ENROLL,
                    "development" if args.development else "publisher",args.fingerprint,input=(stage/"key.pem").read_bytes())
            argv=["/usr/bin/python3","-I",stage/"kit/mate-install.py","menu","--kit",stage/"kit"]
            if args.development:
                argv.append("--development")
            subprocess.run(argv,check=True)
if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError,tarfile.TarError) as error:
        sys.exit("First-install verification: "+str(error))
