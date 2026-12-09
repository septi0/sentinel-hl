# Sentinel-Hl

## Summary

System(s) not responding? Sentinel-Hl will automatically wake them up by sending a magic packet (WoL).
UPS switched to battery and its charge gets low? Sentinel-Hl will safely shut down the system(s).
Power restored and stable? Sentinel-Hl will wake them up again.

## Description

**Sentinel-Hl** is a python script that watches over your infrastructure and ensures that all systems are running. It monitors the status of systems, optionally checks for power outages, and manages the shutdown and wake-up processes of systems based on their status and power availability to ensure minimal downtime and protection against power outages.

It uses WOL (Wake-on-LAN) to wake up systems that are down and polls the NUT (Network UPS Tools) server to check for power outages and shutdown systems if necessary via SSH. After power is restored and stable, it wakes up the systems again.

It can be installed in a virtualenv, or run as a docker container using image `ghcr.io/septi0/sentinel-hl:latest`.

## Features

- Systems status monitoring (up/down)
- UPS status and battery charge monitoring via NUT server
- Automatic system wake-up using WOL
- Automatic system shutdown via SSH
- Automatic system wake-up after power restoration
- Configurable via a YAML configuration file

## Supported OS:

- Linux

## Software requirements (if running directly on the host, not in a container)

- Python 3.10 or newer
- nut-server (if using UPS monitoring)
- ssh (if using UPS monitoring)

On Debian or Ubuntu: `apt install python3-venv openssh-client`.

## Installation

#### 1. As a docker container
The docker image is available at `ghcr.io/septi0/sentinel-hl:latest`. It can be deployed using any tool, just make sure that the network is set to host and the configuration folder is mounted to `/config` inside the container with a `config.yml` file inside it and provide a volume or bind mount for the SSH keys (if using UPS monitoring functionality) mounted to `/ssh_keys` inside the container. The container runs the script as a daemon, but optionally you can pass alternative commands to do other tasks like clearing the cache, acknowledging hosts, etc.

SSH keys will be automatically generated if they are not present in the `/ssh_keys` folder.

Shutdowns run SSH without prompts, so each host's key has to be accepted once, or every shutdown fails. After the first start, run `docker exec -it sentinel-hl ssh root@HOST_IP true` for each host, answer `yes`, and add the public key printed in the container log to the host's `authorized_keys`.

**Note:** the `network=host` mode is required for the WOL functionality to work properly, as it needs to send magic packets to the network.

Quick start docker run command:
```
docker run -d \
  --name sentinel-hl \
  --restart unless-stopped \
  --volume /path/to/config/folder:/config \
  --volume /path/to/persist/ssh/keys:/ssh_keys \
  --volume /path/to/persist/data:/data \
  --network host \
  ghcr.io/septi0/sentinel-hl:latest
```

Docker compose:
```yaml
services:
  sentinel-hl:
    image: ghcr.io/septi0/sentinel-hl:latest
    container_name: sentinel-hl
    restart: unless-stopped
    volumes:
      - ./config:/config
      - ./ssh_keys:/ssh_keys
      - ./data:/data
    network_mode: host
```

#### 2. In a virtualenv

```
python3 -m venv /opt/sentinel-hl
/opt/sentinel-hl/bin/pip install git+https://github.com/septi0/sentinel-hl.git@v1.4.0
ln -s /opt/sentinel-hl/bin/sentinel-hl /usr/local/bin/sentinel-hl
```

The recommended way to install Sentinel-Hl is as a docker container.

## Usage

#### 1. As a docker container

```
docker exec -it sentinel-hl run <parameters>
```

**Note!** `run` is just an alias for `sentinel-hl` command inside the container, so you can use it as a shortcut to run software specific commands.

#### 2. In a virtualenv

```
sentinel-hl <parameters>
```

Check "Command line arguments" section for more information about the available parameters.

## Command line arguments

```
usage: sentinel-hl [-h] [--config CONFIG_FILE] [--log LOG_FILE] [--log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}] [--version]
                   {daemon,daemon-reload,clear-cache,ack,clear-ack,configtest,healthcheck} ...

options:
  -h, --help            show this help message and exit
  --config CONFIG_FILE  Alternative config file
  --log LOG_FILE        Log file where to write logs
  --log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}
                        Log level
  --version             show program's version number and exit

Commands:
  {daemon,daemon-reload,clear-cache,ack,clear-ack,configtest,healthcheck}
    daemon              Run as daemon
    daemon-reload       Reload running daemon
    clear-cache         Clear the cached IP and MAC addresses of the hosts
    ack                 Acknowledge host down
    clear-ack           Clear acknowledged host
    configtest          Test the configuration file
    healthcheck         Check that the service is running and every UPS answers, for monitoring. Exits with 1 if a problem is found
```

Without a command, the help is shown. Commands exit with 1 when they fail, and with 2 when the configuration can't be loaded.

## Configuration file

Create `/etc/opt/sentinel-hl/config.yml` from `config.sample.yml` and adjust the values to your needs. `/etc/sentinel-hl/config.yml` and `~/.config/sentinel-hl/config.yml` are also read, or pass another file with `--config`. In docker, the file is `/config/config.yml`.

For details on how to configure the file, see the `config.sample.yml` file. Run `sentinel-hl configtest` after changing it.

## Data

Acknowledged hosts, cached addresses and the UPS state (like which hosts were shut down) are kept in `/data` in docker, in `/var/opt/sentinel-hl` when running as root, otherwise in `~/.sentinel-hl`.

## Systemd service

To run Sentinel-Hl as a service, have it start on boot and restart on failure, copy [sentinel-hl.sample.service](sentinel-hl.sample.service) to `/etc/systemd/system/sentinel-hl.service`, then:

```
systemctl daemon-reload
systemctl enable --now sentinel-hl
```

## Disclaimer

This software is provided as is, without any warranty. Use at your own risk. The author is not responsible for any damage caused by this software.

## License

This software is licensed under the GNU GPL v3 or later. See the LICENSE file for more information.