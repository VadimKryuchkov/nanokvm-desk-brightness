# Changelog

## 1.0.0

- `lcd-brightness.sh`: `get` / `set` / `auto` with a time-of-day schedule and a
  manual-override marker.
- `lcd-brightness.timer`: re-applies the schedule every 15 minutes and 45 s
  after boot.
- `nanokvm-brightness.py`: HTTP bridge (`/brightness`, `/health`), token auth,
  network allowlist, configurable host/port/token/marker path, stdlib only.
- `install.sh`: idempotent on-device installer (CRLF fix, token generation,
  unit enablement).
- `examples/ha-package.yaml`: Home Assistant YAML package.
