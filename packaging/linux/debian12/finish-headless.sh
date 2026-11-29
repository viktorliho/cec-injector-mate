#!/bin/bash
set -euo pipefail
bundle=/out/bundle
recipe=/mate/packaging/linux/debian12
base=$(awk '$1 == "FROM" {print $2; exit}' "$recipe/Dockerfile")
cat > "$bundle/MANIFEST.txt" <<META
Bundle profile: steamos-x86_64-headless-v1
Mate commit: $1
libCEC commit: $2
p8-platform commit: $3
Patch SHA-256: $4
SteamOS ADL exclusion patch SHA-256: $5
Base image: $base
libCEC build metadata: UNAME_BIN=OFF
Compiler: $(c++ --version | head -1)
CMake: $(cmake --version | head -1)
Build: Release; BUILD_SHARED_LIBS=ON (dependencies); CEC_INJECTOR_MATE_BUILD_LINUX=ON CEC_INJECTOR_MATE_BUILD_LIBCEC=ON CEC_INJECTOR_MATE_BUILD_GUI=OFF BUILD_TESTING=ON
Source date epoch: $SOURCE_DATE_EPOCH
Status: development candidate
META
dpkg-query -W -f='${binary:Package}\t${Version}\n' | sort > "$bundle/packages.tsv"
cmp "$bundle/packages.tsv" "$recipe/headless-packages.lock"
cmp /etc/apt/sources.list.d/debian.sources "$recipe/snapshot.sources"
tag_args=()
if test -n "${MATE_RELEASE_TAG:-}"; then tag_args+=("$MATE_RELEASE_TAG"); fi
python3 /mate/packaging/release/identity.py "${tag_args[@]}" > /out/product.json
printf 'Product identity: %s\n' "$(cat /out/product.json)" >> "$bundle/MANIFEST.txt"
printf 'Package sources SHA-256: %s\n' "$(sha256sum "$recipe/snapshot.sources" | cut -d' ' -f1)" >> "$bundle/MANIFEST.txt"
install -d "$bundle/licenses"
install -m 644 /mate/LICENSE "$bundle/licenses/Mate-LICENSE"
install -m 644 /mate/THIRD_PARTY.md /usr/share/common-licenses/GPL-{2,3} "$bundle/licenses/"
for entry in 'libCEC /libcec-upstream' 'p8 /libcec-upstream/src/platform'; do
  read -r name dir <<< "$entry"
  install -m 644 "$dir/LICENSE.md" "$bundle/licenses/$name-LICENSE"
  install -m 644 "$dir/debian/copyright" "$bundle/licenses/$name-copyright"
done
verifier=/mate/packaging/linux/headless-payload.py
python3 -I "$verifier" stage "$bundle"
python3 -I "$verifier" index "$bundle"
python3 -I "$verifier" verify "$bundle"
python3 "$recipe/audit-elf.py" "$bundle" /out
nm -DC "$bundle/lib/libcec.so.7" > /work/libcec-symbols
if grep -E 'CADLEdidParser|ADL_Main_Control' /work/libcec-symbols || \
   grep -aF 'libatiadlxx.so' "$bundle/lib/libcec.so.7" >/dev/null; then
  echo 'Unexpected ADL implementation in SteamOS libCEC' >&2
  exit 1
fi
grep -Fq 'cec_project_adapter_transaction_v1' /work/libcec-symbols
# A transitive Qt dependency in a private DSO must fail the closure audit.
cp -a "$bundle" /work/negative-abi
cp /work/negative-abi/lib/libp8-platform.so.2 /work/negative-abi/lib/libQt6Test.so.6
patchelf --add-needed libQt6Test.so.6 /work/negative-abi/lib/libcec.so.7
if python3 "$recipe/audit-elf.py" /work/negative-abi /out > /work/negative.log 2>&1; then
  echo 'ABI audit accepted a Qt dependency' >&2; exit 1
fi
grep -Fq 'unexpected dependency: libQt6Test.so.6' /work/negative.log
bash "$recipe/../tests/headless-installation.sh" "$bundle"

# Ship the build inputs separately from the runtime payload.
mkdir -p /work/source/{mate,libcec,p8-platform}
git -C /mate archive "$1" | tar -xC /work/source/mate
git -C /libcec-upstream archive "$2" -- . ':(exclude)src/libcec/platform/adl/**' | tar -xC /work/source/libcec
git -C /libcec-upstream/src/platform archive "$3" | tar -xC /work/source/p8-platform
cd /out
archive() {
  tar --sort=name --mtime="@$SOURCE_DATE_EPOCH" --owner=0 --group=0 --numeric-owner \
    --format=posix --pax-option=delete=atime,delete=ctime -C "$1" -cf - "$2" |
    zstd -f -19 -T1 -o "$3"
}
archive /work source corresponding-source.tar.zst
archive /out bundle cec-injector-mate-steamos-x86_64.tar.zst
sha256sum cec-injector-mate-steamos-x86_64.tar.zst corresponding-source.tar.zst \
  bundle/inventory.json abi.json abi.txt > SHA256SUMS

python3 -B /mate/packaging/release/release.py stage-headless /out "${tag_args[@]}"
