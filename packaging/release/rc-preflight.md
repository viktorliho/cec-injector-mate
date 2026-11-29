# SteamOS release candidate preflight

## Signing ceremony (proposed, separate approval required)

Name the publisher and recovery custodian, approve a fingerprint publication
channel independent of the release download, and designate two offline encrypted
media in separate custody. On the offline signing workstation use a fresh
private directory. Enter the encryption passphrase at OpenSSL's terminal prompt.
Keep the recovery passphrase separately under the agreed custody policy.

```sh
umask 077
openssl genpkey -algorithm ED25519 -aes-256-cbc -out mate-release-private.pem
openssl pkey -in mate-release-private.pem -pubout -out publisher.pem
openssl pkey -pubin -in publisher.pem -outform DER | sha256sum
```

The last command prints 64 hexadecimal digits and a stdin marker. Copy the
**encrypted** PEM onto the offline backup media, then on a separate offline
machine export its public key and compare DER fingerprints. Sign a challenge
with the recovered key and verify it with the independently retained public key.
Only after owner approval commit the public PEM at packaging/release/trust/publisher.pem.
Establish a supported first-install enrollment of that same key at
/var/lib/cec-injector-mate-installer-trust/publisher.pem. The verified first-install helper enrolls this anchor. Its production fingerprint and independent distribution channel require approval. See [first-install trust](first-install-trust.md).

## Sign and promote one immutable set of bytes

1. Review the tag-to-commit mapping, complete CI run, artifact receipts,
   corresponding sources and clearance. Independently recompute kit.json with
   the matching source and producer archives. Compare mate-install.py to the
   tagged source. Review evidence for each exact artifact digest.
2. Sign kit.json and mate-install.py offline. For each reviewed file set
   FILE to its exact filename and run the following commands.

```sh
openssl pkeyutl -sign -rawin -inkey mate-release-private.pem -in "$FILE" -out "$FILE.sig"
openssl pkeyutl -verify -rawin -pubin -inkey publisher.pem -in "$FILE" -sigfile "$FILE.sig"
```

   Expected verifier output is `Signature Verified Successfully`. With separate
   authorization, convey only base64 detached signatures as MATE_KIT_INVENTORY_SIGNATURE
   and MATE_KIT_ENTRY_SIGNATURE to the tagged build. No private key enters CI.
3. Assemble the final kit including these signatures. Record exact final kit,
   guide, source, runtime and ZIP digests. Confirm all accountable evidence,
   release notes, required distributions and independent human review.
4. Sign canonical release.json with the same two commands using FILE=release.json.
   Supply its signature as release.sig and verify the complete release directory
   with `python3 -B packaging/release/release.py verify RELEASE_DIR publisher.pem`.
   The separately approved, protected publishing job receives only
   MATE_RELEASE_SIGNATURE. Preserve release.json, release.sig, notes, receipts,
   evidence, source and all exact assets. New bytes require a new version/tag.
5. Rotation requires an old-key-signed transition, independently confirmed new
   fingerprint, tested client trust migration and retained historical verification
   keys. A suspected compromise requires freezing publication and activation,
   independently communicating revocation and affected versions, re-establishing
   trust and testing a clean recovery release. Offline clients cannot learn
   revocation on their own. Do not allow a compromised key to authorize its
   successor by itself.

## Acceptance order

- Before a public RC: approve legal terms and key custody, demonstrate first-user
  verification/enrollment, qualify prepublication clean installation, repair,
  purge and actual Loader write authorization on a separately approved target.
  RC inventory explicitly requires those evidence entries. If the only available
  machine is reserved for post-download testing, resolve the sequencing with a
  separate qualification target or an explicitly approved private rehearsal.
- M17G1: compare the historical inventory, establish a recoverable daily-driver
  backup and obtain explicit destructive-operation authorization. Follow the
  host-specific checklist below.
- M17G: the user independently downloads and installs through Desktop Mode.
  Exercise controller focus, settings CAS, authorized and denied writes,
  reload/Steam restart/desktop transition with stable daemon, physical TV
  actions, input, sleep/resume/wake, reboot, OS update, rollback, removal and
  reinstall. Record hardware, firmware, OS, Loader, source SHA and exact bytes.
  Stable promotion also requires m17g-hardware-acceptance and supported status.
  Preserve the distinction between fixture, VM and real-hardware evidence.

## Historical Steam Machine cleanup boundary

Use the owner's m17c2-audit/steam-machine-cleanup.md and its 97-file manifest.
M17F2 verified all 97 hashes and zero symlinks across eight release directories.
A verified workstation copy of these release files exists under the ignored
build/m17f2/rollback/releases directory. Protect it independently from build
cleanup before use. Active release ends in 537f045a6d058f0ba4a02bccf736eb0f11b6e46e.
Operator-read live policy and backup both hash to
f4b2c006eccdea354df446bb44d66dcec84c8c09f64c1192ed0ee7135bac085c.

1. Refresh current symlink, manifests, account IDs, paired ID, unit state,
   enablement links, keep fragment, udev/D-Bus/polkit, tty/uinput ACLs and wake
   state. Compare the seven unrelated Decky directories against the baseline.
2. Before removal obtain approval to capture the exact protected files enumerated
   in the historical runbook, including both config and installation-identity
   copies, actual integration files, GUI assets, release pointer, ownership,
   modes, ACLs and relevant xattrs into a restricted offline backup. Retain an
   inventory with hashes, numeric UID/GID and symlink targets. Restore into an
   empty disposable root, compare files/metadata and rehearse passive service
   recovery with the previous release. A hash or runtime-only copy cannot
   restore the policy. **Block cleanup until the complete restore is demonstrated.**
3. Review signed historical catalog and read-only cleanup plan. Preserve stock
   cecd, inputattach, Loader, unrelated plugins, /etc/previous, shared directories
   and user exports. Retain the service account unless exclusive creation is
   independently established. Obtain a fresh, specific authorization for removal.
4. Only during M17G1 perform the approved operation. Check the resulting
   ownership inventory and stock device permissions, request physical reconnect
   if needed. Stop on foreign or changed files. For rollback use only verified
   files at their original paths, restore their recorded metadata and prior
   enablement, reload integration and start only the passive main unit after
   approval. Never run the Boot oneshot as a recovery step.
