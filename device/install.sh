#!/bin/sh
# Installer for the NanoKVM Pro (Desk) backlight utilities.
#
# Run it ON the device, as root, from the directory that holds the files:
#
#     scp -r device/ root@<kvm>:/tmp/nanokvm && \
#     ssh root@<kvm> 'sh /tmp/nanokvm/device/install.sh'
#
# Idempotent: safe to re-run after updating the files.
# SPDX-License-Identifier: MIT
set -eu

SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BL=${BL_ROOT:-/sys/class/backlight/backlight}
TOKEN_FILE=${TOKEN_FILE:-/etc/nanokvm-brightness.token}

die() { echo "install: $*" >&2; exit 1; }
say() { echo "==> $*"; }

[ "$(id -u)" -eq 0 ] || die "run as root"
[ -d "$BL" ] || die "$BL not found: this is the ATX SKU (OLED, on/off only) or unsupported firmware"

say "stripping CRLF from copied files (harmless on Linux checkouts)"
for f in "$SRC"/lcd-brightness.sh "$SRC"/nanokvm-brightness.py \
         "$SRC"/lcd-brightness.service "$SRC"/lcd-brightness.timer \
         "$SRC"/nanokvm-brightness.service; do
    sed -i 's/\r$//' "$f"
done

say "installing scripts into /usr/local/bin"
install -m 755 "$SRC/lcd-brightness.sh"      /usr/local/bin/lcd-brightness.sh
install -m 755 "$SRC/nanokvm-brightness.py"  /usr/local/bin/nanokvm-brightness.py

if [ -s "$TOKEN_FILE" ]; then
    say "keeping existing token in $TOKEN_FILE"
else
    say "generating API token in $TOKEN_FILE"
    ( umask 077; head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$TOKEN_FILE" )
fi
chmod 600 "$TOKEN_FILE"

say "installing systemd units"
install -m 644 "$SRC/lcd-brightness.service"     /etc/systemd/system/lcd-brightness.service
install -m 644 "$SRC/lcd-brightness.timer"       /etc/systemd/system/lcd-brightness.timer
install -m 644 "$SRC/nanokvm-brightness.service" /etc/systemd/system/nanokvm-brightness.service

systemctl daemon-reload
systemctl enable --now lcd-brightness.timer
systemctl enable --now nanokvm-brightness.service

say "checking the backlight node"
/usr/local/bin/lcd-brightness.sh get || true

say "done"
echo
echo "Schedule:   systemctl list-timers lcd-brightness.timer"
echo "Logs:       journalctl -u lcd-brightness.service -u nanokvm-brightness.service -n 30"
echo "Try it:     /usr/local/bin/lcd-brightness.sh set 20 && /usr/local/bin/lcd-brightness.sh auto"
echo "Token:      cat $TOKEN_FILE"
echo "HTTP:       curl -H \"X-Auth-Token: \$(cat $TOKEN_FILE)\" http://127.0.0.1:8099/brightness"
