# Installing a recipient-modified SteamOS build

The local administrator may rebuild, relink, debug and install a modified copy.
Use a separate machine or a disposable installation. The production updater
continues to require the official publisher. A personal build uses its own
source identity and, for the development wizard, its own development key.

## Rebuild the offered source

Extract the matching corresponding-source.tar.zst in an empty build directory.
It contains source/{mate,libcec,p8-platform}. In the controlled Debian builder,
with the extracted directory mounted at /out, run:

```sh
cd /out
cp -a source/p8-platform/. source/libcec/src/platform/
(cd source/libcec && git apply ../mate/third_party/libcec/libcec-7.1.1-project-adapter-v1.patch &&
 git apply ../mate/third_party/libcec/steamos-without-adl.patch)
export PKG_CONFIG_PATH=/out/prefix/lib/pkgconfig
cmake -S source/libcec/src/platform -B p8 -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DCMAKE_INSTALL_PREFIX=/out/prefix
cmake --build p8 && cmake --install p8
cmake -S source/libcec -B cec -DUNAME_BIN:FILEPATH=OFF -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DCMAKE_INSTALL_PREFIX=/out/prefix
cmake --build cec && cmake --install cec
cmake -S source/mate -B host -DCMAKE_BUILD_TYPE=Release -DCEC_INJECTOR_MATE_BUILD_LINUX=ON -DCEC_INJECTOR_MATE_BUILD_LIBCEC=ON -DCEC_INJECTOR_MATE_BUILD_GUI=OFF -DBUILD_TESTING=ON
cmake --build host
LD_LIBRARY_PATH=/out/prefix/lib ctest --test-dir host --output-on-failure
```

Make the intended edits before building. For an independently identified Mate
bundle, use a clean personal Mate checkout at the published revision, commit
your changes locally and leave MATE_RELEASE_TAG unset. Alternatively initialize
a private Git tree from source/mate. In that case restore the literal
`archived_sha = "$Format:%H$"` placeholder in packaging/release/identity.py
before the first commit so Git can stamp the new revision. Follow the
[controlled builder](../linux/debian12/README.md) with the pinned dependency
checkouts. To carry local dependency changes in that recipe, include the patch
and its digest in the personal source revision, build recipe and source offering.

For a local runtime use the development wizard. Set COMPONENTS to your build's
components directory, KIT to a new directory and KEY to a private path outside
it. In the same personal checkout:

```sh
umask 077
python3 packaging/steamos/installer/build-development-kit.py "$COMPONENTS" "$KIT"
openssl genpkey -algorithm ED25519 -aes-256-cbc -out "$KEY"
openssl pkey -in "$KEY" -pubout -out development.pem
for f in runtime.record.json mate-install.py; do
  openssl pkeyutl -sign -rawin -inkey "$KEY" -in "$KIT/$f" -out "$KIT/$f.sig"
done
```

On your own clean test system, explicitly enroll your public development key
as described in the [development wizard instructions](../steamos/installer/README.md).
Verify its fingerprint across the transfer. Preserve any existing trust anchors.
Launch your reviewed development wizard with `menu --development --kit` and
the kit directory. Review the plan and authorize the install. Personal keys
never enroll as publisher.pem. An identity collision requires a distinct
recipient revision. The signed production updater remains independent.

## Relink the LGPL library

In source/mate/applications/decky use the pinned Node and pnpm versions.
Install the lockfile with a private copy of packages, then make an intended
source change under ../../third_party/decky-api-1.1.3/src. From the frontend
directory:

```sh
corepack pnpm install --frozen-lockfile --package-import-method=copy
api=$(realpath node_modules/@decky/api)
cp ../../third_party/decky-api-1.1.3/src/* "$api/src/"
corepack pnpm exec tsc --target ES2020 --module ESNext --moduleResolution node --skipLibCheck --declaration --outDir "$api/dist" "$api/src/index.ts" "$api/src/types.d.ts"
corepack pnpm build
```

The resulting dist/index.js includes the modified library. Keep the original
license texts and the Python backend when testing a personal frontend. For a
personal install, unpack a matching development plugin into a new private
directory and replace dist/index.js with the relinked file after replacing
its single __MATE_PACKAGED_VERSION__ token with the package.json version.
Package that single cec-injector-mate directory and use Loader's local ZIP
installation on your own test system. A receipt-managed official installation
will report changed bytes. Use a separate test installation. Future
redistribution of a modified combination requires its own source and notices.

For a clean, owner-controlled disposable SteamOS system the runtime-only wizard
accepts this one-time development-key enrollment. Verify the public key first.
Use an empty trust directory; stop and inspect any existing installation or
conflicting key. The hard link below fails if a key already occupies that name.

```sh
set -eu
trust=/var/lib/cec-injector-mate-installer-trust
test ! -e "$trust" && test ! -L "$trust" || exit 1
sudo install -d -o root -g root -m 0755 "$trust"
tmp=$(sudo mktemp "$trust/.local-public.XXXXXXXX")
sudo install -o root -g root -m 0644 development.pem "$tmp"
sudo ln -- "$tmp" "$trust/development.pem"
sudo rm -- "$tmp"
python3 -I "$KIT/mate-install.py" menu --development --kit "$KIT"
```
