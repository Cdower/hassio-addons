# Changelog

## [Unreleased]

### Changed

- Updated the Home Assistant base image from 2026.08.0 to 2026.11.0 (Python
  3.13 on Alpine 3.24, as before).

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
