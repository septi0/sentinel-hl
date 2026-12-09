# Contributing

Bug reports and ideas are welcome as [GitHub issues](https://github.com/septi0/sentinel-hl/issues). Small fixes can go straight to a pull request. For anything bigger, open an issue first to agree on the approach.

## Overview

Sentinel-Hl runs as a daemon next to a NUT server. It pings the configured hosts and wakes the ones that are down with Wake-on-LAN. It polls each UPS through NUT, and when one is on battery below its threshold, signals low battery, or can't be reached while on battery, it shuts its hosts down over SSH and keeps them from being woken. Once power is back and stable, it wakes them again. Its state (acknowledged hosts, cached addresses, which hosts a UPS halted) is kept in a small datastore, so it survives a restart. The [README](README.md) covers installation and use.

## Principles

- **Useful.** Every feature solves a real problem for someone protecting machines from power cuts. One whose value isn't clear isn't added.
- **Intuitive.** One YAML config with sensible defaults and plain option names. `configtest` catches every mistake it can, and errors say what to do next.
- **Secure by default.** Least privilege, validate every input. Hosts are reached with SSH keys only, and secrets never appear on a command line or in a log.
- **Safe by default.** When in doubt, a host on battery is shut down rather than left running, and a halted host stays down until power is back and stable. A restart, a reload or a lost connection never wakes a host on battery.
- **Nothing on the hosts.** Nothing is installed on the hosts. They need SSH, `shutdown` and Wake-on-LAN.
- **Not over-engineered.** The simplest correct design. No options, layers or guards for needs or cases a homelab or small business setup won't have.
- **Reuse first.** Find the existing helper or pattern before writing one. One rule lives in one place.

## Releasing

1. Set the new version in `sentinel_hl/info.py`, the only place it lives.
2. Add the release to `CHANGELOG.md`, with "Upgrading" notes for anything to do before or after updating.
3. Push a `vX.Y.Z` tag. The workflow checks that the tag matches `info.py`, then builds and pushes the Docker image.
