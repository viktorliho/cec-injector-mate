# First-release trust and operator authorization

**Decision adopted:** offline Ed25519 with encrypted custody and verified recovery. Production key creation, channel enrollment, GitHub configuration, signing a candidate and publication each await owner authorization. The signing secret and its passphrase stay off GitHub.

## How a Desktop Mode user obtains trusted values

| Route | Operation and authentication |
|---|---|
| Primary, proposed | Use an owner-operated HTTPS release-trust page. Give its exact canonical address to customers on a physical card included with the Injector or through an already authenticated owner contact. Host, DNS, registrar, deploy credentials and account recovery must be independent of GitHub. Use owner-controlled MFA and separate recovery credentials. The owner compares the rendered values with the offline ceremony record from a separate device before announcing availability. |
| Backup, proposed | Hand over a dated printed record or QR in person, or send its text via an existing end-to-end encrypted contact whose identity was previously verified out of band. The recipient knows the owner or validates the contact independently. A new account, unsolicited message, GitHub profile link or mirrored release attachment cannot establish that identity. |
| Owner action before RC | Name and approve the actual domain, recovery custodians and backup contact procedure; test delivery to a clean desktop. No owner domain, verified contact or published production value is asserted here. If neither route can be authenticated, postpone installation. |

The primary page is a trust anchor. Compromise of that page before first enrollment could substitute both values for a new user. For the first RC acceptance, compare both complete values with the backup record before installation. If no independent domain is operational yet, the owner can deliver the pair directly for a limited in-person rehearsal; broad public onboarding remains pending.

Both routes carry the same release tag, source SHA, exact archive and verifier names, full SHA-256 of the verifier and full SHA-256 of the Ed25519 DER public key, issue date and current/revoked status. The trust page can offer copyable commands. A QR must present the values or the already authenticated address; it must never execute commands. GitHub HTTPS supplies the download. Separate credentials and prior knowledge of the owner's endpoint establish the independent check.

1. In Desktop Mode download the announced installer archive, release.json, release.sig, publisher.pem and verify-first-install.py. Keep them in one directory. Leave the archive unopened.
2. Get the two 64-digit values from the primary or verified backup route. Compare the announced release, archive name and current status. On conflicting or stale records, stop and confirm with the owner through the other route.
3. From that directory use the commands below, substituting the independently authenticated values and exact filename. Run the second command only after the first prints `verify-first-install.py: OK`.

```sh
printf '%s  verify-first-install.py\n' 'VERIFIER_SHA256' | sha256sum --check --strict -
/usr/bin/python3 -I ./verify-first-install.py --key ./publisher.pem \
  --fingerprint 'PUBLISHER_DER_SHA256' --install './EXACT_ARCHIVE_FILENAME'
```

The verifier checks the key, signed metadata, release identity, archive bytes, inner inventory and installer signature before asking consent. The user reviews the displayed version and installation plan before authorizing changes. Omitting --install performs only verification. Never select development mode for a public RC.

**Rotation:** authenticate the new key and effective release using an old-key-signed transition plus fresh independent confirmation. Publish new verifier bytes and digest, retain historical public keys and test enrollment migration before switching. The current installer rejects conflicting anchors. **Compromise:** freeze publication, identify affected releases and dates, revoke through the unaffected independent channel and confirm through known owner contact. Re-establish credentials and independently re-enroll trust before resuming. A compromised key/channel cannot vouch for its successor. Offline clients need a fresh trusted status before installing a new release.

## Offline commands after explicit ceremony approval

Use a trusted offline machine, Bash, OpenSSL 3 and a new working directory on encrypted storage. Set BACKUP_A and BACKUP_B to two distinct already mounted encrypted offline media under the approved custody policy. Supply passphrases only via the local terminal. Keep passphrase recovery separately from the media.

```sh
set -eu -o pipefail
umask 077
mkdir mate-publisher-ceremony
cd mate-publisher-ceremony
openssl genpkey -algorithm ED25519 -aes-256-cbc -out private.pem
openssl pkey -in private.pem -pubout -out publisher.pem
openssl pkey -pubin -in publisher.pem -outform DER | sha256sum
for medium in "$BACKUP_A" "$BACKUP_B"; do
  mountpoint -q "$medium"
  mkdir "$medium/mate-publisher"
  install -m 600 private.pem "$medium/mate-publisher/private.pem"
  sync
done
```

On a second trusted offline machine, in a fresh private directory, take the original public PEM and fingerprint via the ceremony record. Repeat this recovery drill separately for each medium:

```sh
set -eu -o pipefail
umask 077
openssl pkey -in "$BACKUP/mate-publisher/private.pem" -pubout -out recovered.pem
cmp publisher.pem recovered.pem
openssl pkey -pubin -in recovered.pem -outform DER | sha256sum
openssl rand -out challenge.bin 32
openssl pkeyutl -sign -rawin -inkey "$BACKUP/mate-publisher/private.pem" -in challenge.bin -out challenge.sig
openssl pkeyutl -verify -rawin -pubin -inkey publisher.pem -in challenge.bin -sigfile challenge.sig
```

Expect identical fingerprints and `Signature Verified Successfully`. Record only the public fingerprint, date, successful recovery and custodians. After separate approval, add only publisher.pem at packaging/release/trust/publisher.pem, set PUBLISHER_FINGERPRINT in the verifier to the reviewed DER hash, and compute `sha256sum packaging/steamos/installer/verify-first-install.py` on the final checkout. Deliver the resulting digest independently. Tagging, signing files and configuring GitHub require separate authorization. Exact signature commands and protected variable names are in the [release preflight](rc-preflight.md).
