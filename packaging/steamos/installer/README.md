# SteamOS Desktop Mode installer foundation

This development kit targets SteamOS on x86-64 PCs. SteamOS build qualification,
hardware acceptance, license clearance and public signing are pending. The signed release inventory continues to require the complete product.

## First release candidate in Desktop Mode

These steps apply after an official RC is announced and the publisher verification
workflow is available. On a historical development installation, wait for the
approved backup and cleanup before starting this acceptance run.

1. Open the project's GitHub Releases page and select the announced RC tag.
   In its SteamOS x86-64 Downloads section choose the integrated installer
   archive. The runtime, frontend and source are already inside.
2. Authenticate verify-first-install.py against its independently obtained digest.
   From the download directory check the verifier with
   `printf '%s  verify-first-install.py\n' 'VERIFIER_SHA256' | sha256sum --check --strict -`.
   Replace VERIFIER_SHA256 with the independently supplied value. Stop unless
   the result is OK. The reviewed verifier can then be run with
   `/usr/bin/python3 -I ./verify-first-install.py --key publisher.pem --fingerprint KEY_DER_SHA256 --install ./EXACT_INSTALLER_FILENAME`.
   Substitute the independent key fingerprint and the announced archive name.
   A public RC requires approved fingerprints and an independently distributed procedure.
3. Run the verified bootstrap with --install. After signature and component checks,
   confirm key enrollment. In the authenticated wizard choose **install**, review
   the Injector and Loader directory and authorize system integration.
4. When the installer reports paired runtime and installed frontend, return to
   Gaming Mode. Open Quick Access → Decky → CEC Injector Mate. Check connection,
   API compatibility and Wake status. In Settings review the current policy,
   apply a change and check the value after refresh. During authorized hardware
   acceptance confirm remote navigation and one intended TV action.
5. With no Injector choose deferred pairing and later use **finish-pairing**.
   With no Loader confirm Mate-only installation and later use **install-frontend**
   after Loader is available and paired Mate is running. For a stopped service
   inspect status in Desktop Mode. For interrupted installation use **recover**,
   and for missing derived integration use **repair**. Review the plan before
   **uninstall** (retain settings) or **purge** (erase managed settings too).
   Gaming Mode Diagnostics exports a redacted report to Documents on request.

### Offline identity check for an RC

The release page must also provide the small release.json and release.sig
verification files. Keep them beside the single installer archive. Use the
independently trusted publisher.pem. In that directory run:

```sh
openssl pkey -pubin -in publisher.pem -outform DER | sha256sum
openssl pkeyutl -verify -pubin -inkey publisher.pem -rawin -in release.json -sigfile release.sig
```

Compare the first result to the independently published fingerprint. Continue
only after the second command prints `Signature Verified Successfully`.
Open release.json as text and find the installer entry for steamos-x86_64-decky.
Confirm its version and source_sha equal the top-level values, and its filename
matches the archive. Run `sha256sum -- *.tar.zst` in a directory containing
only this installer archive and compare the complete digest to the entry.
A missing trust anchor, bad signature or different checksum ends installation.
The authenticated first-install verifier performs enrollment. The production fingerprint awaits approval.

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

## Integrated Desktop Mode kit

Download the installer archive for SteamOS x86-64 listed in the official release.
Verify the publisher signature on the release metadata with the independently
obtained Mate public key and compare the installer archive digest before extraction
or opening the launcher. An unsigned CI build cannot activate a production install.
The kit contains the headless runtime, matching Decky ZIP, corresponding source,
notices, this guide and the signed installer inventory. No network is required
during activation. A development inventory and launcher require signatures from
the explicitly enrolled development key.

Open **Install Mate.desktop**. Review the Injector selection and Loader path,
confirm, then authorize the operation. If Loader is absent, choose whether to
defer the frontend. Enter Gaming Mode and open Mate from the Decky panel.
If the panel has not refreshed, use Loader's plugin reload control if available
or return to Gaming Mode at your convenience. The installer verifies files on
disk. Seeing the panel and checking Mate status verifies discovery by the running
Loader. Physical console acceptance is pending.

Use **install-frontend** from the same menu to complete deferred setup or
apply a compatible signed frontend to a running, paired Mate service. Finish
pairing first when the service is offline. The installer compares the live API,
service owner, main PID, invocation ID, session state and configuration revision.
Loader discovery follows the loaded system unit's PRIVILEGED_PATH, then its
unprivileged base and legacy PLUGIN_PATH settings. The plugins directory must
be administrator-owned. Supported custom roots are below the selected user's
home, /opt or /var/lib. Environment-file overrides require manual inspection.
The root-owned receipt records component origins and the selected Loader location.
On an interrupted update select **recover** with the authenticated kit. An
unexpected plugin directory, changed file or replacement Loader root requires
ownership review. **uninstall** and **purge** use the recorded plugin inventory.

## Commands

Run `python3 -I mate-install.py ACTION --kit DIRECTORY` from the authenticated
kit. The Desktop menu exposes installation, inspection, pairing and maintenance actions. Use `inspect` for preflight, signature and loader checks. Inspection writes only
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
publisher trust provisioning remains a release gate. Integrated builds also sign kit.json.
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
remains available after a successful upgrade. The maintenance actions below reconcile receipt-backed installations.
The receipt does not authorize arbitrary path deletion. Existing M15A exact
preservation entries are reused. No additional /etc keep pattern is needed for
transaction state in /var/lib.

## Maintenance reference

Use the authenticated kit outside /opt. The Desktop entry opens a terminal menu.
The CLI accepts `mate-install.py ACTION --kit DIRECTORY`. For development kits
add `--development`. Maintenance uses the authenticated bootstrap and its
normal OS authorization prompt. It needs no network connection.

| Action | Result |
|---|---|
| status | Show the protected receipt and transaction phase. |
| dry-run-cleanup | Enumerate exact receipt-backed purge candidates, accounts and ownership conflicts. Leaves installation and services untouched. |
| uninstall | Stop main, unlink owned enablement, remove verified components, clear pairing, and keep reconciled policy and backup bytes in root-only /var/lib/cec-injector-mate-installer/retained-settings.json. The next paired installation restores them. An unpaired installation defers restoration. |
| purge | Remove active integration, retained releases, configuration, backups, managed cache, component files and private installer state. Remove an installer-created, still-exclusive account/group after permission checks. Repeat safely on an empty installation. |
| repair | Verify current release bytes, identity, config copies and integration against the root-owned receipt. Recreate missing derived files or active pointer, reconcile a stale backup or recover missing live policy. Refuse ambiguous content changes. Preserve pairing; unpaired repair verifies runtime only. |
| recover | Finish a journaled removal or repair, or roll back an interrupted installation. A missing or damaged receipt requires ownership investigation. |
| inspect-historical / adopt-historical | With a separately reviewed release-inventory.sha256 and its detached .sig in the kit, validate every historical release and rendered integration. Inspection writes temporary files only. Adoption stores an ownership receipt for later maintenance. |

Interactive removal displays the plan and requires typing the operation.
Automation must supply `uninstall --yes --confirm uninstall` or
`purge --yes --confirm purge`. Unknown files, unexpected links, shared identities
and changed hashes stop the operation with the offending path or account.
Resolve the discrepancy and run recover if an intent was already recorded.
Retained settings and journals are private; they can contain policy and pairing.
No system journal, user-exported archive, administrator trust anchor or OS image
backup is included in the purge.

USB cleanup reloads system rules and retriggers only the selected tty, its USB
parent and uinput. The receipt can bind pre-install and applied ACLs to the
same node, boot and USB enumeration. Restore this baseline only while it still
applies. Missing historical evidence or a detached device requires verification
after physical reconnection. A remaining reference to an installer-created UID
or GID blocks recycling the identity. Follow the diagnostic for uinput if its
stock permissions require fresh OS enumeration.

The reserved optional Decky receipt entry has id `cec-injector-mate`, created=true
and a closed relative file/mode/digest inventory beneath the recorded user's
homebrew/plugins/cec-injector-mate directory. Externally absent files reconcile
during removal. Custom plugin roots require a future verified location contract.
The Desktop maintenance process runs independently of Decky. A future frontend
must hand off removal before unloading. Loader and sibling plugins remain intact.

A preserved historical account can be reused after purge if its service home is absent and its dedicated identity, primary group and exclusivity checks pass. The installer records it as pre-existing.
