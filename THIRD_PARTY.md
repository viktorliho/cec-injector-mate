# Third-party policy

This repository must record the origin, version or revision, license, local
changes, and redistribution obligations of third-party material it contains or
distributes.

Third-party notices and license texts must accompany the relevant source or
distribution artifacts. Project-owned changes must not obscure upstream
provenance, and generated or vendored dependencies must not be added merely for
developer convenience.

## libCEC

The optional production DeviceSession adapter targets Pulse-Eight libCEC
7.1.1, upstream commit `3519af0715e654c43382423d843ad658f2e01cb4`, with the
project transaction ABI patch recorded under `third_party/libcec/`. libCEC is
GPL-2.0-or-later; linking and redistribution must satisfy its license and
retain the upstream notices. The dependency is external and is not downloaded
or vendored by the ordinary build.

The patch is project-owned integration work derived from and applicable to
libCEC. Its presence does not relicense libCEC or the resulting linked work
under the repository's Apache-2.0 license.

## SteamOS headless development payload

The runtime also bundles p8-platform at
`2748be52ae27e6007ef548b697d4a03ff7de4291`. Both Pulse-Eight checkouts
declare GPL-2.0-or-later with a commercial licensing alternative. See their
upstream LICENSE.md files and debian/copyright for individual attributions.
The builder copies those notices into licenses/ and prepares corresponding
source for the shipped Mate, libCEC and p8-platform revisions. Public
redistribution of the linked combination requires separate licensing review.

### Release clearance for the Linux binary

The selected route for review is GPLv3 for the linked binary combination,
retaining Apache-2.0 on Mate-owned source and its installation/build scripts.
Both pinned upstream LICENSE.md files offer GPL version 2 or later, or a
separately negotiated commercial license. libCEC exports the patched
transaction ABI and dynamically depends on p8-platform. These are the only
private DSOs in the M17B1 closure. The Debian loader and system libraries are
resolved from the host. See the archived upstream debian/copyright files for
additional notices (including StdString and Windows-specific material).
Review any per-file license exceptions in the actual linked objects.

Apache-2.0 permits inclusion in a GPLv3 combination according to the
[ASF compatibility analysis](https://www.apache.org/licenses/GPL-compatibility.html).
GPLv2-only distribution would raise an incompatibility. Availability of the
GPLv3 option is a viable basis for review, not a grant of commercial rights
or final clearance. Before an RC, review GPLv3 §§4–6 for the actual offering:
retain notices and license texts, identify modified libCEC source and dates,
provide equivalent access to matching complete source (Mate, both dependencies,
patch, build/control and installation scripts), and assess installation
information for any distribution with a User Product. Verify a recipient can
rebuild and install modified code. Check the final kit and future frontend
dependencies when they exist. Record the reviewed exact digest set, reviewer
and decision as license-clearance evidence. Other alternatives are negotiated
rights from the necessary holders or postponing public binaries. No source
relicensing or public clearance is implied by the corresponding-source archive.

## Decky distribution

The optional SteamOS frontend embeds @decky/api (the package includes the GNU LGPL 2.1 text), includes the
upstream template notice and ships the pure Python dbus-next client (MIT).
The package recipe records the wheel digest and stages the license texts
inside the ZIP. It defers optional XML imports for the Loader interpreter.
React and Decky UI are provided by Steam and Loader. Frontend build tools
and node_modules are excluded. See the [Decky recipe](applications/decky/README.md).

The source archive now carries the exact published TypeScript sources, metadata
and LGPL 2.1 text of @decky/api 1.1.3 in third_party/decky-api-1.1.3. The plugin
producer compares them with its locked npm dependency. The unmodified upstream
library is compiled into the frontend bundle. See the release clearance memo
and the recipient build instructions in packaging/release/recipient-build.md for the modified-library rebuild and installation procedure.

Mate's libCEC patch is maintained by Viktor Liho. Its recorded changes on
2026-08-08, 2026-08-21 and 2026-08-22 introduce the transaction interface,
address Philips ActiveSource teardown and limit the OSD name length. The
upstream source and patch are separate files in the source archive. The SteamOS headless build applies the additional steamos-without-adl.patch and excludes the entire historical ADL directory from the compiler inputs and corresponding source. See [the SteamOS dependency decision](packaging/release/adl-resolution.md). Other libCEC build profiles require independent clearance.
