# SteamOS hardware preflight and historical cleanup

Use the [first-RC checklist](first-rc-checklist.md) for current signing and private qualification order.

## Historical Steam Machine cleanup boundary

Use the owner's m17c2-audit/steam-machine-cleanup.md and its 97-file manifest.
M17F2 verified all 97 hashes and zero symlinks across eight release directories.
A verified workstation copy of these release files exists under the ignored
build/m17f2/rollback/releases directory. Protect it independently from build
cleanup before use. Active release ends in 537f045a6d058f0ba4a02bccf736eb0f11b6e46e.
Operator-read live policy and backup both hash to
f4b2c006eccdea354df446bb44d66dcec84c8c09f64c1192ed0ee7135bac085c.

1. Refresh current symlink, manifests, account IDs, paired ID, unit state,
   enablement links, keep fragment, udev/D-Bus/polkit, tty/uinput ACLs and wake
   state. Compare the seven unrelated Decky directories against the baseline.
2. Before removal obtain approval to capture the exact protected files enumerated
   in the historical runbook, including both config and installation-identity
   copies, actual integration files, GUI assets, release pointer, ownership,
   modes, ACLs and relevant xattrs into a restricted offline backup. Retain an
   inventory with hashes, numeric UID/GID and symlink targets. Restore into an
   empty disposable root, compare files/metadata and rehearse passive service
   recovery with the previous release. A hash or runtime-only copy cannot
   restore the policy. **Block cleanup until the complete restore is demonstrated.**
3. Review signed historical catalog and read-only cleanup plan. Preserve stock
   cecd, inputattach, Loader, unrelated plugins, /etc/previous, shared directories
   and user exports. Retain the service account unless exclusive creation is
   independently established. Obtain a fresh, specific authorization for removal.
4. Only during M17G1 perform the approved operation. Check the resulting
   ownership inventory and stock device permissions, request physical reconnect
   if needed. Stop on foreign or changed files. For rollback use only verified
   files at their original paths, restore their recorded metadata and prior
   enablement, reload integration and start only the passive main unit after
   approval. Never run the Boot oneshot as a recovery step.

## M17G1 host record and stop point

Read-only inspection on 2026-11-29 found SteamOS 3.9.5 build 20261023.100,
kernel 7.2.7-valve2-2-neptune-72-g31504582a073 x86-64, glibc 2.43,
Python 3.14.6, OpenSSL 3.6.5, systemd 261.2. The selected cafe:cec1 on
1-5 resolves to ttyACM1 with wake enabled. The Valve ttyACM0 is unrelated.
Main is active/enabled, Boot inactive/enabled. Loader v3.3.1 is active;
the same seven plugin directories remain under /home/deck/homebrew/plugins.
The active release, 97 release file digests, eight release directories and
zero symlinks agree with the historical release catalog. The M15A fragment
hash is 3e883960ca5015fca3718d63f7db4d348141a1354b93fd74181427e590e4e7a3.
The operator re-read both protected configuration files. Both match the
previously recorded f4b2c006eccdea354df446bb44d66dcec84c8c09f64c1192ed0ee7135bac085c.
The service identity remains 962:959. No new release or plugin was observed.

All 97 files also passed hash verification on the workstation. Protected
configuration bytes and filesystem metadata still need an owner-authorized
backup on independent media and a successful disposable restore. Record the
catalog digest, backup location, restore comparison, protected identity match,
expected exceptions and actual read-only plan. Request explicit approval naming
that catalog, host and rollback point before adopt-historical. Review
dry-run-cleanup again before authorizing purge. A hash list or a successful
fixture adoption does not authorize or prove an actual host purge.

## M17G2 operator acceptance sheet

Record OS/Loader/firmware, TV and adapter model, tag, source, signed asset digests,
unit invocation IDs, configuration revisions and redacted observations. Attach
one timestamped pass/fail observation per step and stop on unexplained changes.

| Stage | Operator action and pass criterion |
|---|---|
| Before public RC | Using the privately distributed candidate on the approved target prove clean install, repair/purge, matching receipt, real unprivileged Loader write and same-UID denial. Record source and final signed kit digests, licensing approval and production trust. Check public download delivery after publication. |
| After historical cleanup | With fresh reboot approval perform a clean reboot, verify no Mate bus owner, executable, unit, plugin or unexplained owned files. Compare stock device permissions, wake and unrelated plugins with the approved exceptions. |
| First installation | Open the private qualification installer in Desktop Mode, review the device and Loader plan and authorize the paired install. Record normal OS prompts and comprehensibility. |
| Gaming Mode | Navigate Status, Settings, Diagnostics and About using the controller. Apply and reread a reversible setting, exercise a stale revision and authorization denial. Restore settings. Check Loader reload, Steam restart and Desktop transition preserve the main invocation and DeviceSession. |
| Physical behavior | With separate authorization verify remote navigation and key releases, Active Source, TV power and standby, shutdown, suspend/resume, selected-device reconnect, armed Wake and actual remote wake. Run a disabled-policy comparison. Record observations and unknown outcomes. |
| Lifecycle | Test retained uninstall and reinstall, full purge, absence inventory and clean reinstall. Verify other Decky plugins, Loader, Valve services and user exports survive. Test recovery/rollback and frontend-only update continuity. |
| Stable promotion | Require the complete M17G matrix, real SteamOS atomic update, reboot and post-update persistence. Review failures and qualify the distribution as supported before a separately signed stable release. |
