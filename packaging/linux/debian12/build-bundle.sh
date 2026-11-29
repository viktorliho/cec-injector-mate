#!/bin/bash
set -euo pipefail

readonly device_commit=55fc7e6780e35cd5e636d140049ef68e99ad6950
readonly libcec_commit=3519af0715e654c43382423d843ad658f2e01cb4
readonly p8_commit=2748be52ae27e6007ef548b697d4a03ff7de4291
readonly patch_sha=2f7eb96e157735be3ea9a64cb933a61ad48e95887cdf5d3a701a98ee73fc4c2f
readonly adl_patch_sha=f765ffab27ac661e3176dd528122ab4ce1ee27450145d65dabf82bd6ff71da6a
readonly source_epoch=${SOURCE_DATE_EPOCH:?SOURCE_DATE_EPOCH is required}

case ${BUNDLE_PROFILE:-gui} in
  gui) gui=ON;;
  steamos-x86_64-headless-v1)
    # Upstream git-rev.sh inspects the working directory when stamping libCEC.
    cd /
    gui=OFF
    ;;
  *) echo 'unknown bundle profile' >&2; exit 2;;
esac
export LC_ALL=C.UTF-8 TZ=UTC ZERO_AR_DATE=1
umask 022
git config --global --add safe.directory /mate
git config --global --add safe.directory /libcec-upstream
git config --global --add safe.directory /libcec-upstream/.git
git config --global --add safe.directory /libcec-upstream/src/platform
git config --global --add safe.directory /libcec-upstream/.git/modules/src/platform
mate_commit=$(git -C /mate rev-parse HEAD)
test -z "$(git -C /mate status --porcelain)" || { echo "Mate source must be clean" >&2; exit 1; }
test "$(git -C /libcec-upstream rev-parse HEAD)" = "$libcec_commit"
test "$(git -C /libcec-upstream/src/platform rev-parse HEAD)" = "$p8_commit"
echo "$patch_sha  /mate/third_party/libcec/libcec-7.1.1-project-adapter-v1.patch" | sha256sum -c -

rm -rf /work /out/bundle
rm -f /out/cec-injector-mate-bundle.tar.zst /out/SHA256SUMS \
  /out/exported-symbol.txt
mkdir -p /work /out/bundle/bin /out/bundle/lib
git clone --quiet --no-hardlinks /libcec-upstream /work/libcec
git -C /work/libcec reset --hard "$libcec_commit"
rm -rf /work/libcec/src/platform
mkdir -p /work/libcec/src/platform
git -C /libcec-upstream/src/platform archive "$p8_commit" | tar -x -C /work/libcec/src/platform
git -C /work/libcec apply /mate/third_party/libcec/libcec-7.1.1-project-adapter-v1.patch

if test "$gui" = OFF; then
  adl_patch=/mate/third_party/libcec/steamos-without-adl.patch
  echo "$adl_patch_sha  $adl_patch" | sha256sum -c -
  git -C /work/libcec apply "$adl_patch"
  # Building with the directory physically absent catches transitive includes.
  rm -r /work/libcec/src/libcec/platform/adl
fi

cmake -S /work/libcec/src/platform -B /work/p8-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX=/work/prefix -DBUILD_SHARED_LIBS=ON
cmake --build /work/p8-build --parallel
cmake --install /work/p8-build
libcec_options=()
if test "$gui" = OFF; then
  # SetBuildInfo.cmake otherwise embeds the runner's uname -r in the DSO.
  libcec_options+=(-DUNAME_BIN:FILEPATH=OFF)
fi
PKG_CONFIG_PATH=/work/prefix/lib/pkgconfig cmake "${libcec_options[@]}" -S /work/libcec -B /work/libcec-build \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/work/prefix -DBUILD_SHARED_LIBS=ON
cmake --build /work/libcec-build --parallel
cmake --install /work/libcec-build
nm -D --defined-only /work/prefix/lib/libcec.so.7 \
  | grep ' cec_project_adapter_transaction_v1$' >/out/exported-symbol.txt

PKG_CONFIG_PATH=/work/prefix/lib/pkgconfig cmake -S /mate -B /work/mate-build \
  -DCMAKE_BUILD_TYPE=Release -DCEC_INJECTOR_MATE_BUILD_LINUX=ON \
  -DCEC_INJECTOR_MATE_BUILD_LIBCEC=ON \
  -DMATE_RELEASE_TAG="${MATE_RELEASE_TAG:-}" -DBUILD_TESTING=ON -DCEC_INJECTOR_MATE_BUILD_GUI="$gui"
cmake --build /work/mate-build --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-4}"
LD_LIBRARY_PATH=/work/prefix/lib ctest --test-dir /work/mate-build --output-on-failure
install -m 0755 /work/mate-build/cec-injector-mate /out/bundle/bin/
install -m 0644 /work/prefix/lib/libcec.so.7 /out/bundle/lib/
install -m 0644 /work/prefix/lib/libp8-platform.so.2 /out/bundle/lib/
patchelf --set-rpath '$ORIGIN/../lib' /out/bundle/bin/cec-injector-mate
patchelf --set-rpath '$ORIGIN' /out/bundle/lib/libcec.so.7

if test "$gui" = OFF; then
  /mate/packaging/linux/debian12/finish-headless.sh "$mate_commit" "$libcec_commit" "$p8_commit" "$patch_sha" "$adl_patch_sha"
  exit
fi
install -m 0755 /work/mate-build/applications/gui/cec-injector-mate-gui /out/bundle/bin/
mkdir -p /out/bundle/share/icons/hicolor
cp -a /mate/applications/gui/resources/icon/hicolor/. /out/bundle/share/icons/hicolor/
patchelf --set-rpath '$ORIGIN/../lib' /out/bundle/bin/cec-injector-mate-gui
exe_sha=$(sha256sum /out/bundle/bin/cec-injector-mate | cut -d' ' -f1)
gui_sha=$(sha256sum /out/bundle/bin/cec-injector-mate-gui | cut -d' ' -f1)
cec_sha=$(sha256sum /out/bundle/lib/libcec.so.7 | cut -d' ' -f1)
p8_sha=$(sha256sum /out/bundle/lib/libp8-platform.so.2 | cut -d' ' -f1)
cat >/out/bundle/MANIFEST.txt <<EOF
CEC Injector Mate production bundle
Mate commit: $mate_commit
Device context commit: $device_commit
libCEC: 7.1.1, commit $libcec_commit
p8-platform commit: $p8_commit
Mate libCEC patch SHA-256: $patch_sha
Build userspace: Debian 12.11
Compiler: $(c++ --version | head -n1)
CMake: $(cmake --version | head -n1)
Executable SHA-256: $exe_sha
GUI executable SHA-256: $gui_sha
GUI Qt runtime strategy: SteamOS system Qt 6 (minimum symbol level Qt_6.4)
GUI Qt platform plugins: system Wayland and XCB
libcec.so.7 SHA-256: $cec_sha
libp8-platform.so.2 SHA-256: $p8_sha
Source date epoch: $source_epoch
Status: production-installation-candidate
EOF
tar --sort=name --mtime="@$source_epoch" --owner=0 --group=0 --numeric-owner \
  --format=posix --pax-option=delete=atime,delete=ctime -C /out -cf - bundle \
  | zstd -19 -T1 -o /out/cec-injector-mate-bundle.tar.zst
sha256sum /out/cec-injector-mate-bundle.tar.zst /out/bundle/bin/cec-injector-mate \
  /out/bundle/bin/cec-injector-mate-gui \
  /out/bundle/lib/libcec.so.7 /out/bundle/lib/libp8-platform.so.2 \
  /out/bundle/MANIFEST.txt >/out/SHA256SUMS
