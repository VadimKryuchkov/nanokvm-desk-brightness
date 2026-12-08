#!/bin/sh
# NanoKVM Pro (Desk SKU) LCD backlight helper.
#
# The Desk panel backlight is a plain kernel class device (pwm-backlight on pwm0,
# 0..max_brightness levels, usually 0..100). This script only writes that node,
# exactly like the on-screen Settings -> Brightness slider does.
#
#   lcd-brightness.sh get            print "current/max" (raw levels)
#   lcd-brightness.sh set <0-100>    set level (0 = backlight off, 1 = dimmest visible)
#   lcd-brightness.sh auto           apply the schedule below, unless a manual
#                                    override marker is fresh
#
# Root only. Desk only: the ATX SKU has no backlight class device (its OLED is
# switched on/off over I2C), so this script exits 1 there.
#
# SPDX-License-Identifier: MIT

BL_ROOT=${BL_ROOT:-/sys/class/backlight/backlight}
DEV=$BL_ROOT/brightness
MAXF=$BL_ROOT/max_brightness

# Written by nanokvm-brightness.py after an HTTP change (Home Assistant).
# `auto` leaves that value alone for OVERRIDE_MIN minutes, then the schedule
# takes over again.
MARKER=${MARKER:-/run/nanokvm-brightness.manual}
OVERRIDE_MIN=${OVERRIDE_MIN:-60}

if [ ! -w "$DEV" ]; then
    echo "lcd-brightness: $DEV missing or not writable (Desk SKU only, run as root)" >&2
    exit 1
fi

max=$(cat "$MAXF" 2>/dev/null)
case "$max" in ''|*[!0-9]*) max=100 ;; esac

apply_level() {
    p=$1
    case "$p" in ''|*[!0-9]*) echo "lcd-brightness: not a number: '$p'" >&2; exit 2 ;; esac
    [ "$p" -gt 100 ] && p=100
    if [ "$max" -eq 100 ]; then raw=$p; else raw=$(( p * max / 100 )); fi
    printf '%s\n' "$raw" > "$DEV" || { echo "lcd-brightness: write to $DEV failed" >&2; exit 3; }
    echo "backlight ${p}% of max (raw ${raw}/${max})"
}

# Schedule on the same 0..100 scale, in local time (check `timedatectl` first:
# a wrong timezone shifts every window).
#   23:00-06:59 -> 3   (night, screen barely glowing)
#   07:00-08:59 -> 7
#   09:00-18:59 -> 51  (day)
#   19:00-22:59 -> 22
# On the NanoKVM slider these correspond to roughly 31 / 41 / 80 / 60 percent,
# because the app maps the slider through a gamma of about 3.
schedule_level() {
    h=$(date +%H)
    h=${h#0}
    [ -z "$h" ] && h=0
    if [ "$h" -ge 23 ] || [ "$h" -lt 7 ]; then echo 3
    elif [ "$h" -lt 9 ]; then echo 7
    elif [ "$h" -lt 19 ]; then echo 51
    else echo 22
    fi
}

case "$1" in
    get)  echo "$(cat "$DEV")/$(cat "$MAXF")" ;;
    set)  apply_level "${2:?usage: $0 set <0-100>}" ;;
    auto)
        if [ -f "$MARKER" ]; then
            now=$(date +%s); mt=$(cat "$MARKER" 2>/dev/null)
            case "$mt" in ''|*[!0-9]*) mt=0 ;; esac
            if [ $((now - mt)) -lt $((OVERRIDE_MIN * 60)) ]; then
                echo "skip: manual override $(( (now - mt) / 60 )) min old (limit ${OVERRIDE_MIN} min)"
                exit 0
            fi
        fi
        apply_level "$(schedule_level)" ;;
    *)    echo "usage: $0 get|set <0-100>|auto" >&2; exit 2 ;;
esac
