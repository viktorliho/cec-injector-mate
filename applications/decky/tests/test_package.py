import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from package_plugin import ROOT, load, payload, validate
from identity import checkout


class Package(unittest.TestCase):
    def test_layout_and_identity(self):
        identity = checkout()
        files = payload(identity, ROOT / "build/decky-cache")
        root = "cec-injector-mate/"
        self.assertTrue(all(p.startswith(root) and ".." not in p.split("/") for p in files))
        self.assertEqual(json.loads(files[root + "package.json"])["version"], identity["version"])
        self.assertEqual(json.loads(files[root + "product.json"]), identity)
        self.assertEqual(json.loads(files[root + "plugin.json"])["flags"], [])
        self.assertNotIn(b"__MATE_PACKAGED_VERSION__", files[root + "dist/index.js"])

    def test_reject_unexpected_modified_or_missing_entry(self):
        for name, data in (("../bad", b"test"), ("node_modules/unexpected", b""), ("file", b"wrong")):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "bad.zip"
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr(name, data)
                with self.assertRaises(ValueError):
                    validate(path, {"file": b"expected"})

    def test_bundled_client_without_xml(self):
        import subprocess
        import sys
        from package_plugin import wheel_files
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, data in wheel_files(ROOT / "build/decky-cache").items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            code = """import sys
sys.modules['xml.etree.ElementTree'] = None
sys.path.insert(0, sys.argv[1])
from dbus_next.aio import MessageBus
from dbus_next import Message, Variant
assert Message and Variant and MessageBus
"""
            subprocess.run([sys.executable, "-IB", "-c", code, str(root / "py_modules")], check=True)
