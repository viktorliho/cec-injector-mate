# Owner decision record for the first SteamOS RC

**Disposition: pending exact RC artifacts and explicit owner approval.** The owner accepted the SteamOS ADL exclusion and the isolated recipient modification, relink and installation results as engineering evidence. The selected model retains Apache-2.0 on original Mate sources and evaluates the linked Linux distribution under GPLv3. Third-party terms continue to apply. Device remains independently licensed and its firmware is outside this offering.

## Exact reviewed engineering artifacts

Source revision: `3cfed92a91bcf4f66dd95b67adaf33d4cb0b939b`. The table identifies the CI development offering. Its tag is null and its installer is unsigned. The local disposable-key rehearsal also produced a different installer, 2,347,160 bytes, SHA-256 `5fd335b91eec9d00d9dc960826769cac43330002d92f3bf3a2713b7dd3972bb4`. [Producer run](https://github.com/viktorliho/cec-injector-mate/actions/runs/46296945488).

| Role | Exact filename | Bytes | SHA-256 |
|---|---|---:|---|
| source | `cec-injector-mate-0.1.0-dev+g3cfed92a91bcf4f66dd95b67adaf33d4cb0b939b-source.tar.zst` | 1758553 | `6e39ab9fa9d19ce6eb415dd8f29bbc87e40ff6f886ee5ef4823ec865c965d528` |
| runtime | `cec-injector-mate-0.1.0-dev+g3cfed92a91bcf4f66dd95b67adaf33d4cb0b939b-steamos-x86_64.tar.zst` | 499935 | `74b07ef9ae809855c606c2e928b3af5478e639e748368c8761998e61b8d18aac` |
| decky | `cec-injector-mate-decky-0.1.0-dev+g3cfed92a91bcf4f66dd95b67adaf33d4cb0b939b.zip` | 298427 | `988874559cb2cf3625d512d3d160ee782e454ef78052ef45ac28ec5c2a04c56f` |
| guide | `cec-injector-mate-0.1.0-dev+g3cfed92a91bcf4f66dd95b67adaf33d4cb0b939b-steamos-guide.md` | 13102 | `6ee8dd6e3f363c9bb5df66b82850cf65f1d3f0ef6be11f1bac5e61edad92a9cc` |
| installer | `cec-injector-mate-installer-0.1.0-dev+g3cfed92a91bcf4f66dd95b67adaf33d4cb0b939b-steamos-x86_64.tar.zst` | 2346862 | `c83a75d51ccbf7c1c956c72a2bfb9285db1065537953e84f574870b8de079ebd` |

All four downloaded Actions ZIPs matched their GitHub SHA-256 digests. Embedded runtime, source, frontend and guide bytes matched the separate producer files. An independent local rebuild matched the five CI assets byte for byte using the controlled builder with working directory `/`. Running the build from `/mate` previously changed the Git description in libCEC build information, the library hash and the enclosing archives. Keep the working directory fixed during RC reproduction and compare final bytes before signing.

## Final decision for the exact offering

For M17F5 and subsequent SteamOS releases also attach the filename, size and SHA-256 of Install-Mate.desktop. Match this sixth file to the private installation, evidence artifact map and signed auxiliary digest.

Keep the completed record outside the tagged source and archives it identifies. Archive it with the release review. This avoids making the approval change the bytes being approved.

| Required entry | RC disposition |
|---|---|
| Product tag, resolved source commit, distribution, workflow URL and immutable run attempt | Await authorized candidate |
| Exact filenames, sizes and SHA-256 for runtime, corresponding source, Decky ZIP, guide and installer with final inner signatures | Await final bytes. Attach producer records, recompute all five hashes and compare the embedded members byte for byte. |
| Terms and materials | Inspect the final notices, actual linked ELF closure, source archive, dated patches, licenses, build and installation instructions against the [component review](clearance.md). Retain the independently rebuildable sources alongside binaries with equivalent access. |
| Owner judgments | Record GPLv3 choice for the combination, treatment of host system libraries and the GCC runtime exception, and applicability of GPLv3 §6 Installation Information to the actual transaction. Reassess if supplying hardware with the software. Confirm LGPL-2.1 §6 relinking, modification and reverse-engineering rights for debugging the modified library. Record any conditions or required notice edits before freezing bytes. |
| Technical attachments | Retain the exact libCEC and p8-platform pins, both patch digests, ADL absence, wheel/lock identities, copyright texts, and recipient-controlled build/reinstall results. [Recipient instructions](recipient-build.md) |
| Decision and evidence reference | Owner name, UTC date, explicit approve/defer/reject, conditions, immutable record identifier and attachment digest. **No approval recorded.** |

Recommended decision text after review: “I approve GPLv3 conveyance of the linked SteamOS binary distribution for the attached exact artifacts including the standalone desktop installer of [tag] at [SHA], subject to [conditions]. The attached findings record the applicable source, installation and relinking obligations.” A changed asset, source revision, notice or unresolved condition reopens review. Only then may the accountable operator record a successful license-clearance check for that artifact map. The final outer release signature follows evidence assembly.
