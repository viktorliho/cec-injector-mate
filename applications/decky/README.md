# SteamOS Decky frontend

Development candidate for the unified Mate SteamOS distribution. The Quick
Access panel opens on Status. Settings edits a temporary policy draft,
Diagnostics provides confirmed manual actions and a local report, and About
lists component versions and the official repository. The daemon owns
configuration, CEC policy and DeviceSession.
Desktop Mode, plugin unload and Steam frontend restarts require no daemon action.

## Build and test

From a clean Mate checkout, with Node 24.11.1 and its Corepack on PATH:

```sh
python3 -B applications/decky/package_plugin.py build/decky/components
python3 -m zipfile -e build/decky/components/*.zip build/decky/unpacked
cd applications/decky
PYTHONPATH="$PWD/../../build/decky/unpacked/cec-injector-mate/py_modules:$PWD" \
  dbus-run-session -- python3 -B -m unittest discover -s tests -v
corepack pnpm test
```

The recipe runs pnpm 9.15.9 with a frozen lockfile, type-checks and builds
with Rollup. React is supplied by Steam at runtime. The stamped package.json,
product.json, UI version and component receipt derive from the common Mate
identity. Pass --tag only for a verified product tag. The ZIP has a single
cec-injector-mate directory. The assembler collects its ZIP/receipt pair
through product-input-decky; integrated installer, guide, signatures and
acceptance evidence have their own gates. The headless build has no Node step.

Upstream references verified at implementation:

- [Template b75c4e9](https://github.com/SteamDeckHomebrew/decky-plugin-template/tree/b75c4e98065dd05e8edf29b38c5b8766bdf1687d)
- [Loader a1bb3f7](https://github.com/SteamDeckHomebrew/decky-loader/tree/a1bb3f74d3eb6e3612c6ba3cbfffc2c59980ead0)
- [Wiki 1d71594](https://github.com/SteamDeckHomebrew/wiki/tree/1d715942775afb4bbcdd49515c553447c19684e6)

## Runtime contract

Loader API v1 instantiates main.Plugin and adds py_modules to the worker
import path. The inspected installed Loader archive contains embedded Python
3.14 without dbus_next in its frozen module inventory. The recipe verifies
the MIT-licensed dbus-next 0.2.3 wheel by SHA-256, stages Python modules and
includes its license. The frozen module table also lacks xml.etree.ElementTree.
Five eager XML imports in dbus-next are deferred during packaging. Mate uses
fixed typed messages and never needs the optional XML proxy API. End users
install no Python modules. The ZIP contains the Decky API and template notices.

Read methods expose status, version, capabilities and configuration. Opening
Settings calls read_settings for an authoritative revision. apply_settings accepts
an owner context, a decimal uint64 revision string and exactly seven booleans plus
the steamos-parity profile. A conflict displays current and draft values. Explicit
reapply merges only dirty fields into the freshly read complete map. Leaving
Settings discards the temporary draft. USB wake policy takes effect only with
supported, authorized hardware.

request_action accepts the current owner context and one of the three Mate1
action names. TV standby requires a second controller activation. The worker
allows one in-flight request, buffers up to 16 early completion IDs and matches
owner, action and signed 64-bit ID. A ten-second completion timeout, lost owner
or unload yields an unknown outcome. The client never replays a command.

export_diagnostics accepts no arguments. It saves a fixed JSON report (at most
4 KiB, mode 0600) in the desktop user's Documents directory on explicit request.
Move the previous report before exporting again. No serial, paths, logs, policy
values or pairing identity are exported. The existing Linux diagnostics.sh
collects privileged host data and remains a separate Desktop Mode tool.

The client installs match rules before initial snapshots, resolves the unique
owner and directs all four reads there. It checks types, build identity,
API major 1/minor >= 1, schema 1 and features. Missing handshake or a legacy
bus policy denying it shows incompatibility. Owner changes cancel pending
reads and invalidate snapshots. Status/configuration signals coalesce into
one refresh slot. A single publisher coalesces UI events. Transport failures
get three bounded connection attempts per start; manual Refresh can restart
an exhausted worker. Unload cancels tasks, removes the handler and disconnects
the private client connection, which releases its bus match rules.

The worker must have nonzero EUID. No Loader flags or supplementary wheel group
are needed for reads. The M17D1.1 mutation grant authenticates a Loader process
through broker credentials and ProcessFD. Its trust boundary includes eligible
workers in that unit. Positive and negative writes from real SteamOS processes,
controller focus on hardware and physical CEC results await separate approval.
Product assembly requires decky-live-authorization evidence. See the [Mate1 contract](../frontend-linux/README.md).
