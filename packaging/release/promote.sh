#!/usr/bin/env bash
# Called only by the protected publication job with an externally signed manifest.
set -euo pipefail
folder=$1
tag=$GITHUB_REF_NAME
python3 -B packaging/release/identity.py "$tag" >/dev/null
python3 -B packaging/release/release.py verify "$folder" packaging/release/trust/publisher.pem
python3 - "$folder/release.json" "$tag" "$(git rev-parse HEAD)" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
if (r["tag"], r["source_sha"]) != tuple(sys.argv[2:]):
    sys.exit("signed release identity differs from tag")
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
