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
Base image: $base
Compiler: $(c++ --version | head -1)
CMake: $(cmake --version | head -1)
Build: Release; BUILD_SHARED_LIBS=ON (dependencies); CEC_INJECTOR_MATE_BUILD_LINUX=ON CEC_INJECTOR_MATE_BUILD_LIBCEC=ON CEC_INJECTOR_MATE_BUILD_GUI=OFF BUILD_TESTING=ON
Source date epoch: $SOURCE_DATE_EPOCH
Status: development candidate
META
dpkg-query -W -f='${binary:Package}\t${Version}\n' | sort > "$bundle/packages.tsv"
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
git -C /libcec-upstream archive "$2" | tar -xC /work/source/libcec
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
