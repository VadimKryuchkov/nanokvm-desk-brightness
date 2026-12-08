# NanoKVM Desk backlight control

Schedule and remote control for the **1.47″ LCD backlight of the NanoKVM Pro
"Desk" SKU** (Sipeed) — plus a tiny HTTP bridge so the value can be driven from
Home Assistant, a script, or anything else that speaks HTTP.

The NanoKVM web UI has no brightness API, but the panel backlight is an ordinary
kernel class device (`pwm-backlight` on `pwm0`), the very node the on-screen
`Settings → Brightness` slider writes. Everything here is a thin, reversible
layer on top of that node — no firmware patches, no vendor app touched.

- **Desk SKU only.** The **ATX** SKU has a small OLED that is switched on/off
  over I2C (`kvmd-oled`), there is no `backlight` class device on it. The
  installer stops immediately if `/sys/class/backlight/backlight` is missing.
- **Read/write as root over SSH.** SSH must be enabled on the device (`Settings
  → SSH`), it is off by default.
- Survives reboots: a systemd timer re-applies the schedule 45 s after boot.

## What you get

| File | Purpose |
|---|---|
| `device/lcd-brightness.sh` | `get` / `set <0-100>` / `auto` (time-based schedule, honours manual overrides) |
| `device/lcd-brightness.{service,timer}` | systemd timer that runs `auto` every 15 minutes |
| `device/nanokvm-brightness.py` | HTTP bridge on port 8099: `GET/POST /brightness`, `GET /health`, token auth, optional network allowlist |
| `device/nanokvm-brightness.service` | systemd unit for the bridge |
| `device/install.sh` | idempotent installer, run on the device |
| `examples/ha-package.yaml` | Home Assistant package if you prefer YAML over the integration |

Looking for the Home Assistant integration? It lives in
[ha-nanokvm-brightness](https://github.com/VadimKryuchkov/ha-nanokvm-brightness).

## 1. Check the device first (2 minutes)

SSH into the KVM as `root` (password is shown in the device UI; the vendor
ships `root`/`sipeed` style defaults, change it) and run:

```sh
cat /sys/class/backlight/backlight/{brightness,max_brightness}
echo 20 > /sys/class/backlight/backlight/brightness
cat /sys/class/backlight/backlight/brightness
```

The screen must dim instantly and the value must stay at `20`.

- `No such file or directory` → you are on the **ATX** SKU or an unsupported
  firmware. Stop here; nothing in this repo applies.
- The value jumps back on its own within seconds → software on the device is
  fighting you for the node. The 15-minute timer exists precisely to win that
  fight, but expect flicker.

Also check the clock, the schedule is local time:

```sh
timedatectl            # Time zone: Europe/Moscow (MSK, +0300) is what you want
```

A device stuck on `Asia/Shanghai` shifts the day/night windows by five hours —
a real trap on these units.

**Understand the numbers before you pick values.** The backlight node is a raw
PWM duty cycle `0..100`. The NanoKVM app maps its on-screen slider through a
gamma of about 3, so the two scales are not the same:

| Raw node value | 1 | 3 | 7 | 22 | 51 | 100 |
|---|---|---|---|---|---|---|
| What the app slider calls it | ≈22 % | ≈31 % | ≈41 % | ≈60 % | ≈80 % | 100 % |

`0` switches the backlight fully off (the panel looks dead, it is not), `1` is
the dimmest visible level. Night-time values below ~3 are hard to read.

## 2. Install

From your workstation, copy the `device/` directory over and run the installer:

```sh
scp -r device root@<kvm-ip>:/tmp/nanokvm
ssh root@<kvm-ip> 'sh /tmp/nanokvm/device/install.sh'
```

Or copy the files through the device UI / SD card and run
`sh device/install.sh` on the device itself. The installer:

1. strips CRLF line endings (Windows checkouts),
2. installs both scripts into `/usr/local/bin`,
3. generates a 48-character token into `/etc/nanokvm-brightness.token` (mode
   600) unless the file already has one,
4. installs and starts `lcd-brightness.timer` and `nanokvm-brightness.service`,
5. prints the token and a `curl` smoke test.

Then verify:

```sh
systemctl list-timers lcd-brightness.timer        # next elapse within 15 min
journalctl -u nanokvm-brightness.service -n 20    # "serving on 0.0.0.0:8099"
/usr/local/bin/lcd-brightness.sh set 20
/usr/local/bin/lcd-brightness.sh auto             # back to the schedule value
```

### Manual install (if you prefer doing it by hand)

```sh
install -m 755 device/lcd-brightness.sh device/nanokvm-brightness.py /usr/local/bin/
install -m 644 device/*.service device/*.timer /etc/systemd/system/
head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > /etc/nanokvm-brightness.token
chmod 600 /etc/nanokvm-brightness.token
systemctl daemon-reload
systemctl enable --now lcd-brightness.timer nanokvm-brightness.service
```

## 3. Schedule

Edit `schedule_level()` in `/usr/local/bin/lcd-brightness.sh`. The shipped
schedule is:

| Window (local) | Raw level | ≈ app slider |
|---|---|---|
| 23:00 – 06:59 | 3 | 31 % |
| 07:00 – 08:59 | 7 | 41 % |
| 09:00 – 18:59 | 51 | 80 % |
| 19:00 – 22:59 | 22 | 60 % |

Change the numbers, then `systemctl restart lcd-brightness.timer` is not even
needed — the script is re-read on every run. To apply immediately:
`/usr/local/bin/lcd-brightness.sh auto`.

**Manual override.** Any write through the HTTP bridge drops
`/run/nanokvm-brightness.manual` with a timestamp; `auto` skips while that
marker is younger than `OVERRIDE_MIN` (default 60) minutes. Without it, the
15-minute timer would silently undo every change you make from Home Assistant.
Set `OVERRIDE_MIN` in `/etc/nanokvm-brightness.env` (create it from
`device/nanokvm-brightness.env.example`) or in the unit's `Environment=`.

The timer also re-applies the value after the NanoKVM app wakes the panel with
its own stored brightness, and 45 s after boot.

## 4. HTTP API

```
GET  /brightness            -> {"value": 51, "max": 100}
POST /brightness            -> {"value": 51}  (JSON body, 0..100, 0 = off)
GET  /health                -> {"ok": true, "value": 51}
```

Authentication: `X-Auth-Token: <token>` header or `?token=<token>` query
parameter. The token is the content of `/etc/nanokvm-brightness.token`.
Loopback is always allowed; other clients can be restricted with `ALLOW` (a
comma-separated list of address prefixes):

```sh
# /etc/nanokvm-brightness.env
ALLOW="192.168.1.,10.0.0."
PORT=8099
```

Empty `ALLOW` means "any client that knows the token". Requests from outside the
allowlist get `403`, a wrong token gets `401`.

```sh
TOKEN=$(cat /etc/nanokvm-brightness.token)
curl -s -H "X-Auth-Token: $TOKEN" http://192.168.1.50:8099/brightness
curl -s -X POST -H "X-Auth-Token: $TOKEN" -H 'Content-Type: application/json' \
     -d '{"value": 20}' http://192.168.1.50:8099/brightness
```

Everything else returns `404`; only `GET`/`POST` are implemented. The bridge uses
the Python standard library only — nothing to `pip install` on the device.

## 5. Home Assistant

Two ways, pick one:

- **Custom integration** (recommended, real entities, no YAML):
  [ha-nanokvm-brightness](https://github.com/VadimKryuchkov/ha-nanokvm-brightness).
- **YAML package**: copy `examples/ha-package.yaml` into `<config>/packages/`,
  put the token into `secrets.yaml` as `nanokvm_token`, adjust the host.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `lcd-brightness: ... missing or not writable` | ATX SKU, or not root |
| `status=203/EXEC` in `journalctl -u lcd-brightness.service` | CRLF line endings — `sed -i 's/\r$//' /usr/local/bin/lcd-brightness.sh` |
| Brightness jumps back every few seconds | the vendor app rewrites the node; keep the timer enabled, or stop the app's screen-off handling |
| Brightness changes at the wrong time of day | device timezone (`timedatectl`), then `timedatectl set-timezone <Area/City>` |
| `401` from the bridge | token mismatch — compare `cat /etc/nanokvm-brightness.token` |
| `403` from the bridge | client address outside `ALLOW` |
| `curl: (7) Failed to connect` | service not running: `systemctl status nanokvm-brightness.service` |
| Value is restored after reboot anyway | that is the timer's `OnBootSec=45`, not persistence of the sysfs write |

## Uninstall

```sh
systemctl disable --now lcd-brightness.timer nanokvm-brightness.service
rm -f /usr/local/bin/lcd-brightness.sh /usr/local/bin/nanokvm-brightness.py \
      /etc/systemd/system/lcd-brightness.{service,timer} \
      /etc/systemd/system/nanokvm-brightness.service \
      /etc/nanokvm-brightness.token /etc/nanokvm-brightness.env
systemctl daemon-reload
```

The backlight keeps whatever value it had; the vendor app takes over again on
the next slider move.

## Security notes

- The bridge writes a root-owned sysfs node, so it runs as root. Keep the token
  secret, keep `ALLOW` as narrow as your network allows, and do not publish port
  8099 to the internet.
- Prefer reaching it over VPN or a reverse proxy with its own auth. The token is
  a shared secret, not a user account: there is no per-user revocation.
- The bridge has no rate limiting; it is meant for a LAN.

## License

MIT — see [LICENSE](LICENSE). Not affiliated with Sipeed; the vendor owes us
nothing, and neither do we.
