# First SteamOS candidate

1. Approve one publisher key, commit the public PEM, review release notices and freeze the intended RC version and source. A local candidate tag requires separate owner authorization. Build the headless/source and Decky components at that exact tag using the controlled CI recipes. Leave development builds untagged.
2. Prepare a **private qualification installer** on the maintainer's workstation before release assembly or public upload. From the clean tagged checkout run the command below with a fresh output directory. Inspect the receipts, source, expected entry point and candidate version before signing. Keep the six file digests (five component records plus Install-Mate.desktop), signatures, tagged SHA and installer bytes. Repeat the build or regenerate with the detached signatures and compare.
3. Complete the [exact-artifact license decision](owner-clearance.md). Retain Apache-2.0 on original source, evaluate the combined binary under GPLv3, preserve ADL exclusion, notices, corresponding source and recipient-controlled installation. Obtain explicit owner clearance for public conveyance of these exact bytes.
4. Verify the old daily driver's backup off-host. Restore the protected settings, pairing, integration and recorded metadata into a disposable root and compare. Refresh the eight-release/97-file inventory. Obtain specific owner approval before historical adoption, purge and reboot. Confirm absence and preservation of unrelated plugins and Valve integration. [Host runbook](rc-preflight.md)
5. Transfer the exact private launcher locally. The owner opens it manually in Desktop Mode, accepts the plan and verifies the paired daemon and Decky UI. Record clean installation, repair and purge, matched inventory, real unprivileged Decky authorization and same-UID denial. For private-steamos-qualification record manual Desktop installation, Gaming Mode status/settings, remote input, one confirmed TV action and suspend/resume/Wake results on the paired hardware under separate authorization. Reinstall as needed for acceptance. Record failures; a rebuilt candidate needs fresh evidence for changed bytes.
6. Public RC requires successful CI, clean-install/repair/purge, component inventory, license clearance and real Decky authorization on these bytes. Publish only after private qualification. No public download is needed to create or run the private installer. After publication smoke-test the actual download. Stable v0.1.0 additionally requires supported status and the full M17G hardware matrix, including atomic OS update, suspend/resume, physical wake, rollback and clean reinstall. Bind evidence to the stable build's exact source and assets.

## Maintainer commands

```sh
python3 -B packaging/release/kit.py "$NATIVE_COMPONENTS" "$DECKY_COMPONENTS" "$OUT" \
  --tag "$TAG" --sign-with "$PRIVATE_KEY" --trusted-key packaging/release/trust/publisher.pem
```

OUT contains Install-Mate.desktop and the matching signed archive and guide.
Signatures are deterministic for identical bytes and key. Use the archive's
CEC Injector Mate/kit.json.sig and mate-install.py.sig as base64 values for the
workflow_dispatch signatures_json fields inventory and entry. Build on the
qualified tag. Supply editorial_json and evidence_json with references and the
six exact digests, then dispatch with publish=false. Compare the resulting
release.json, release notes, digests and launcher with the qualification set.
Only after approval sign the final canonical manifest:

```sh
openssl pkeyutl -sign -rawin -inkey "$PRIVATE_KEY" -in release.json -out release.sig
openssl pkeyutl -verify -rawin -pubin -inkey publisher.pem -in release.json -sigfile release.sig
openssl base64 -A -in release.sig
```

Add the last output as signatures_json.release and dispatch on the same tag
with publish=true and the same reviewed inputs. The protected job validates
the signature against the approved public key. Ordinary CI and tag creation
cannot publish a release.
