# Unified Mate release contract (schema 1)

Mate has one public version and one release per tag. The root VERSION file is the authoritative intended stable or RC SemVer. Write 0.1.0-rc.1 in the candidate commit; its tag must be v0.1.0-rc.1 and resolve to that exact commit. Stable drops the RC suffix in a separate reviewed commit. An untagged build always reports BASE-dev+gFULLSHA, even on a commit that also has a tag. identity.py writes product, version, tag (null for development), channel and full source_sha as JSON. The same identity goes into the headless manifest and component receipts. The Linux daemon compiles the same identity into GetVersionInfo. Decky and installer consumers must use this contract. Git source archives embed the originating SHA for development builds. Tagged builds require a checkout with the verified tag. Device protocol and config schema have independent version numbers.

## Build and assemble

Follow the headless [build recipe](../linux/debian12/README.md) from a clean checkout. The headless Dockerfile uses the digest-pinned amd64 Debian image plus snapshot.sources. Apt verifies Debian archive signatures; snapshot.sha256 checks the three exact signed InRelease files, which authenticate package indexes and package digests. Expiration checks are disabled only for these historical snapshots. The build compares the complete installed dpkg name/version list against headless-packages.lock. This pins GCC, CMake, binutils, patchelf, zstd and their dependencies along with both source pins and the checked patch. The GUI recipe keeps its existing package source. Refresh the image/snapshot, all index hashes and package lock together and repeat the clean builds on review. The B1 GitHub and CachyOS DSOs embedded different kernel releases. The headless libCEC configuration now disables its optional uname build stamp. Compare other environments separately before making a cross-environment claim.

The build writes components/ with versioned runtime and corresponding-source archives and adjacent NAME.record.json files. Use MATE_RELEASE_TAG only when the tag actually exists at HEAD. With no tags required for development:

```sh
python3 -B packaging/release/identity.py
python3 -B -m unittest discover -s packaging/release/tests -v
python3 -B packaging/release/release.py assemble build/headless/components build/dry-release --first-release
```

The last command is a completeness check. A headless-only directory fails on the absent frontend and installer components. A complete component directory still requires reviewed evidence and editorial input. It writes output atomically only after validation. A complete test assembly uses synthetic inputs in a temporary directory. Fixtures never feed a publication job. --first-release is for an empty stable release history. The workflow checks the GitHub API; later releases download and verify the latest stable release using pre-established trust and supply --previous and --trusted-key. Removing or demoting a previously supported distribution blocks assembly. A retirement needs a reviewed product-policy change.

## Inventory, metadata and promotion

distributions.json declares each distribution ID, platform, architecture, type, support status, required component names, primary download, guide, requirements, compatibility, required CI jobs, acceptance checks and additional stable gates. Stable selects all supported rows and requires at least one. RC/development also includes candidates. SteamOS x86-64 with Decky is the sole candidate. Generic Linux, macOS and Windows join in that order after qualification; development jobs stay independent. No platform or frontend tag namespace is needed.

The tagged release workflow calls CI on the same revision and imports that run's headless output. Same-run producer jobs upload flat product-input-* artifacts for Decky, the integrated kit and its guide. A manual dispatch accepts reviewed evidence_json and editorial_json for the exact candidate bytes. Duplicate filenames fail collection. Each component's record binds the exact product identity, distribution, role, relative filename, size, SHA-256 and producer provenance (recipe and input identities). Include CI evidence links in the evidence record. Producers must inspect embedded identities and the installer's nested payloads before attesting; the assembler independently recomputes every file digest. Use build/first/components to inspect a real runtime receipt.

evidence.json maps distribution ID to source_sha, artifacts (exact filename-to-digest map) and checks (required identifier to status and reference). Each success reference must come from its accountable producer or reviewed hardware/licensing assessment. Human reviewers inspect references before signing. editorial.json supplies nonempty Highlights, Known limitations, Update and rollback, and Uninstall text. The guide component contains end-user installation/removal instructions and is mandatory. Each Downloads section identifies the integrated installer, requirements, guide and maintenance assets. RC acceptance distinguishes prepublication clean-install qualification from the later end-user Gaming Mode acceptance required for stable.

**release.json v1** contains schema=1, the five product identity fields, selected distributions (complete inventory rows), artifacts (validated build records sorted by filename), evidence, and auxiliary (digests of SHA256SUMS and release-notes.md). Serialize with Python json.dumps(sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False) plus one LF, ASCII bytes. Inputs use strings and integers; duplicate JSON keys are rejected. The detached release.sig authenticates those exact bytes. Only listed files may be present at final verification.

workflow_dispatch defaults to dry-run. A complete run uploads the unsigned assembly for review. Tag pushes and explicitly requested dispatches on a tag can enter the protected publication environment only after assembly. Review exact bytes before authorizing the offline signature for that run. The publish job verifies the trusted public key, signature, identity, checksums and asset set, uploads a draft, compares downloaded draft bytes, then publishes it. An incomplete draft is left private for operator inspection. The frontend, installer and guide have producers. Public releases still require verified acceptance evidence, licensing approval and production trust. No keys or credentials are provisioned by the workflow.

## Publisher authentication

Use detached Ed25519 signatures with OpenSSL 3 pkeyutl -rawin. OpenSSL supplies an offline verifier on multiple platforms. Confirm the exact executable/version and Ed25519 capability on SteamOS before qualifying the installer. GPG supports offline verification but needs a keyring policy. Sigstore keyless offers CI identity and transparency, with extra identity, time and verification-bundle dependencies. Independent offline publisher custody suits the initial installer.

Verify a downloaded release with an independently authenticated public key: python3 -B packaging/release/release.py verify RELEASE_DIR TRUSTED_PUBLIC.pem. Signatures protect publisher identity. Payload inventories detect corruption. A signed old release is still old: future updating must enforce downgrade/revocation policy and distinguish deliberate offline rollback.

**Approval boundary.** No official signing key exists in this implementation. For approval only: designate an offline custodian and recovery custodian; on their offline machine use umask 077 and openssl genpkey -algorithm ED25519 -aes-256-cbc -out mate-release-private.pem, export with openssl pkey -in mate-release-private.pem -pubout -out publisher.pem, and record the DER public-key SHA-256 via openssl pkey -pubin -in publisher.pem -outform DER | sha256sum. Make an encrypted offline backup, verify recovery, independently publish the fingerprint, and review the public PEM into packaging/release/trust/publisher.pem. Configure protected tags and the mate-production-release environment with required reviewers before activation. Keep private keys off GitHub. After review, the offline signer signs release.json using openssl pkeyutl -sign -rawin -inkey mate-release-private.pem -in release.json -out release.sig. Only the base64 detached signature goes in the protected environment variable MATE_RELEASE_SIGNATURE. Independent installers must pin a verified public key through first-install trust. Planned rotation requires old-key authorization plus an independently confirmed new fingerprint. Compromise requires independent revocation/re-bootstrap, halting publication and identifying affected releases; an offline client cannot discover fresh revocations until its trusted policy is refreshed. Retain old verified release data for rollback. Before rotation, extend the single-key verifier to select trusted historical keys for previous-stable validation.

## Integrated SteamOS producer

From the clean product checkout run
`python3 -B packaging/release/kit.py NATIVE_COMPONENTS DECKY_COMPONENTS OUTPUT`.
For a tag pass the same `--tag` used by both producers. The CI job
`installer-integration` compares two assemblies, extracts a kit, exercises
maintenance in isolated roots and runs the offline smoke fixture. Its
`product-input-integrated` artifact supplies both installer and guide records.

For offline signing extract the unsigned candidate in a private workspace.
Review the canonical kit.json and exact mate-install.py. Sign each file using
the approved Ed25519 publisher procedure and use the suffix `.sig` for each
detached signature. Re-run the producer with `--signatures DIRECTORY` and
`--trusted-key PUBLIC.pem` to embed the verified signatures. The outer M17B2
release signature binds the resulting final archive digest. This order avoids
self-referential hashes. The development key is independent of production
trust and stays outside artifacts. Unsigned review artifacts are ineligible for
promotion. Hardware qualification, live authorization and license clearance
still require independently reviewed evidence.

The signed inventory names the exact runtime, corresponding source and Decky
bytes and records their producer identities, the Mate1 compatibility contract,
launcher, guide and notices. The installer receipt identifies the installer
by signed inventory digest and entry-point digest. The extracted kit belongs
to the person who downloaded it. Removal leaves that download under their control.

See [redistribution clearance](clearance.md) and the [RC signing and M17G1 preflight](rc-preflight.md).

For the first SteamOS RC, follow the [owner approval checklist](first-rc-checklist.md), [exact-artifact license record](owner-clearance.md) and [publisher custody and independent trust procedure](owner-trust.md).
