#!/bin/sh
set -eu

service=cec-injector-mate.service
config=/etc/cec-injector-mate/installation.conf
mode=${1:-}
test -z "$mode" || test "$mode" = --diagnostics || {
  echo "usage: health-check [--diagnostics]" >&2
  exit 2
}
test -r "$config" || { echo "FAIL installation configuration"; exit 1; }
. "$config"

fail=0
check() { if "$@"; then echo "PASS $*"; else echo "FAIL $*"; fail=1; fi; }
check systemctl is-active --quiet "$service"
restarts=$(systemctl show -p NRestarts --value "$service")
test "$restarts" -lt 3 && echo "PASS restart count $restarts" || { echo "FAIL restart count $restarts"; fail=1; }

invocation=$(systemctl show -p InvocationID --value "$service")
logs=$(journalctl --quiet --no-pager "_SYSTEMD_INVOCATION_ID=$invocation")
runtime_policy=/etc/cec-injector-mate/runtime/config.conf
require_log() {
  printf '%s\n' "$logs" | grep -Fq "$1" && echo "PASS $1" || { echo "FAIL $1"; fail=1; }
}
require_log "DeviceSession connected device=$CEC_MATE_DEVICE_ID "
require_log 'physical address available '
if ! grep -Fxq 'wake_host_on_tv_source_request=false' "$runtime_policy"; then
  require_log 'Remote Wake authorization Authorized'
  require_log 'Wake configured and armed'
fi

device=$(find /dev/serial/by-id -maxdepth 1 -type l -name "*${CEC_MATE_SERIAL}*" -print 2>/dev/null | head -n 2)
test "$(printf '%s\n' "$device" | sed '/^$/d' | wc -l)" -eq 1 && echo "PASS selected Device visible" || { echo "FAIL selected Device visible"; fail=1; }
service_uid=$(id -u cec-injector-mate)
test -n "$device" && test "$(stat -Lc %u "$device")" -eq "$service_uid" && echo "PASS serial owner" || { echo "FAIL serial owner"; fail=1; }
test -n "$device" && test "$((0$(stat -Lc %a "$device") & 7))" -eq 0 && echo "PASS serial no world access" || { echo "FAIL serial world access"; fail=1; }
runuser -u cec-injector-mate -- test -r "$device" && runuser -u cec-injector-mate -- test -w "$device" && echo "PASS serial access" || { echo "FAIL serial access"; fail=1; }
test "$(stat -Lc %u /dev/uinput)" -eq "$service_uid" && echo "PASS uinput owner" || { echo "FAIL uinput owner"; fail=1; }
test "$((0$(stat -Lc %a /dev/uinput) & 7))" -eq 0 && echo "PASS uinput no world access" || { echo "FAIL uinput world access"; fail=1; }
runuser -u cec-injector-mate -- test -r /dev/uinput && runuser -u cec-injector-mate -- test -w /dev/uinput && echo "PASS uinput access" || { echo "FAIL uinput access"; fail=1; }
drm_access=false
for card in /dev/dri/card*; do
  test -c "$card" || continue
  if runuser -u cec-injector-mate -G video -- test -r "$card"; then drm_access=true; break; fi
done
$drm_access && echo "PASS DRM primary-node access" || { echo "FAIL DRM primary-node access"; fail=1; }
video_gid=$(getent group video | cut -d: -f3)
main_pid=$(systemctl show -p MainPID --value "$service")
if test "$main_pid" -gt 0 && grep -E "^Groups:.*(^|[[:space:]])${video_gid}([[:space:]]|$)" "/proc/$main_pid/status" >/dev/null; then
  echo "PASS daemon DRM primary-node group"
else
  echo "FAIL daemon DRM primary-node group"
  fail=1
fi
virtual_inputs=$(grep -lFx 'CEC Injector Mate Remote' /sys/class/input/*/name 2>/dev/null | wc -l)
test "$virtual_inputs" -eq 1 && echo "PASS uinput backend healthy" || { echo "FAIL uinput backend count $virtual_inputs"; fail=1; }
systemd-inhibit --list --no-pager | grep -Fq cec-injector-mate && echo "PASS lifecycle inhibitors" || { echo "FAIL lifecycle inhibitors"; fail=1; }

if test "$mode" = --diagnostics; then
  echo "--- directly observable now ---"
  echo "timestamp_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "service_active=$(systemctl is-active "$service" 2>/dev/null || true)"
  echo "restart_count=$restarts"
  echo "service_started=$(systemctl show -p ActiveEnterTimestamp --value "$service")"
  echo "selected_device=${CEC_MATE_DEVICE_ID:-unknown}"
  echo "selected_locator_present=$([ -n "$device" ] && echo yes || echo no)"
  echo "uinput_backend_count=$virtual_inputs"
  echo "lifecycle_inhibitors=$([ "$(systemd-inhibit --list --no-pager | grep -Fc cec-injector-mate)" -gt 0 ] && echo armed || echo unavailable)"
  echo "--- requires journal correlation ---"
  echo "visible_device_count_from_journal=$(printf '%s\n' "$logs" | sed -n 's/.*discovery changed count=//p' | tail -n 1)"
  echo "physical_address_from_journal=$(printf '%s\n' "$logs" | sed -n 's/.*physical address available //p' | tail -n 1)"
  echo "session_state_from_journal=$([ "$(printf '%s\n' "$logs" | grep -Fc 'DeviceSession connected')" -gt 0 ] && echo connected || echo unavailable)"
  echo "session_generation_from_journal=$(printf '%s\n' "$logs" | sed -n 's/.*DeviceSession connected.*generation=\([0-9][0-9]*\).*/\1/p' | tail -n 1)"
  echo "remote_wake_authorization_from_journal=$([ "$(printf '%s\n' "$logs" | grep -Fc 'Remote Wake authorization Authorized')" -gt 0 ] && echo Authorized || echo unavailable)"
  echo "wake_state_from_journal=$([ "$(printf '%s\n' "$logs" | grep -Fc 'Wake configured and armed')" -gt 0 ] && echo configured-armed || echo unavailable)"
  printf '%s\n' "$logs" | grep -E 'host lifecycle event=|lifecycle transaction |resume path=|operation complete name=' | tail -n 20 || true
  echo "note=authoritative TV source confirmation is unavailable; command result and externally observed UX are separate evidence"
fi

test "$fail" -eq 0
