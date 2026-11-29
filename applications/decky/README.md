# SteamOS Decky frontend

Development candidate for the unified Mate SteamOS distribution. The Quick
Access panel shows the daemon and Injector state and offers one controller
action, Refresh. The daemon owns configuration, CEC policy and DeviceSession.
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

The RPC surface consists of get_snapshot, get_version, get_configuration,
get_capabilities and refresh_status. All are argument-free and read-only.
The only filesystem probe is the fixed canonical active daemon path when
the bus reports no owner. This distinguishes a conventional stopped install
from a missing active runtime; incomplete and noncanonical installs can also
lack that path. No settings are written to plugin storage.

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
workers in that unit. Future writes require individually defined typed methods
and separate acceptance. See the [Mate1 contract](../frontend-linux/README.md).
