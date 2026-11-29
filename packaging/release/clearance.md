# M17F2 redistribution decision record

**M17F3 update.** The ADL findings below describe M17F2. Option A has since removed these files from the SteamOS candidate. See [the resolution and evidence contract](adl-resolution.md). The overall decision remains open.

**Decision requested from the publisher. Keep license-clearance closed.**
Evaluate GPLv3 conveyance of the linked Linux combination, retaining Apache-2.0
on Mate source. Device is an independently licensed Apache-2.0 project and its
firmware is absent from the kit. This review concerns the actual x86-64 bytes
and sources. A final decision must identify the signed RC digests and reviewer.

| Component and evidence | Finding and disposition |
|---|---|
| Mate daemon and static archives | The controlled compiler link.txt includes project Service, Core, Linux platform, EDID, frontend and adapter archives. Preserve the Apache license, source attribution and changes. ELF version-needs and DT_NEEDED in abi.json identify the resulting binary. No Qt runtime is shipped. |
| libCEC 3519af0715e654c43382423d843ad658f2e01cb4 | LICENSE.md permits GPL version 2 or later and separately offers commercial terms. The linked libcec.so.7 carries the local project transaction ABI. Match third_party/libcec/libcec-7.1.1-project-adapter-v1.patch, SHA-256 2f7eb96e157735be3ea9a64cb933a61ad48e95887cdf5d3a701a98ee73fc4c2f. Preserve Pulse-Eight's copyright and trademark notices. The native runtime carries both upstream LICENSE.md and debian/copyright. |
| p8-platform 2748be52ae27e6007ef548b697d4a03ff7de4291 | Exact libCEC submodule revision. libp8-platform.so.2 is a private DSO. Its LICENSE.md contains the same upgrade clause. Preserve Team XBMC and Pulse-Eight attributions, downstream Debian credits and the Joe O'Leary StdString notice. Windows-specific dlfcn and integer headers can be present in source while excluded from the Linux objects. |
| AMD ADL | Linux compiler dependency files for adl-edid.cpp **and** USBCECAdapterCommunication.cpp reference platform/adl/adl_sdk.h, adl_structures.h and adl_defines.h. The pinned headers carry AMD copyright (2008–2012 across the files) and warranty disclaimers. The exact copies inspected lack an express redistribution grant. AMD's newer public headers carry MIT terms and different year ranges. Establish a grant covering the historical copies, or approve a separately tested dependency/source change. The source offering also conveys these files. |
| Host libraries | The only bundled ELF files are the daemon and the two private DSOs. glibc/loader, libstdc++, libgcc_s, libm, libdrm, libudev and libsystemd come from the host. The Debian ABI report enumerates additional recursive providers. Review normal system-library treatment and GCC Runtime Library Exception eligibility for compiler-generated/inlined code. SteamOS packages themselves are outside the downloadable bundle. |
| Decky JS | Rollup incorporates @decky/api 1.1.3 into dist/index.js. Its published package declares LGPL-2.1 and carries the 2.1 text. F2 includes its exact published TypeScript in corresponding source. Preserve attribution and the ability to rebuild and use a modified library. Assess LGPL §6 for the delivered bundle and document a demonstrated relink/reinstall path. tslib 2.7.0 carries Microsoft's permissive notice in licenses/tslib.txt. React and Decky UI are runtime-provided externals. Node, pnpm and Rollup are build inputs. |
| Decky Python and template | The MIT dbus-next 0.2.3 wheel is hash-checked (58948f9aff9db08316734c0be2a120f6dc502124d9642f55e90ac82ffb16a18b). The ZIP contains Python source with deferred XML imports, the local shim and Tony Crisci's MIT text. The original wheel is a build input. Keep its copyright and permission notice. Preserve the template's BSD-3-Clause notice and disclaimer, including both attribution lines. |
| Native materials | The runtime licenses directory contains Mate-LICENSE, THIRD_PARTY.md, GPL-2, GPL-3, libCEC-LICENSE, libCEC-copyright, p8-LICENSE and p8-copyright. The kit also contains LICENSE, THIRD_PARTY.md and exact corresponding-source archive. Native build and install scripts, patch, version pins, upstream trees and frontend recipe/lockfile are present. |

## Approval checklist

- [x] Distinguish original source licensing from the proposed terms on the combination.
- [x] Inspect pinned upstream terms, actual linked objects, headers, shipped texts and frontend dependency notices.
- [x] Identify the dated project changes and include Decky API preferred source in subsequent source archives.
- [x] Exclude historical AMD material from SteamOS compiled use and corresponding source. Review remaining ancillary material for the final offering.
- [ ] Demonstrate recipient rebuild/relink from the offered materials. The official recipes currently check Git revisions/clean trees; a bare extraction is insufficient for those exact commands. Use the documented pinned checkouts for reference builds. Verify a modified build and installation under a recipient-controlled key on a disposable system.
- [ ] Decide applicability of GPLv3 §§4–6, including Installation Information for any User Product transaction, continued equivalent source access and prominent notices/date on modified works. Review the LGPL frontend obligation separately.
- [ ] Record authorized terms for the linked binary in distribution notices after the decision. Archive immutable matching source with every binary offering and record clearance for its exact digests.

The recommendation is to pursue the GPLv3 route and withhold public binary
distribution pending these decisions. Alternatives are a reviewed dependency
change, independently obtained rights, or deferring the binary offering. No
commercial rights are presumed. The Apache Software Foundation explains the
one-way compatibility with GPLv3. [ASF compatibility](https://www.apache.org/licenses/GPL-compatibility.html).
[GPLv3](https://www.gnu.org/licenses/gpl-3.0.html). [LGPL 2.1](https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html).
[AMD's later header](https://github.com/GPUOpen-LibrariesAndSDKs/display-library/blob/master/include/adl_structures.h).
