"""One product identity for build tools and future UI/API consumers."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:-rc\.[1-9][0-9]*)?")
SHA = re.compile(r"[a-f0-9]{40}")


def product(version, sha, tag=None):
    if not VERSION.fullmatch(version) or not SHA.fullmatch(sha):
        raise ValueError("invalid product version or source SHA")
    if tag is not None and tag != "v" + version:
        raise ValueError("tag must match VERSION exactly")
    if tag is None:
        base = version.split("-")[0]
        version = f"{base}-dev+g{sha}"
    return {"product": "cec-injector-mate", "version": version, "tag": tag,
            "source_sha": sha, "channel": "development" if tag is None else
            ("candidate" if "-rc." in version else "stable")}


def checkout(tag=None):
    def rev(ref):
        return subprocess.check_output(["git", "-c", f"safe.directory={ROOT}", "-C", ROOT, "rev-parse", "--verify", ref],
                                       text=True).strip()
    # git archive substitutes the originating commit. An extracted source tree
    # can build a development binary, even inside an unrelated Git checkout.
    archived_sha = "$Format:%H$"
    if SHA.fullmatch(archived_sha):
        if tag:
            raise ValueError("tagged builds require a verified Git checkout")
        return product((ROOT / "VERSION").read_text().strip(), archived_sha)
    sha = rev("HEAD")
    identity = product((ROOT / "VERSION").read_text().strip(), sha, tag)
    if tag and rev(f"refs/tags/{tag}^{{commit}}") != sha:
        raise ValueError("tag does not resolve to checked-out commit")
    return identity


def write_header(path, identity):
    # product() constrains every interpolated value to the public identity grammar.
    lines = ["#pragma once", "namespace mate_build {"]
    for key in ("version", "source_sha", "channel"):
        lines.append(f'inline constexpr char {key}[] = "{identity[key]}";')
    lines.append("}")
    data = ("\n".join(lines) + "\n").encode("ascii")
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag", nargs="?")
    parser.add_argument("--header", type=Path)
    args = parser.parse_args()
    identity = checkout(args.tag)
    if args.header:
        write_header(args.header, identity)
    else:
        print(json.dumps(identity, sort_keys=True))
