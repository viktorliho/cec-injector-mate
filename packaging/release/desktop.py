"""Produce the offline Desktop Mode entry from one signed, verified kit."""
import base64
import hashlib
import json
import subprocess

from identity import ROOT

NAME = "Install-Mate.desktop"
VERIFY = ROOT / "packaging/steamos/installer/verify-first-install.py"
START = ROOT / "packaging/steamos/installer/desktop-entry.py"


def render(archive, key, identity, row, records):
    # Keep Exec small; the payload is inert data in Desktop Entry comments.
    pem = subprocess.check_output(["openssl", "pkey", "-pubin", "-in", key, "-pubout"])
    der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=pem)
    fingerprint = hashlib.sha256(der).hexdigest()
    inventory = dict(schema=1, **identity, distributions=[{"id": row["id"], "compatibility": row["compatibility"]}], artifacts=sorted(
        (r for r in records if r["distribution"] == row["id"]), key=lambda r: r["filename"]))
    header = (f"PUBLIC_KEY = {pem!r}\nFINGERPRINT = {fingerprint!r}\n"
              f"ARCHIVE = {archive.name!r}\nINVENTORY = {json.dumps(inventory, sort_keys=True)!r}\n")
    verifier, guard, _ = VERIFY.read_text().partition('if __name__=="__main__":')
    if not guard:
        raise ValueError("Missing verifier entry guard")
    program = verifier + "\n" + header + START.read_text()
    encoded = base64.b64encode(program.encode()).decode()
    command = "import base64;exec(base64.b64decode('" + encoded + "'))"
    data = base64.b64encode(archive.read_bytes())
    prefix = ('[Desktop Entry]\nType=Application\nName=Install CEC Injector Mate\n'
              'Comment=Install or maintain Mate on SteamOS\nTerminal=true\n'
              f'Exec=/usr/bin/python3 -I -c "{command}" %k\nIcon=system-software-install\n'
              'Categories=System;\n# MATE PAYLOAD\n').encode()
    return prefix + b"".join(b"#" + data[i:i+512] + b"\n" for i in range(0, len(data), 512))
