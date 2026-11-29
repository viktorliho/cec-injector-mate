# Single-maintainer signing

Use GitHub Releases as the first-install trust source and one Ed25519 key for
the existing root-side installer, subsequent installs and release manifest.
GitHub Actions checks the tagged commit and reproducibility, verifies exact
signatures, uploads the complete draft and compares downloaded bytes before
publication. Those checks alone cannot authenticate an offline payload against
an already enrolled system key.

After explicit owner approval, create the encrypted key on the maintainer's
trusted workstation, in a new private directory on encrypted storage:

```sh
umask 077
mkdir mate-signing && cd mate-signing
openssl genpkey -algorithm ED25519 -aes-256-cbc -out private.pem
openssl pkey -in private.pem -pubout -out publisher.pem
```

Keep an encrypted backup separately. Verify recovery by using its PEM to sign
a fresh challenge and verifying with publisher.pem. Keep the private key and
passphrase off GitHub. Commit only the approved public PEM at
packaging/release/trust/publisher.pem before freezing the candidate. The
launcher embeds that key. No separate website, ordinary-user fingerprint
entry or CI signing secrets are needed.

Use the [operator checklist](first-rc-checklist.md) to sign the exact kit and
manifest locally. CI receives only public detached signatures for that dispatch.
Keep the protected publication environment and limit tag and release writes.
On compromise halt publication, identify affected versions, revoke and
communicate recovery through a known maintainer contact. Existing installations
reject a different enrolled key. Rotation needs explicit verified re-enrollment
and testing before distribution; keep old public keys for historical validation.
