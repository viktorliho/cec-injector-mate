"""One product identity for build tools and future UI/API consumers."""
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
        return subprocess.check_output(["git", "-C", ROOT, "rev-parse", "--verify", ref],
                                       text=True).strip()
    sha = rev("HEAD")
    identity = product((ROOT / "VERSION").read_text().strip(), sha, tag)
    if tag and rev(f"refs/tags/{tag}^{{commit}}") != sha:
        raise ValueError("tag does not resolve to checked-out commit")
    return identity


if __name__ == "__main__":
    print(json.dumps(checkout(*sys.argv[1:]), sort_keys=True))
