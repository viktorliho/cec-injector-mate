# SteamOS libCEC dependency decision

Use option A for the headless SteamOS distribution. Retain libCEC
3519af0715e654c43382423d843ad658f2e01cb4 and p8-platform
2748be52ae27e6007ef548b697d4a03ff7de4291. Apply the existing transaction patch
first, then third_party/libcec/steamos-without-adl.patch. The second patch is a
Mate change to GPL-covered libCEC build and USB adapter sources. Its digest is
checked in build-bundle.sh and appears in MANIFEST.txt and producer provenance.

## Why the old library used the headers

Upstream src/libcec/CMakeLists.txt always adds platform/adl/adl-edid.cpp and
lists four ADL headers. USBCECAdapterCommunication.cpp also includes adl-edid.h,
which defines HAVE_ADL_EDID_PARSER. It imports adl_sdk.h for the allocation
callback and ADL interface types. adl_sdk.h includes adl_structures.h, which
includes adl_defines.h for constants and flags. The parser queries AMD display
and EDID data via dynamic lookup of libatiadlxx.so. Thus checking DT_NEEDED
alone misses this dependency.

The old binary linked the parser. Generic libCEC clients can reach it through
CUSBCECAdapterCommunication::GetPhysicalAddress, via auto-detection or
CCECProcessor::GetDeviceInformation. In real_libcec_api.cpp Mate supplies the
physical address and clears bAutodetectAddress. LinuxPhysicalAddressResolver
reads DRM connector EDIDs; observe_physical_address handles invalid, absent and
ambiguous results and the cache has its own validation. USB transport, ACK,
DeviceSession and patched transactions do not use the AMD display API.

The SteamOS-only patch removes the parser source, explicit headers, include
and ADL branch. NVIDIA, DRM and OS fallbacks in libCEC remain. The compiler
runs with the entire upstream ADL directory removed. The source producer
excludes the directory from the pinned upstream archive, and the assembler
rejects reintroduced ADL members. To rebuild from the offered trees follow
the native recipe and apply both patches in order before configuring libCEC.
Working GUI and macOS development recipes keep their existing dependency policy.

## Rights and acceptance

The historical three SDK headers have AMD copyright dating from 2008–2012
and disclaimers; M17F2 could not establish an applicable redistribution grant.
The adjacent adl-edid.cpp/.h wrappers carry Pulse-Eight's libCEC terms. All five
are excluded. This choice requires neither replacement SDK files nor permission
to convey those historical copies. Using modern MIT SDK headers would introduce
a new dependency and layout validation for an unused feature. No modern notice
has been attached to historical content.

Retain the original Apache-2.0 source licensing and review the linked product
under GPLv3 as described in clearance.md. Corresponding source, modification
notices, recipient-controlled installation, frontend LGPL obligations and the
publisher decision on final digests remain clearance items. Check the exported
transaction symbol, recursive ELF closure, archive inventory, physical-address
tests and both independent builds. Physical TV, hotplug, Wake and real SteamOS
parity require M17G. Older F1/F2 binaries and source archives remain uncleared.
