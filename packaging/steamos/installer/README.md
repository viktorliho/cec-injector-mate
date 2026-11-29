# SteamOS Desktop Mode installer foundation

This development kit targets SteamOS on x86-64 PCs. SteamOS build qualification,
hardware acceptance, the Decky component and the integrated public download are
pending. The signed release inventory continues to require the complete product.

## Desktop workflow

Authenticate the downloaded kit using the independently trusted publisher key
before executing any file. Extract it, then run **Install Mate.desktop** in
Desktop Mode. Review the listed USB ports and planned system changes before
approving the terminal sudo prompt. A single reference Injector is proposed
automatically. Select a numbered port when several are connected. With none
connected, retry or defer pairing. Deferred installation stages the runtime
without creating hardware services or USB rules. Rerun the launcher after
connecting the Injector. Existing pairing survives unplugging.

The wizard requires SteamOS x86-64, Python 3.9+, OpenSSL with Ed25519 raw signing
support, zstd, systemd, udev, the system bus, sudo, the utilities used by the
canonical installer and 64 MiB available on each deployment filesystem. It
checks the runtime against the target dynamic loader before activation.
The exact OS build, USB Remote Wake, CEC behavior, Desktop launch and atomic
OS update require real-machine qualification.

## Commands

Run `python3 -I mate-install.py ACTION --kit DIRECTORY` from the authenticated
kit. Available actions are `inspect` (preflight, signature and loader checks),
`install`, `finish-pairing`, `status` and `recover`. Inspection writes only
to a temporary directory. Add `--yes --serial SERIAL` or `--yes --unpaired`
for explicit noninteractive activation. Finish pairing requires the original
runtime kit and a connected device. Status reads protected installation state.
Recovery rolls back an incomplete activation without needing the runtime archive.
The advanced explicit four-argument installer remains in the runtime payload.

## Development trust and CI

Assemble a development kit with
`python3 packaging/steamos/installer/build-development-kit.py COMPONENTS OUTPUT`.
CI uploads the **unsigned** development directory separately from release inputs.
Its desktop entry explicitly selects development mode. On a disposable system
the administrator independently enrolls a disposable Ed25519 **public** key at
`/var/lib/cec-injector-mate-installer-trust/development.pem` in a root-controlled directory.
Use the matching private key offline to sign both files:

```sh
openssl pkeyutl -sign -rawin -inkey test-private.pem -in runtime.record.json -out runtime.record.json.sig
openssl pkeyutl -sign -rawin -inkey test-private.pem -in mate-install.py -out mate-install.py.sig
```

Keep the private key outside the kit. The fixture tests generate temporary keys.
The RC path requires signed M17B2 release.json/release.sig, an independently
provisioned publisher.pem and a matching entry-point signature. First-install
publisher trust provisioning and final kit assembly remain release gates.
The privileged bootstrap rechecks the exact entry-point bytes with OpenSSL.
The installer verifies the signed runtime digest again inside root-private
storage before extracting regular files and directories and checking the
complete profile inventory. The daemon and Decky have no installer RPC.

## Transactions and migration

A nonblocking flock serializes maintenance under
`/var/lib/cec-injector-mate-installer` (0700). The root-owned receipt.json and
transaction.json use atomic write, fsync and rename. The journal records the
previous pointer, service states, configuration and integration snapshots before
activation. Releases live under `/opt/cec-injector-mate/releases/SOURCE_SHA`.
Identical release contents are reusable. A hash collision or an unrecognized
integration file stops installation. The installer renders the canonical
integration in private storage and reconciles live policy and protected backup
using the existing revision rules. It takes the final snapshot with main stopped.

Historical migration checks the manifest and installed binaries, both installation
identity files, exact integration contents, policy and backup. Recognized desktop
assets are inventoried for later cleanup. A service restart uses the passive main
unit. Boot is enabled for a future boot. If activation fails, recovery restores
the previous pointer, integration, policy and service state. The previous release
remains available after a successful upgrade. M17C2 owns retention, comprehensive
uninstall/purge, and recovery after external changes to previously owned files.
The receipt does not authorize arbitrary path deletion. Existing M15A exact
preservation entries are reused. No additional /etc keep pattern is needed for
transaction state in /var/lib.
