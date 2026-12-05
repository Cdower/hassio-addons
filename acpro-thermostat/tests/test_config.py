"""Tests for option parsing and MQTT credential resolution."""

from __future__ import annotations

import http.client
import json
import socket
import socketserver
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from ipaddress import IPv4Interface
from pathlib import Path

import pytest

from acpro_thermostat import config
from acpro_thermostat.config import ConfigError, Options


@pytest.fixture(autouse=True)
def _no_supervisor_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test the way an older Supervisor starts the add-on: without a socket."""
    monkeypatch.delenv("SUPERVISOR_SOCKET", raising=False)


def _write(tmp_path: Path, options: dict) -> str:
    path = tmp_path / "options.json"
    path.write_text(json.dumps(options), encoding="utf-8")
    return str(path)


def test_missing_options_file_falls_back_to_defaults(tmp_path: Path) -> None:
    assert config.load_options(str(tmp_path / "absent.json")) == Options()


def test_options_are_coerced_to_their_declared_types(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        {
            "device_host": "192.168.1.50",
            "device_port": "7000",
            "scan_interval": "45",
            "request_timeout": "1.5",
            "mqtt_ssl": 1,
            "extra_properties": ["Health"],
        },
    )

    options = config.load_options(path)

    assert options.device_host == "192.168.1.50"
    assert options.device_port == 7000
    assert options.scan_interval == 45
    assert options.request_timeout == 1.5
    assert options.mqtt_ssl is True
    assert options.extra_properties == ["Health"]


def test_blank_and_absent_options_keep_their_defaults(tmp_path: Path) -> None:
    options = config.load_options(_write(tmp_path, {"device_host": None, "scan_interval": None}))

    assert options.device_host == ""
    assert options.scan_interval == 30


def test_nonsense_numbers_do_not_crash_the_add_on(tmp_path: Path) -> None:
    options = config.load_options(_write(tmp_path, {"device_port": "not-a-port"}))

    assert options.device_port == 7000


def test_unusable_options_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "options.json"
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(ConfigError, match="Could not read"):
        config.load_options(str(path))


def test_options_must_be_an_object(tmp_path: Path) -> None:
    path = tmp_path / "options.json"
    path.write_text("[1, 2]", encoding="utf-8")

    with pytest.raises(ConfigError, match="JSON object"):
        config.load_options(str(path))


def test_encryption_version_is_validated(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="encryption_version"):
        config.load_options(_write(tmp_path, {"encryption_version": 5}))


def test_scan_interval_has_a_floor(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="scan_interval"):
        config.load_options(_write(tmp_path, {"scan_interval": 1}))


def test_an_option_the_add_on_no_longer_has_is_ignored(tmp_path: Path) -> None:
    """Installs from before 1.1 still carry ``broadcast_address`` in their options."""
    path = _write(tmp_path, {"broadcast_address": "192.168.1.255", "scan_interval": 45})

    assert config.load_options(path) == Options(scan_interval=45)


def _network_info(*interfaces: dict) -> dict:
    return {
        "interfaces": list(interfaces),
        "docker": {"interface": "hassio", "address": "172.30.32.0/23"},
    }


def _interface(*addresses: str, primary: bool = False, connected: bool = True) -> dict:
    return {
        "interface": "end0",
        "type": "ethernet",
        "enabled": True,
        "connected": connected,
        "primary": primary,
        "ipv4": {"method": "auto", "address": list(addresses), "gateway": "192.168.1.1"},
        "ipv6": None,
    }


def test_host_interfaces_come_from_the_supervisor() -> None:
    info = _network_info(_interface("192.168.1.10/24", primary=True))

    assert config.host_interfaces(info) == [IPv4Interface("192.168.1.10/24")]


def test_the_primary_interface_comes_first() -> None:
    info = _network_info(
        _interface("10.0.0.5/24"),
        _interface("192.168.1.10/24", primary=True),
        _interface("172.16.0.5/24"),
    )

    assert [str(found) for found in config.host_interfaces(info)] == [
        "192.168.1.10/24",
        "10.0.0.5/24",
        "172.16.0.5/24",
    ]


def test_interfaces_that_are_down_or_unusable_are_left_out() -> None:
    info = _network_info(
        _interface("192.168.9.10/24", connected=False),
        {"interface": "wlan0", "connected": True, "primary": False, "ipv4": None},
        _interface("169.254.10.20/16", "127.0.0.1/8", "not-an-address", "192.168.1.10/24"),
        _interface("192.168.1.10/24"),
        "nonsense",
    )

    assert config.host_interfaces(info) == [IPv4Interface("192.168.1.10/24")]


@pytest.mark.parametrize("info", [{}, {"interfaces": None}, {"interfaces": "eth0"}])
def test_an_unexpected_network_answer_yields_no_interfaces(info: dict) -> None:
    assert config.host_interfaces(info) == []


def test_without_a_supervisor_there_are_no_interfaces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)

    assert config.host_interfaces() == []


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_exc: object) -> None:
        pass


def test_the_supervisor_is_asked_with_the_add_ons_token(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str | None]] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> _Response:
        seen.append((request.full_url, request.get_header("Authorization")))
        body = {"result": "ok", "data": _network_info(_interface("192.168.1.10/24"))}
        return _Response(json.dumps(body).encode())

    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    assert config.host_interfaces() == [IPv4Interface("192.168.1.10/24")]
    assert seen == [("http://supervisor/network/info", "Bearer t0ken")]


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.HTTPError("http://supervisor/network/info", 403, "Forbidden", None, None),
        urllib.error.URLError("Name does not resolve"),
        TimeoutError("timed out"),
        # A reply cut short, by a Supervisor that restarts while answering.
        http.client.IncompleteRead(b'{"result": "ok", "da'),
        http.client.BadStatusLine(""),
    ],
)
def test_a_supervisor_that_refuses_is_not_fatal(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def fake_urlopen(request: urllib.request.Request, timeout: float) -> _Response:
        raise failure

    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    assert config.host_interfaces() == []


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'{"result": "ok", "data": []}'])
def test_a_malformed_supervisor_answer_is_not_fatal(
    monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: _Response(body))

    assert config.host_interfaces() == []


class _SocketSupervisor:
    """What the Supervisor is to an add-on: an HTTP server on a unix socket."""

    def __init__(self, path: Path) -> None:
        self.path = str(path)
        #: Method, path and Authorization header of each request received.
        self.requests: list[tuple[str, str, str | None]] = []
        #: ``None`` hangs up on the request without answering it.
        self.status: int | None = 200
        self.body = b"{}"

        supervisor = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                supervisor.requests.append(
                    (self.command, self.path, self.headers.get("Authorization"))
                )
                if supervisor.status is None:
                    return
                self.send_response(supervisor.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(supervisor.body)))
                self.end_headers()
                self.wfile.write(supervisor.body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = socketserver.UnixStreamServer(self.path, Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def answer(self, data: object) -> None:
        self.body = json.dumps({"result": "ok", "data": data}).encode()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()


@pytest.fixture
def supervisor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_SocketSupervisor]:
    """A Supervisor listening on the socket ``SUPERVISOR_SOCKET`` names."""
    server = _SocketSupervisor(tmp_path / "supervisor.sock")
    monkeypatch.setenv("SUPERVISOR_SOCKET", server.path)
    yield server
    server.close()


@pytest.fixture
def tcp_requests(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    """The URL and Authorization header of each request made to ``http://supervisor``."""
    seen: list[tuple[str, str | None]] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> _Response:
        seen.append((request.full_url, request.get_header("Authorization")))
        body = {"result": "ok", "data": _network_info(_interface("192.168.1.10/24"))}
        return _Response(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return seen


def test_the_host_networks_are_asked_for_over_the_supervisor_socket(
    supervisor: _SocketSupervisor,
    tcp_requests: list[tuple[str, str | None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The socket says who is asking, so the token stays out of the request."""
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    supervisor.answer(_network_info(_interface("192.168.7.10/24")))

    assert config.host_interfaces() == [IPv4Interface("192.168.7.10/24")]
    assert supervisor.requests == [("GET", "/network/info", None)]
    assert tcp_requests == []


def test_the_broker_is_asked_for_over_the_supervisor_socket(
    supervisor: _SocketSupervisor,
    tcp_requests: list[tuple[str, str | None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    supervisor.answer(
        {
            "addon": "core_mosquitto",
            "host": "core-mosquitto",
            "port": 1883,
            "ssl": False,
            "protocol": "3.1.1",
            "username": "addons",
            "password": "s3cr3t",
        }
    )

    settings = config.resolve_mqtt(Options())

    assert (settings.host, settings.port) == ("core-mosquitto", 1883)
    assert (settings.username, settings.password) == ("addons", "s3cr3t")
    assert supervisor.requests == [("GET", "/services/mqtt", None)]
    assert tcp_requests == []


def test_the_supervisor_socket_needs_no_token(
    supervisor: _SocketSupervisor, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An add-on that sets ``supervisor_api_tcp: false`` is not handed a token at all."""
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    supervisor.answer(_network_info(_interface("192.168.7.10/24")))

    assert config.host_interfaces() == [IPv4Interface("192.168.7.10/24")]


@pytest.mark.parametrize("left_behind", ["nothing", "a file"])
def test_without_a_socket_the_supervisor_is_asked_over_tcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tcp_requests: list[tuple[str, str | None]],
    left_behind: str,
) -> None:
    path = tmp_path / "supervisor.sock"
    if left_behind == "a file":
        path.write_text("", encoding="utf-8")
    monkeypatch.setenv("SUPERVISOR_SOCKET", str(path))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")

    assert config.host_interfaces() == [IPv4Interface("192.168.1.10/24")]
    assert tcp_requests == [("http://supervisor/network/info", "Bearer t0ken")]


def test_a_socket_nobody_listens_on_is_not_fatal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tcp_requests: list[tuple[str, str | None]],
) -> None:
    """The Supervisor's socket outlives it, so the file can be there with no one behind it."""
    path = tmp_path / "supervisor.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as abandoned:
        abandoned.bind(str(path))
    monkeypatch.setenv("SUPERVISOR_SOCKET", str(path))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")

    assert config.host_interfaces() == []
    assert "Could not read the host's network details from the Supervisor" in caplog.text
    # Not quietly retried the deprecated way: the next attempt uses the socket again.
    assert tcp_requests == []


@pytest.mark.parametrize("status", [401, 403, 500, None])
def test_a_supervisor_that_refuses_on_its_socket_is_not_fatal(
    supervisor: _SocketSupervisor,
    caplog: pytest.LogCaptureFixture,
    tcp_requests: list[tuple[str, str | None]],
    monkeypatch: pytest.MonkeyPatch,
    status: int | None,
) -> None:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    supervisor.status = status
    supervisor.body = b'{"result": "error", "message": "Refused"}'

    assert config.host_interfaces() == []
    assert "Could not read the host's network details from the Supervisor" in caplog.text
    assert tcp_requests == []


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'{"result": "ok", "data": []}'])
def test_a_malformed_answer_on_the_socket_is_not_fatal(
    supervisor: _SocketSupervisor, body: bytes
) -> None:
    supervisor.body = body

    assert config.host_interfaces() == []
    assert supervisor.requests == [("GET", "/network/info", None)]


def test_supervisor_service_supplies_the_broker() -> None:
    settings = config.resolve_mqtt(
        Options(),
        service={
            "host": "core-mosquitto",
            "port": 1883,
            "username": "addons",
            "password": "s3cr3t",
        },
    )

    assert settings.host == "core-mosquitto"
    assert settings.port == 1883
    assert settings.username == "addons"
    assert settings.password == "s3cr3t"
    assert settings.ssl is False


def test_manual_options_override_the_supervisor() -> None:
    settings = config.resolve_mqtt(
        Options(mqtt_host="broker.lan", mqtt_port=8883, mqtt_ssl=True, mqtt_username="me"),
        service={"host": "core-mosquitto", "port": 1883, "username": "addons"},
    )

    assert (settings.host, settings.port, settings.ssl) == ("broker.lan", 8883, True)
    assert settings.username == "me"


def test_no_broker_anywhere_is_an_error() -> None:
    with pytest.raises(ConfigError, match="No MQTT broker configured"):
        config.resolve_mqtt(Options(), service={})


def test_topic_prefixes_come_from_the_options() -> None:
    settings = config.resolve_mqtt(
        Options(mqtt_host="broker.lan", mqtt_topic_prefix="hvac", mqtt_discovery_prefix="ha"),
        service={},
    )

    assert settings.topic_prefix == "hvac"
    assert settings.discovery_prefix == "ha"


def test_device_cache_round_trip(tmp_path: Path) -> None:
    path = str(tmp_path / "device.json")
    options = Options()

    config.save_device_cache(
        "502cc6aabbcc",
        host="192.168.1.50",
        key="St8Vw1Yz4Bc7Ted6",
        encryption_version=2,
        properties=["Pow", "Mod", "SetTem"],
        options=options,
        path=path,
    )

    entry = config.cached_device("502cc6aabbcc", options, path)

    assert entry["host"] == "192.168.1.50"
    assert entry["key"] == "St8Vw1Yz4Bc7Ted6"
    assert entry["encryption_version"] == 2
    assert entry["properties"] == ["Pow", "Mod", "SetTem"]


def test_device_cache_keeps_other_controls(tmp_path: Path) -> None:
    path = str(tmp_path / "device.json")
    options = Options()
    config.save_device_cache(
        "aaaaaaaaaaaa",
        host="192.168.1.50",
        key="key-one-aaaaaaaa",
        encryption_version=1,
        properties=["Pow"],
        options=options,
        path=path,
    )

    config.save_device_cache(
        "bbbbbbbbbbbb",
        host="192.168.1.51",
        key="key-two-bbbbbbbb",
        encryption_version=1,
        properties=["Pow"],
        options=options,
        path=path,
    )

    assert set(config.load_device_cache(path)) == {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}
    assert config.known_hosts(path) == ["192.168.1.50", "192.168.1.51"]


def test_known_hosts_skips_entries_without_an_address(tmp_path: Path) -> None:
    """A cache written before 1.1 has the key but not where the control was."""
    path = tmp_path / "device.json"
    path.write_text(
        json.dumps(
            {
                "502cc6aabbcc": {"key": "St8Vw1Yz4Bc7Ted6", "properties": ["Pow"]},
                "aaaaaaaaaaaa": {"key": "key-one-aaaaaaaa", "host": "192.168.1.60"},
                "bbbbbbbbbbbb": {"key": "key-two-bbbbbbbb", "host": "192.168.1.60"},
                "cccccccccccc": {"key": "key-333-cccccccc", "host": 5},
                "dddddddddddd": "nonsense",
                "eeeeeeeeeeee": {"key": "key-555-eeeeeeee", "host": "not an address"},
                "ffffffffffff": {"key": "key-666-ffffffff", "host": "192.168.1.61\u0000"},
            }
        ),
        encoding="utf-8",
    )

    assert config.known_hosts(str(path)) == ["192.168.1.60"]


def test_known_macs_are_the_controls_with_a_key(tmp_path: Path) -> None:
    path = tmp_path / "device.json"
    path.write_text(
        json.dumps(
            {
                "502cc6aabbcc": {"key": "St8Vw1Yz4Bc7Ted6", "properties": ["Pow"]},
                "aaaaaaaaaaaa": {"key": "key-one-aaaaaaaa", "host": "192.168.1.60"},
                "bbbbbbbbbbbb": {"host": "192.168.1.61"},
                "cccccccccccc": "nonsense",
            }
        ),
        encoding="utf-8",
    )

    assert config.known_macs(str(path)) == {"502cc6aabbcc", "aaaaaaaaaaaa"}
    assert config.known_macs(str(tmp_path / "absent.json")) == set()


def test_no_cache_means_no_known_hosts(tmp_path: Path) -> None:
    assert config.known_hosts(str(tmp_path / "absent.json")) == []


def test_changing_the_probe_options_discards_cached_capabilities(tmp_path: Path) -> None:
    """Otherwise an edited ignore list would keep publishing the old entities."""
    path = str(tmp_path / "device.json")
    config.save_device_cache(
        "502cc6aabbcc",
        host="192.168.1.50",
        key="St8Vw1Yz4Bc7Ted6",
        encryption_version=1,
        properties=["Pow", "Mod", "SetTem", "Lig"],
        options=Options(),
        path=path,
    )

    entry = config.cached_device("502cc6aabbcc", Options(ignored_properties=["Lig"]), path)

    assert entry["key"] == "St8Vw1Yz4Bc7Ted6"
    assert entry["properties"] == []


def test_reordering_the_probe_options_keeps_the_cache(tmp_path: Path) -> None:
    path = str(tmp_path / "device.json")
    config.save_device_cache(
        "502cc6aabbcc",
        host="192.168.1.50",
        key="St8Vw1Yz4Bc7Ted6",
        encryption_version=1,
        properties=["Pow"],
        options=Options(extra_properties=["A", "B"]),
        path=path,
    )

    entry = config.cached_device("502cc6aabbcc", Options(extra_properties=["B", "A"]), path)

    assert entry["properties"] == ["Pow"]


def test_an_entry_without_a_key_is_not_usable(tmp_path: Path) -> None:
    path = tmp_path / "device.json"
    path.write_text(json.dumps({"502cc6aabbcc": {"properties": ["Pow"]}}), encoding="utf-8")

    assert config.cached_device("502cc6aabbcc", Options(), str(path)) is None


def test_unreadable_device_cache_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "device.json"
    path.write_text("{ broken", encoding="utf-8")

    assert config.load_device_cache(str(path)) == {}
    assert config.cached_device("502cc6aabbcc", Options(), str(path)) is None


def test_a_device_cache_that_is_not_text_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "device.json"
    path.write_bytes(b"\xff\xfe\x00 not UTF-8")

    assert config.load_device_cache(str(path)) == {}
    assert config.known_hosts(str(path)) == []


def test_absent_device_cache_is_empty(tmp_path: Path) -> None:
    assert config.load_device_cache(str(tmp_path / "absent.json")) == {}
