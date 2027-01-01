# Changelog

## [Unreleased]

### Changed

- The MQTT broker and the host's networks are now asked for over the unix
  socket the Supervisor gives each add-on, rather than over `http://supervisor`
  with the add-on's token, which the Supervisor has deprecated and logs a
  warning about. A Supervisor too old to offer a socket is still asked the
  earlier way.

## [1.1.0] - 2027-01-01

### Security

- The add-on no longer runs on the host's network. It now lives on Home
  Assistant's internal add-on network and opens no ports, so nothing on the
  LAN can connect to it and it cannot reach services that listen only on the
  host. Together with the AppArmor profile below this takes its security
  rating from 4 to 8, the highest there is.
- The add-on now ships its own AppArmor profile. It cannot use any of the
  Linux capabilities a container normally gets, cannot mount anything, cannot
  change the files its image ships, and cannot run anything from `/data` or
  `/tmp`.

### Changed

- The panel is no longer found by broadcast, which does not leave the add-on
  network. With `device_host` empty the add-on asks the address it last found
  the panel at and, if that stays silent or on a first start, every address on
  the networks the Home Assistant host is connected to. Nothing needs setting
  for a panel on the same network as Home Assistant.
- **Before updating**, set `device_host` to the panel's address if any of
  these is true, because the search will not reach the panel and the
  broadcast that used to is gone: the panel is on another subnet or VLAN;
  Home Assistant's network is larger than 510 addresses (a /23); or the host
  reaches the LAN through a bridge or a bond, which the Supervisor does not
  report (some Home Assistant Supervised installs). In the last two cases
  the log says so.
- A search that finds nothing is repeated after five minutes, then less and
  less often, down to every half hour. The address the panel was last at is
  asked every thirty seconds throughout.
- Once paired with a panel the add-on keeps to it. Another device that speaks
  the same protocol is only used if a search finds no paired panel, and one
  that has been given the panel's old address is not taken for the panel.
- The panel's address is now kept in the add-on's cache next to its pairing
  key, so a restart asks the panel directly instead of searching for it. A
  cache from an earlier version is still used and gains the address on the
  first start.
- The service is now registered under s6-overlay's `user-bundles.d`, which
  ends the deprecation warning at start-up and stops s6-overlay writing to
  `/etc` on every start.
- Updated the Home Assistant base image from 3.13-alpine3.24-2026.08.0 to 3.13-alpine3.24-2026.11.1.
- Updated the Python packages the add-on ships: cryptography 50.0.2 to 51.0.1.

### Removed

- The `broadcast_address` option, which has nothing left to do. A value still
  stored from an earlier version is ignored; the Supervisor notes in its log
  that the option no longer exists.

## [1.0.1] - 2026-11-24

### Changed

- Updated cryptography from 50.0.0 to 50.0.2 and paho-mqtt from 2.1.0 to
  2.2.0.
- The add-on's Python dependencies (cryptography and paho-mqtt) are now
  declared in `pyproject.toml` and pinned, hashes included, in `uv.lock`; the
  image build installs exactly that with [uv](https://docs.astral.sh/uv/)
  instead of `pip install -r requirements.txt`. The packages CI needs for the
  test suite live in a separate `test` dependency group that never reaches
  the image. No change to what the add-on ships or does.

## 1.0.0

First release.

- Discovers the AC Pro X/XB-Series smart communicating control (SKU 85432,
  OEM model WK-010WD1) on the local network and pairs with it, with no cloud
  account or vendor app involved.
- Speaks both encryption schemes used by the panel's firmware (AES-128-ECB
  and AES-128-GCM) and detects which one is in use.
- Asks the panel which functions it has and publishes only those, as a
  `climate` entity plus a temperature sensor and switches, over MQTT
  discovery.
- Converts setpoints between the protocol's Celsius-plus-half-step encoding
  and the scale the panel displays, and republishes discovery when that scale
  changes.
- Reads the broker details from the Supervisor's MQTT service, with manual
  overrides for an external broker.
- Marks entities unavailable after repeated failed reads, and rediscovers the
  panel if it stops answering.
