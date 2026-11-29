#!/bin/bash
# Exercise the actual self-contained build, without touching the host.
set -euo pipefail
bundle=$1
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
export CEC_MATE_ROOT=$fixture/root CEC_MATE_DESKTOP_HOME=$fixture/home
export CEC_MATE_STEAMOS_TEST=1 CEC_MATE_STEAMOS_KEEP_CONF=$fixture/base
export CEC_MATE_STEAMOS_SYNC_SCRIPT=$fixture/sync
echo '/etc/atomic-update.conf.d/*.conf' > "$fixture/base"
printf '%s\n' 'ATOMIC_UPDATE_CONF_D=/etc/atomic-update.conf.d' \
  'rsync --include="*/" --include-from="${config}"' > "$fixture/sync"
mkdir -p "$fixture/commands"
printf '#!/bin/sh\ntouch "%s"\nexit 1\n' "$fixture/unexpected-service-call" > "$fixture/commands/systemctl"
chmod 755 "$fixture/commands/systemctl"
export PATH="$fixture/commands:$PATH"
install_script=$bundle/installation/linux/install.sh
"$install_script" "$bundle" cafe cec1 TEST-SERIAL
installed=$CEC_MATE_ROOT/opt/cec-injector-mate/current
test ! -e "$CEC_MATE_DESKTOP_HOME/.local/share"
config=$CEC_MATE_ROOT/etc/cec-injector-mate/runtime/config.conf
backup=$CEC_MATE_ROOT/var/lib/cec-injector-mate/runtime-config.backup
sed -i '/^revision=/d; s/^power_on_boot=true$/power_on_boot=false/' "$config"
echo revision=37 >> "$config"
cp "$config" "$backup"
cp "$config" "$fixture/original"
rm "$config"
"$installed/installation/linux/repair-installed.sh"
cmp "$fixture/original" "$config"
cmp "$config" "$backup"
cmp "$bundle/installation/steamos/cec-injector-mate.conf" \
  "$CEC_MATE_ROOT/etc/atomic-update.conf.d/cec-injector-mate.conf"
cp "$installed/libexec/readiness" "$fixture/readiness"
echo changed >> "$installed/libexec/readiness"
if "$install_script" --repair-only "$bundle" cafe cec1 TEST-SERIAL; then
  echo 'repair accepted a corrupt installed release' >&2; exit 1
fi
cp "$fixture/readiness" "$installed/libexec/readiness"
"$installed/installation/linux/uninstall.sh" --purge-state
test ! -e "$installed"
test ! -e "$backup"
test ! -e "$fixture/unexpected-service-call"
# Exercise inventory failures on copies, including a malicious inventory path.
for fault in missing changed mode extra escape profile architecture index; do
  copy=$fixture/$fault
  cp -a "$bundle" "$copy"
  case $fault in
    missing) rm "$copy/installation/linux/config.conf";;
    changed) echo changed >> "$copy/libexec/readiness";;
    mode) chmod 777 "$copy/libexec/readiness";;
    extra) cp "$copy/bin/cec-injector-mate" "$copy/bin/extra";;
    escape) rm "$copy/libexec/readiness"; ln -s /etc/passwd "$copy/libexec/readiness";;
    profile) sed -i 's/^Bundle profile:.*/Bundle profile: unknown/' "$copy/MANIFEST.txt";;
    architecture) printf '\267' | dd of="$copy/bin/cec-injector-mate" bs=1 seek=18 conv=notrunc status=none;;
    index) sed -i 's|bin/cec-injector-mate|../escape|' "$copy/inventory.json";;
  esac
  if "$install_script" "$copy" cafe cec1 TEST-SERIAL; then
    echo "installation accepted $fault" >&2; exit 1
  fi
done
