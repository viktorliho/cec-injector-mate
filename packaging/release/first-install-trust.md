# First-install trust decision

Select stock verification commands plus a small independently authenticated
Python verifier. HTTPS authenticates the connection to the hosting service.
An adjacent SHA256SUMS detects corruption but can be replaced with the archive.
SteamOS executes a Desktop entry's Exec field. A signature file beside the entry
has no demonstrated stock KDE enforcement. In the F1 path the downloaded
mate-install.py already executed in the desktop session before elevation; the
embedded elevation routine could not establish initial trust in that code.

The trusted starting inputs are stock sha256sum, Python 3.9+, OpenSSL 3+
with Ed25519 verification, zstd and, for installation, sudo. The release
operator must publish a specific verifier digest and DER public-key fingerprint
through an independently authenticated channel (for example an in-person
handoff). Repeating values obtained only from the GitHub release is insufficient.

A short stock OpenSSL command can authenticate release.json but leaves the
user to select and match records and safely import the kit. An independently
delivered verifier automates those steps. A self-authenticating downloaded
launcher cannot be the trust root. The proposed production verifier also pins
the separately approved publisher fingerprint. Currently that pin is empty:
only development validation is enabled.

## Desktop procedure after publisher approval

Obtain verify-first-install.py, publisher.pem, release.json, release.sig and
the single integrated installer archive. In a directory containing those files
use the independently obtained verifier SHA-256 and key fingerprint. Replace
the uppercase values with the 64 lowercase hex digits from that channel.
Use the exact announced archive filename in the last command.

```sh
printf '%s  verify-first-install.py\n' 'VERIFIER_SHA256' | sha256sum --check --strict -
```

Stop unless the local checker prints `verify-first-install.py: OK`. Do not
execute any file extracted from the download. Then run:

```sh
/usr/bin/python3 -I ./verify-first-install.py --key ./publisher.pem \
  --fingerprint 'KEY_DER_SHA256' --install ./EXACT_INSTALLER_FILENAME
```

Without --install the verifier checks and exits. It snapshots key and metadata,
checks the Ed25519 DER fingerprint, verifies canonical signed release metadata,
the exact signed archive and its flat member inventory, the signed inner
inventory, component identities/bytes and the installer entry signature.
Private staging isolates verified bytes from later substitutions in Downloads.
Only then does --install ask consent, enroll the normalized public PEM via a
fixed privileged operation, and open the authenticated installer as the desktop
user. A different existing key is never replaced. The wizard independently
rechecks the entry across sudo and validates the kit again under root. Expect
an OS authorization prompt; sudo credential caching may cover the second
operation. Rerun the verifier against the saved archive for maintenance.

In disposable development environments add --development and supply a disposable
public key and its independently recorded fingerprint. This selects the separate
development anchor and requires a development version. An ordinary user should
never enable that mode to accept a purported public release.

## Publisher decisions before RC

Approve the independent channels, custody, backup and revocation procedure in
rc-preflight.md. Only then add the reviewed fingerprint via source review,
publish the exact verifier digest out of band and test the complete Desktop
flow on a clean SteamOS system. Bootstrap verification does not attest hardware
acceptance or confer license clearance. No private key belongs in the verifier,
repository or ordinary CI.
