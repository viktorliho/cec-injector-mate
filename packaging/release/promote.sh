#!/usr/bin/env bash
# Called only by the protected publication job with an externally signed manifest.
set -euo pipefail
folder=$1
tag=$GITHUB_REF_NAME
python3 -B packaging/release/identity.py "$tag" >/dev/null
python3 -B packaging/release/release.py verify "$folder" packaging/release/trust/publisher.pem
python3 - "$folder/release.json" "$tag" "$(git rev-parse HEAD)" <<'PY'
import hashlib, json, subprocess, sys
from pathlib import Path
r = json.load(open(sys.argv[1]))
if (r["tag"], r["source_sha"]) != tuple(sys.argv[2:]):
    sys.exit("signed release identity differs from tag")
if any(row["id"] == "steamos-x86_64-decky" for row in r["distributions"]):
    kit, = [a["filename"] for a in r["artifacts"]
            if a["distribution"] == "steamos-x86_64-decky" and a["component"] == "installer"]
    key = "packaging/release/trust/publisher.pem"
    der = subprocess.check_output(["openssl", "pkey", "-pubin", "-in", key, "-outform", "DER"])
    subprocess.run(["python3", "-I", "packaging/steamos/installer/verify-first-install.py",
                    "--key", key, "--fingerprint", hashlib.sha256(der).hexdigest(),
                    Path(sys.argv[1]).parent / kit], check=True)
PY
# Upload to a non-public draft. Incomplete drafts require operator inspection.
args=(--verify-tag --draft --title "CEC Injector Mate $tag" --notes-file "$folder/release-notes.md")
if [[ $tag == *-rc.* ]]; then args+=(--prerelease); fi
gh release create "$tag" "${args[@]}" "$folder"/*
# Read back uploaded bytes before making any asset public.
download=$(mktemp -d)
trap 'rm -rf "$download"' EXIT
gh release download "$tag" --dir "$download"
diff -qr "$folder" "$download"
gh release edit "$tag" --draft=false
