# Linux system bus contract

The passive main daemon owns `org.cecinjector.Mate`. The object
`/org/cecinjector/Mate` implements `org.cecinjector.Mate1` using sd-bus.
There are no Mate properties or bus activation. The Boot oneshot does not own
the name. Restarting a client leaves service policy and DeviceSession intact.

| Method | Input | Output |
|---|---|---|
| GetVersionInfo | empty | a{sv} |
| GetCapabilities | empty | a{sv} |
| GetStatus | empty | a{sv} |
| GetConfiguration | empty | a{sv} |
| SetConfiguration | ta{sv} | sts (result, authoritative revision, message) |
| RequestAction | s | x (queued request ID) |

## Version negotiation

Subscribe to NameOwnerChanged and resolve the well-known name. Address the
unique owner directly for negotiation, reads and mutations. Subscribe to its
signals before taking the initial snapshots or queueing an action. Discard
snapshots, pending requests and negotiated permissions whenever the owner or
bus connection changes. Repeat negotiation, even if the product version looks
identical. An absent owner or bus error means service unavailable. UnknownMethod
on GetVersionInfo identifies an older service without the handshake.

| GetVersionInfo key | Variant type | Contract |
|---|---|---|
| product_version | s | M17B2 stable SemVer, rc.N or BASE-dev+gFULLSHA |
| source_sha | s | 40 lowercase hex characters |
| build_identity | s | CHANNEL:VERSION:SHA, channel development, candidate or stable |
| api_major, api_minor | u each | 1, 1 |
| configuration_schema | u | 1 |
| features | as | configuration.cas, actions.async, status.discovery, events.cec |

Example for the initial full-feature client: enable writes only after checking
required types and identity fields, major == 1, minor >= 1, schema == 1,
GetConfiguration.schema_version == 1 and the required feature identifiers.
Ignore unknown dictionary members and additional features. Show a read-only
incompatibility reason for missing, mistyped or incompatible required data.
A higher minor can add optional fields, methods and signals. Changes to the
meaning or signature of existing members require a new major interface; retain
Mate1 for existing clients. A change to the complete writable map requires a
new configuration schema. Product SemVer identifies the build.

GetCapabilities returns static booleans configuration, remote_input,
remote_wake, tv_power_actions and cec_monitor. These report implemented
service functions. Device protocol compatibility is negotiated separately with
the adapter. Inspect current status before displaying hardware capability.

## Status and live signals

StatusChanged carries the same a{sv} snapshot as GetStatus.

| Keys | Type | Interpretation |
|---|---|---|
| schema_version | u | Status schema 1 |
| service_available, injector_connected | b | Running service and connected session |
| discovered_device_count | t | Devices in the host discovery snapshot; zero can be temporary |
| device_id, device_name, display_name | s | Diagnostic identity and labels; empty when unavailable |
| session_state | s | discovered, connecting, connected, degraded, disconnecting, disconnected |
| physical_address_available, logical_address_available | b | Check each before displaying its value |
| physical_address, logical_address | u | Unavailable sentinels 65535 and 255. A host physical address may exist without an open session |
| wake_support_known, wake_supported | b | For a connected session, unknown until probed; a rejected/unsupported probe establishes unsupported |
| wake_state_known, wake_configured, wake_armed, wake_reason_available | b | Use current session and known support/state before interpreting cached flags. A successful status read can confirm supported but unarmed |
| edid_available, edid_byte_count | b, t | Availability and byte count of display identification data |

CecEvent carries a{sv} with schema_version (u, 1), timestamp_us (x, wall clock),
direction (s, rx or tx), source, destination and opcode (u), payload (ay) and
semantic (s, empty if unavailable). Events are live observations without replay.

## Configuration

GetConfiguration and ConfigurationChanged return the authoritative a{sv} with
schema_version (u, 1), revision (t) and eight writable values. Each Boolean
accepts true or false.

| Type | Writable keys |
|---|---|
| b | power_on_boot, power_on_resume, standby_on_suspend, standby_on_shutdown, suspend_on_tv_standby, wake_host_on_tv_source_request, remote_input_enabled |
| s | remote_profile, currently steamos-parity |

Send all eight values with the separately supplied base revision. Extra map
members are ignored. Missing values, wrong variant types or an unknown profile
raise org.freedesktop.DBus.Error.InvalidArgs. A successful change advances the
revision; an unchanged map at the current revision succeeds without advancing.
The configuration controller serializes changes. A stale base returns rejected
and the authoritative revision. Refresh the full map and ask the user to
reapply their edit. Treat the service as the sole settings store. On a transport
failure fetch configuration again before presenting the outcome.

## Actions

RequestAction accepts power_on_tv, standby_tv and make_active_source. Unknown
names raise InvalidArgs. Failure to queue raises org.freedesktop.DBus.Error.Failed.
A positive signed 64-bit ID acknowledges queueing. ActionCompleted carries
a{sv} with schema_version (u, 1), request_id (x), action, result and message
(s), duration_ms (x, execution time). Correlate by unique owner and ID, buffer
early completions until the reply and ignore unrelated IDs. A missing session
can yield disconnected at execution. Result vocabulary for mutations is
success, unsupported, invalid_state, invalid_configuration, rejected, timeout,
disconnected, malformed_response, permission_denied and internal_error.

There is no cancellation, result lookup or durable completion history.
Timeout, disconnect or owner loss can leave a physical outcome unknown.
Report uncertainty and require an explicit new user action. Never automatically
retry a possibly executed command.

## Authorization

Bus policy allows local reads and reception of the four signals. Write routing
is restricted to wheel and the explicitly configured desktop account (and any
system-level administrative routing). Both mutating handlers independently
check bus sender credentials. Root or an authenticated process with an actual
supplementary wheel GID passes the service check. An unprivileged Loader worker
without that GID additionally needs all of the following:

- EUID matches the desktop account in the root-controlled installation.conf.
- Current account membership includes wheel.
- logind reports an active local seated X11 or Wayland display for the account.
- The bus broker returns a matching UnixUserID and a ProcessFD for the incoming
  message's unique sender name on the same connection. The broker reply owns
  the descriptor throughout authorization.
- sd_pidfd_get_unit verifies that descriptor's process belongs to the system
  unit plugin_loader.service. A final nonblocking poll rejects an exited peer,
  including an exit during lookup. ProcessID is never used for this decision.

The Debian 12 binary links against libsystemd 252. It decodes the broker's
a{sv} reply with the existing sd-bus API and resolves sd_pidfd_get_unit by
name at runtime (introduced in 253). Missing entry point, missing descriptor,
invalid unit or expired owner denies this grant. The ordinary root/wheel path,
reads and signal subscriptions are independent of these optional facilities.
The decision describes the authenticated connection at authorization time.
A sender can exit after authorization; already accepted requests retain their
normal queue semantics.

For the first release, enabling writes means trusting all plugins running as
the enrolled administrator under this Loader unit in an active local session.
Use this grant only for the two documented Mate operations. Plugin-specific
consent would require a different trust boundary. The foundation frontend is
intended to use only read methods; real worker write acceptance is outstanding.

Missing evidence denies the exception. The grant applies to both typed
mutations and to eligible workers within that unit. It does not identify
individual plugins. AccessDenied must leave controls read-only. A root Loader
worker is unsuitable for the frontend. D2 must verify the actual unprivileged
worker, bus routing and active session in Gaming Mode. No privileged bridge,
port access or plugin-local configuration is required.
