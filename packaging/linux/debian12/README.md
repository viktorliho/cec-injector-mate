# SteamOS x86-64 headless development payload

This is a development candidate for the first Mate distribution. Mate remains a cross-platform reference implementation. The default Debian builder still builds the optional Qt desktop bundle. Select the headless profile explicitly:

```sh
docker build --build-arg BUNDLE_PROFILE=steamos-x86_64-headless-v1 \
  -t mate-headless packaging/linux/debian12
mkdir -p build/headless
docker run --rm --network none -v "$PWD:/mate:ro" \
  -v "$LIBCEC_CHECKOUT:/libcec-upstream:ro" -v "$PWD/build/headless:/out" \
  -e SOURCE_DATE_EPOCH="$(git show -s --format=%ct)" mate-headless \
  bash /mate/packaging/linux/debian12/build-bundle.sh
```

Use a clean Mate checkout and a libCEC checkout at the commit in build-bundle.sh with src/platform checked out at the specified p8-platform commit. The steamos-headless CI job includes the exact fetch commands. The common pipeline verifies the patch digest and exported transaction symbol, links against that build, runs CTest and uses the existing Linux/sd-bus composition with GUI disabled. The Dockerfile pins the base image. The headless profile resolves packages from its pinned snapshot and checks the package lock. packages.tsv records the actual builder package inventory. The headless recipe suppresses the upstream kernel-release stamp. Equal hashes across two clean builds in one environment do not establish reproducibility across hosts or future package updates.

## Use and verification

Download the development workflow artifact, retain its corresponding source alongside the runtime, and check SHA256SUMS from the extracted artifact root. Extract the trusted runtime tar.zst into a fresh private directory. As an ordinary user run:

```sh
python3 -I bundle/installation/linux/headless-payload.py verify bundle
bundle/bin/cec-injector-mate --help
```

The closed file/mode contract rejects extra paths, special files and all internal symlinks. inventory.json has canonical bytes computed from relative regular file names, expected modes and SHA-256. Its own path/mode are fixed; the enclosing archive and external checksum cover its bytes. MANIFEST.txt identifies the profile and build. This integrity check detects corruption. Authenticating the publisher and safely importing untrusted downloads belong to M17B2/M17C. Treat the verifier, archive and its installer as trusted development inputs.

The executable is the foreground daemon (also --boot-once). Bundled libexec entry points are readiness, health-check, frontend-health (D-Bus probe) and diagnostics. The installation/linux directory contains the canonical installer, uninstall and repair-installed scripts plus their generators, templates and configuration helpers. installation/steamos holds both preservation fragments. Linux installation still takes BUNDLE VID PID SERIAL. An isolated fixture can set CEC_MATE_ROOT to an absolute temporary directory. Real activation, repair and removal require local administrative authorization. Use installed installation/linux/repair-installed.sh for reconstruction without starting units. uninstall.sh retains state by default; --purge-state removes it. GUI bundles with legacy manifests retain their existing Qt checks. Same-SHA GUI and headless bundles share the existing release directory, so simultaneous installation is unsupported. Automated discovery, switching/migration of old desktop integration, transactional rollback and the ownership receipt remain M17C.

## Runtime environment

* **Bundled ELF:** bin/cec-injector-mate, lib/libcec.so.7 and lib/libp8-platform.so.2. Read abi.txt or abi.json for each ELF interpreter, DT_NEEDED, SONAME, search paths, imported symbol versions and recursive library resolution. Private paths resolve relative to the ELF. Absolute system paths are observations inside the Debian audit environment.
* **Expected host libraries:** x86-64 glibc loader, libc, libm, libstdc++, libgcc_s, libdrm, libudev and libsystemd, plus the system libraries used by those providers. Their recursive closure can differ by target build. Imported versions come from the ELF version-needs section. The Debian build environment, measured symbol floor, tested target and supported SteamOS versions are separate facts. Official target support awaits SteamOS hardware acceptance.
* **Start and health:** systemd/logind, system D-Bus, udev/sysfs, selected CDC tty/by-id, DRM primary node, uinput and appropriate account/group access. POSIX sh, find, head, sed, wc, cat, date and sleep support readiness. Health uses systemctl, journalctl, busctl, systemd-inhibit, runuser, test, getent, id, cut, grep, tail and stat.
* **Installation and repair:** Python 3 standard library for inventory verification; sh, install, cp, mv, rm, ln, mkdir, readlink, dirname, chmod, chown, mktemp, od, tr, cmp, awk, sync, sort, uniq, SHA-256 utility and the above command families. Live setup also uses useradd, udevadm and polkit/logind integration. SteamOS requires its existing holo-sync-var dry-run support, rsync and keep-list mechanism. Layout uses /opt, /etc, /var/lib and /run.
* **Diagnostics and removal:** tar/gzip, mktemp, date, unit journal, effective permissions and sysfs. Removal additionally uses userdel/groupdel and reloads service/bus/udev configuration. Runtime archive extraction requires zstd support. No compiler, CMake, Node.js, desktop Qt plugins, package installation or writable /usr is part of the target workflow. A missing host prerequisite is a qualification issue.

## Corresponding source and publication gate

corresponding-source.tar.zst contains the tracked Mate tree (including installation/build recipes and the exact patch), pinned libCEC sources with the unused historical ADL directory excluded, and the pinned p8-platform tree. To reconstruct the dependency input, place the p8-platform tree under libcec/src/platform and apply both Mate patches in build order. See the [recipient rebuild and relink instructions](../../release/recipient-build.md). The build script uses Git checkouts to verify source identities. Neither the build toolchain nor system libraries from the Debian builder are copied into the runtime. Release artifacts include upstream license statements, Debian copyright notices, GPL texts and the Mate license/third-party policy. Both Pulse-Eight trees state GPL-2.0-or-later or a separate commercial license. No commercial permission is assumed. Review the license choice and obligations for the linked combination, attribution and sufficiency of corresponding source before public redistribution. The candidate makes no change to project licensing.

For M17B2 the headless build uses the locked Debian snapshot and exact package
inventory. The unversioned filenames above remain development build outputs.
Product assembly consumes the versioned copies and receipts in components/.
See the [unified release contract](../../release/README.md).

The [Desktop Mode installer foundation](../../steamos/installer/README.md) consumes the versioned runtime component and its signed identity.
