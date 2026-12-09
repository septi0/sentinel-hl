# Changelog

User-visible changes per release. Read the "Upgrading" notes before updating a running setup.

## 1.4.0

Upgrading:

- Docker: the state moved from `/var/lib/sentinel-hl` to `/data`. Mount your data folder on `/data` instead, or acknowledgments and the UPS state are lost.
- Outside docker, running as root: the state moved from `/var/lib/sentinel-hl` to `/var/opt/sentinel-hl`. Stop the service and move `hosts.db` and `ups.db` to the new folder before updating, or acknowledgments and the UPS state are lost.
- The sample systemd service runs `/opt/sentinel-hl/bin/sentinel-hl`, the virtualenv the README installs. Update an installed unit from it.

## 1.3.0

Upgrading:

- The state (acknowledged hosts, cached addresses, UPS state) moved out of the virtualenv to `/var/lib/sentinel-hl` when running as root, otherwise `~/.sentinel-hl`. Before updating an install in a virtualenv, copy `hosts.db` and `ups.db` from `<venv>/var/` to the new folder, or acknowledgments are lost. The Docker image already used `/var/lib/sentinel-hl`.
- Update while the UPS is on mains: the saved UPS state now lists the halted hosts one by one.
- `hosts_policy.ack_status_retry` defaults to 20 (was 3) and `ups_units_policy.wake_cooldown` to 180 (was 120), as `config.sample.yml` always said. Set them in the config to keep the old values.
- The config is checked more strictly: names in `ups[].hosts` must be configured hosts, and IPs, MACs and ports must be valid. Run `sentinel-hl configtest` before updating.
- Running `sentinel-hl` without a command shows the help instead of running a one-off check.
- Packaging moved to `pyproject.toml`, the version lives in `sentinel_hl/info.py`, and the dependencies are pinned.
- The Docker image no longer has `nano`, `less` and `telnet`. It now keeps its state in a `/var/lib/sentinel-hl` volume and the hosts' SSH keys in `/ssh_keys/known_hosts`: mount a folder on `/var/lib/sentinel-hl` like the README examples, and accept the hosts' keys once more after updating.
- The sample systemd service starts after the network is online and after `nut-server.service`. Update an installed unit from it.
- The license is GPL v3 or later.

Added:

- `configtest` checks the config file and lists every error.
- `healthcheck` checks that the service is running and every UPS answers, for monitoring. Exits with 1 if a problem is found.
- Hosts are shut down when the UPS signals low battery (`LB`) or a forced shutdown (`FSD`), whatever the threshold.
- Hosts are shut down when the UPS was last seen on battery and can't be reached for 120 s.

Changed:

- No host of a UPS is woken while that UPS is on battery, also after a restart or reload. A host that was still booting when it was shut down is shut down again once it's up.
- A failed shutdown is tried again on every poll. Hosts are shut down in parallel, SSH gives up connecting after 10 s and a remote command after 30 s.
- A host counts as down after 3 lost pings instead of 1, and is pinged again right before its shutdown.
- Hosts are discovered in parallel at start.
- `clear-cache` only clears the cached IP and MAC addresses, no longer acknowledgments and the UPS state.
- Commands exit with 1 when they fail and 2 when the config can't be loaded, so systemd restarts a daemon that stopped on an error.
- A reload with an invalid config logs the errors and keeps the current config.
- A pid file left by a crashed daemon no longer blocks a new one.
- A UPS that can't be reached is logged once when contact is lost and once when it's back.
- Unexpected errors are logged with their traceback.

Fixed:

- Saved timers (wake backoff, address cache) were counted from boot, so after a reboot they could last as long as the previous uptime.
- A slow DNS lookup no longer stalls UPS polling.
- The NUT connection is reset after a timeout or an unexpected reply, instead of staying out of sync for minutes.
- An acknowledged host is no longer woken when power comes back.
- `ack` of an unknown host names that host.
- A host without a known MAC is still checked, so hosts that depend on it can be woken. A failed MAC lookup keeps the known MAC instead of clearing it, and waits a full `mac_cache_ttl` before trying again.
- Acknowledged hosts are no longer looked up every minute, which logged an error each time.
- A damaged datastore file is moved aside as `.corrupt` and replaced with an empty one, instead of stopping every start. A datastore that can't be written (a damaged file or a read-only filesystem) is logged and no longer blocks status updates or shutdowns.
- Only `battery.charge` is read as a number, so an empty or unexpected value in another NUT variable no longer fails the poll.
- A failed Docker build step stops the build instead of pushing a broken image.
- `shutdown_threshold` no longer accepts `|` as a unit.
