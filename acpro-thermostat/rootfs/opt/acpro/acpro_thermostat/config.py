"""Add-on options, and what the Supervisor tells the add-on about its surroundings."""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .protocol import DEFAULT_PORT

_LOGGER = logging.getLogger(__name__)

OPTIONS_PATH = "/data/options.json"
STATE_PATH = "/data/device.json"

SUPERVISOR_MQTT_URL = "http://supervisor/services/mqtt"
SUPERVISOR_NETWORK_URL = "http://supervisor/network/info"

#: Seconds the Supervisor gets to answer, whichever way it is asked.
SUPERVISOR_TIMEOUT = 10

LOG_LEVELS = {
    "trace": logging.DEBUG,
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "notice": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "fatal": logging.CRITICAL,
}


class ConfigError(Exception):
    """Raised when the add-on cannot work out how it is meant to be configured."""


@dataclass(frozen=True)
class MqttSettings:
    """Where to find the broker, and how to announce ourselves on it."""

    host: str
    port: int = 1883
    username: str = ""
    password: str = ""
    ssl: bool = False
    discovery_prefix: str = "homeassistant"
    topic_prefix: str = "acpro"


@dataclass(frozen=True)
class Options:
    """The add-on's user-facing configuration."""

    device_host: str = ""
    device_port: int = DEFAULT_PORT
    device_name: str = ""
    scan_interval: int = 30
    request_timeout: float = 2.0
    encryption_version: int = 0
    extra_properties: list[str] = field(default_factory=list)
    ignored_properties: list[str] = field(default_factory=list)
    mqtt_host: str = ""
    mqtt_port: int = 0
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_ssl: bool = False
    mqtt_discovery_prefix: str = "homeassistant"
    mqtt_topic_prefix: str = "acpro"
    log_level: str = "info"


def _coerce(value: Any, default: Any) -> Any:
    """Convert an option to the type of its default, leaving blanks alone."""
    if value is None:
        return default
    if isinstance(default, bool):
        return bool(value)
    if isinstance(default, int):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, list):
        return list(value) if isinstance(value, list) else default
    return str(value)


def load_options(path: str = OPTIONS_PATH) -> Options:
    """Read ``options.json``, falling back to defaults for anything absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        _LOGGER.warning("No options file at %s; using defaults", path)
        raw = {}
    except (OSError, json.JSONDecodeError) as err:
        raise ConfigError(f"Could not read {path}: {err}") from err

    if not isinstance(raw, dict):
        raise ConfigError(f"{path} does not contain a JSON object")

    defaults = Options()
    values = {
        name: _coerce(raw.get(name), getattr(defaults, name))
        for name in Options.__dataclass_fields__
    }
    options = Options(**values)

    if options.encryption_version not in (0, 1, 2):
        raise ConfigError(
            f"encryption_version must be 0 (auto), 1 or 2, got {options.encryption_version}"
        )
    if options.scan_interval < 5:
        raise ConfigError("scan_interval must be at least 5 seconds")

    return options


class _UnixHTTPConnection(http.client.HTTPConnection):
    """An HTTP connection made over a unix socket instead of TCP."""

    def __init__(self, path: str, host: str, timeout: float) -> None:
        super().__init__(host, timeout=timeout)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def _supervisor_socket() -> str | None:
    """Return the unix socket the Supervisor listens on for this add-on, if it has one.

    A Supervisor from 2026.11.1 on mounts one into the add-on and names it in
    ``SUPERVISOR_SOCKET``. An older one sets nothing, and neither does a newer
    one for an add-on whose slug makes the path too long for a socket.
    """
    path = os.environ.get("SUPERVISOR_SOCKET")
    return path if path and Path(path).is_socket() else None


def _read_over_socket(path: str, url: str) -> bytes:
    """Return the body of the Supervisor's answer to ``url``, asked over its socket.

    The socket is this add-on's alone, which is how the Supervisor knows who
    is asking: it never reads a token here, so none is sent.
    """
    target = urllib.parse.urlsplit(url)
    connection = _UnixHTTPConnection(path, target.netloc, SUPERVISOR_TIMEOUT)
    try:
        connection.request("GET", target.path)
        response = connection.getresponse()
        if not 200 <= response.status < 300:
            # What urlopen() raises for the same answer over TCP.
            raise urllib.error.HTTPError(
                url, response.status, response.reason, response.headers, None
            )
        return response.read()
    finally:
        connection.close()


def _read_over_tcp(url: str, token: str) -> bytes:
    """Return the body of the Supervisor's answer to ``url``, asked with the add-on's token."""
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    # Only ever called with the fixed http:// constants above, never user input.
    with urllib.request.urlopen(request, timeout=SUPERVISOR_TIMEOUT) as response:  # nosec B310
        return response.read()


def _supervisor_get(url: str, what: str) -> dict[str, Any] | None:
    """Return the ``data`` member of a Supervisor API response, or ``None``.

    The Supervisor's unix socket is used when the add-on was given one. Calling
    ``http://supervisor`` with ``SUPERVISOR_TOKEN`` is how it was done before
    there was a socket; the Supervisor now logs that as deprecated, so it is
    kept only for a Supervisor that offers nothing else. A request that fails
    on the socket is not repeated over TCP.
    """
    socket_path = _supervisor_socket()
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not socket_path and not token:
        return None

    try:
        body = _read_over_socket(socket_path, url) if socket_path else _read_over_tcp(url, token)
        payload = json.loads(body.decode("utf-8"))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as err:
        # HTTPException is what a reply cut short raises, by a Supervisor that
        # restarts while answering for one; urllib does not wrap it.
        if socket_path:
            _LOGGER.warning(
                "Could not read %s from the Supervisor over %s: %s", what, socket_path, err
            )
        else:
            _LOGGER.warning("Could not read %s from the Supervisor: %s", what, err)
        return None

    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else None


def _supervisor_mqtt() -> dict[str, Any] | None:
    """Ask the Supervisor for the broker details of the MQTT service."""
    return _supervisor_get(SUPERVISOR_MQTT_URL, "MQTT service details")


def host_interfaces(info: dict[str, Any] | None = None) -> list[ipaddress.IPv4Interface]:
    """Return the IPv4 addresses, with their prefixes, of the Home Assistant host.

    The add-on has a network of its own rather than the host's, so it cannot
    see which networks the host is on; the Supervisor can. The primary
    interface comes first. Loopback and link-local addresses are left out, as
    is anything the Supervisor reports as down.
    """
    if info is None:
        info = _supervisor_get(SUPERVISOR_NETWORK_URL, "the host's network details")
    interfaces = (info or {}).get("interfaces")
    if not isinstance(interfaces, list):
        return []

    primary: list[ipaddress.IPv4Interface] = []
    others: list[ipaddress.IPv4Interface] = []
    for interface in interfaces:
        if not isinstance(interface, dict) or not interface.get("connected"):
            continue
        ipv4 = interface.get("ipv4")
        addresses = ipv4.get("address") if isinstance(ipv4, dict) else None
        for address in addresses if isinstance(addresses, list) else []:
            try:
                parsed = ipaddress.IPv4Interface(address)
            except ValueError:
                continue
            if parsed.is_loopback or parsed.is_link_local:
                continue
            (primary if interface.get("primary") else others).append(parsed)

    return list(dict.fromkeys(primary + others))


def resolve_mqtt(options: Options, service: dict[str, Any] | None = None) -> MqttSettings:
    """Combine the Supervisor's MQTT service with any manual overrides.

    Anything set in the add-on options wins, so a broker outside Home Assistant
    can be used without disabling the Mosquitto add-on.
    """
    if service is None and not options.mqtt_host:
        service = _supervisor_mqtt()
    service = service or {}

    host = options.mqtt_host or str(service.get("host") or "")
    if not host:
        raise ConfigError(
            "No MQTT broker configured. Install the Mosquitto broker add-on, or set "
            "mqtt_host in this add-on's configuration."
        )

    port = options.mqtt_port or int(service.get("port") or 1883)
    username = options.mqtt_username or str(service.get("username") or "")
    password = options.mqtt_password or str(service.get("password") or "")
    ssl = options.mqtt_ssl or bool(service.get("ssl"))

    return MqttSettings(
        host=host,
        port=port,
        username=username,
        password=password,
        ssl=ssl,
        discovery_prefix=options.mqtt_discovery_prefix,
        topic_prefix=options.mqtt_topic_prefix,
    )


def load_device_cache(path: str | None = None) -> dict[str, Any]:
    """Return what earlier runs learned about each control, keyed by MAC."""
    path = path or STATE_PATH
    try:
        with open(path, encoding="utf-8") as handle:
            cached = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        # ValueError covers both JSON that does not parse and bytes that are
        # not UTF-8.
        _LOGGER.warning("Ignoring unreadable device cache at %s: %s", path, err)
        return {}
    return cached if isinstance(cached, dict) else {}


def save_device_cache(
    mac: str,
    *,
    host: str,
    key: str,
    encryption_version: int,
    properties: list[str],
    options: Options,
    path: str | None = None,
) -> None:
    """Remember a control's address, key and capabilities so a restart is quick.

    Binding is cheap but probing is not: a control that ignores requests naming
    a column it lacks costs a timeout per probe, which adds up to a slow start.
    The address lets the next start ask the control directly instead of
    searching the network for it.
    """
    path = path or STATE_PATH
    cached = load_device_cache(path)
    cached[mac] = {
        "host": host,
        "key": key,
        "encryption_version": encryption_version,
        "properties": properties,
        "probe_signature": probe_signature(options),
    }
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(cached, handle)
    except OSError as err:
        _LOGGER.warning("Could not write the device cache at %s: %s", path, err)


def known_hosts(path: str | None = None) -> list[str]:
    """Return the addresses earlier runs found a control at."""
    hosts: list[str] = []
    for entry in load_device_cache(path).values():
        host = entry.get("host") if isinstance(entry, dict) else None
        if not isinstance(host, str) or host in hosts:
            continue
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            # Only ever written from the address a reply came from, so anything
            # else is a damaged or hand-edited cache.
            continue
        hosts.append(host)
    return hosts


def known_macs(path: str | None = None) -> set[str]:
    """Return the MACs of the controls earlier runs paired with."""
    return {
        mac
        for mac, entry in load_device_cache(path).items()
        if isinstance(entry, dict) and entry.get("key")
    }


def probe_signature(options: Options) -> list[list[str]]:
    """Identify the options that decide which columns get probed.

    Cached capabilities are only reused while this matches, so editing
    ``extra_properties`` or ``ignored_properties`` re-probes rather than
    silently keeping the old answer.
    """
    return [sorted(options.extra_properties), sorted(options.ignored_properties)]


def cached_device(mac: str, options: Options, path: str | None = None) -> dict[str, Any] | None:
    """Return the usable cache entry for ``mac``, or ``None`` if there is none."""
    entry = load_device_cache(path).get(mac)
    if not isinstance(entry, dict) or not entry.get("key"):
        return None
    if entry.get("probe_signature") != probe_signature(options):
        _LOGGER.info("Probe options changed since %s was cached; probing again", mac)
        return {**entry, "properties": []}
    return entry


def configure_logging(level: str) -> None:
    """Set up logging at the level named in the add-on options."""
    logging.basicConfig(
        level=LOG_LEVELS.get(level.lower(), logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
