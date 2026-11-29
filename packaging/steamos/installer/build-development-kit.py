#!/usr/bin/env python3
"""Assemble a developer kit from existing component records without signing it."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("components", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
source = Path(__file__).resolve().parent
record, = args.components.glob("*steamos-x86_64.tar.zst.record.json")
metadata = json.loads(record.read_bytes())
name = metadata["filename"]
if Path(name).name != name or metadata["channel"] != "development" or metadata["component"] != "runtime":
    parser.error("Expected a development runtime record")
if args.output.exists():
    parser.error("Output already exists")
with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
    stage = Path(temp) / "kit"
    stage.mkdir()
    shutil.copyfile(record, stage / "runtime.record.json")
    shutil.copyfile(args.components / name, stage / name)
    shutil.copyfile(source / "mate-install.py", stage / "mate-install.py")
    desktop = stage / "Install Mate.desktop"
    text = (source / desktop.name).read_text()
    desktop.write_text(text.replace("'install', '--kit'", "'install', '--development', '--kit'"))
    desktop.chmod(0o755)
    shutil.copyfile(source / "README.md", stage / "README.md")
    stage.rename(args.output)
