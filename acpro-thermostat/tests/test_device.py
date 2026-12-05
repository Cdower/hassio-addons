"""Tests for discovery, binding and column probing, against a simulated control."""

from __future__ import annotations

import json
import threading
import time
from ipaddress import IPv4Interface
from typing import Any

import pytest

from acpro_thermostat import device as device_module
from acpro_thermostat import protocol
from acpro_thermostat.device import AcProDevice, DeviceError, DeviceInfo

MAC = "502cc6aabbcc"
HOST = "192.168.1.50"
DEVICE_KEY = "St8Vw1Yz4Bc7Ted6"


class FakeControl:
    """A stand-in for the panel: answers the same datagrams over a fake socket."""

    def __init__(
        self,
        *,
        version: int = 1,
        supported: dict[str, int] | None = None,
        strict: bool = True,
        mac: str = MAC,
    ) -> None:
        self.mac = mac
        self.version = version
        self.supported = supported or {"Pow": 1, "Mod": 1, "SetTem": 22}
        # A strict control drops any request naming a column it does not have;
        # a lax one answers with the columns it knows and omits the rest.
        self.strict = strict
        self.bound = False
        self.requests: list[dict[str, Any]] = []

    def _cipher(self, envelope: dict[str, Any]) -> protocol.Cipher:
        if envelope.get("i") == 1 or not self.bound:
            return protocol.generic_cipher(self.version)
        return protocol.make_cipher(DEVICE_KEY, self.version)

    def handle(self, datagram: bytes) -> bytes | None:
        envelope = protocol.parse_envelope(datagram)
        if envelope.get("t") == "scan":
            return self._reply(protocol.generic_cipher(self.version), self._scan_pack())

        cipher = self._cipher(envelope)
        request = cipher.decrypt(envelope["pack"], envelope.get("tag"))
        self.requests.append(request)

        if request.get("t") == "bind":
            self.bound = True
            return self._reply(
                protocol.generic_cipher(self.version),
                {"t": "bindok", "mac": self.mac, "key": DEVICE_KEY},
            )

        device_cipher = protocol.make_cipher(DEVICE_KEY, self.version)
        if request.get("t") == "status":
            return self._status(device_cipher, request["cols"])
        if request.get("t") == "cmd":
            return self._command(device_cipher, request)
        return None

    def _status(self, cipher: protocol.Cipher, columns: list[str]) -> bytes | None:
        unknown = [name for name in columns if name not in self.supported]
        if unknown and self.strict:
            return None
        known = [name for name in columns if name in self.supported]
        return self._reply(
            cipher,
            {"t": "dat", "mac": self.mac, "cols": known, "dat": [self.supported[c] for c in known]},
        )

    def _command(self, cipher: protocol.Cipher, request: dict[str, Any]) -> bytes:
        accepted = [name for name in request["opt"] if name in self.supported]
        for name, value in zip(request["opt"], request["p"], strict=True):
            if name in self.supported:
                self.supported[name] = value
        return self._reply(
            cipher,
            {
                "t": "res",
                "mac": self.mac,
                "opt": accepted,
                "val": [self.supported[name] for name in accepted],
            },
        )

    def _scan_pack(self) -> dict[str, Any]:
        return {
            "t": "dev",
            "mac": self.mac,
            "name": "Hallway",
            "brand": "acpro",
            "model": "WK-010WD1",
            "ver": "V1.2.1",
        }

    def _reply(self, cipher: protocol.Cipher, pack: dict[str, Any]) -> bytes:
        encoded, tag = cipher.encrypt(pack)
        envelope: dict[str, Any] = {"t": "pack", "i": 1, "uid": 0, "cid": self.mac, "pack": encoded}
        if tag is not None:
            envelope["tag"] = tag
        return json.dumps(envelope).encode()


class FakeTransport:
    """Implements the bits of :class:`Transport` the code under test uses."""

    def __init__(
        self,
        control: FakeControl,
        *,
        host: str = HOST,
        others: dict[str, FakeControl] | None = None,
    ) -> None:
        self.control = control
        self.host = host
        #: Every device on the pretend network, by address.
        self.devices = {host: control, **(others or {})}
        self.sent: list[str] = []
        self.pauses = 0
        self.stopping = False
        self._inbox: list[tuple[bytes, tuple[str, int]]] = []

    def send(self, datagram: bytes, address: tuple[str, int]) -> None:
        self.sent.append(address[0])
        # Like the real thing, a device only hears what is sent to it.
        device = self.devices.get(address[0])
        if device is None:
            return
        reply = device.handle(datagram)
        if reply is not None:
            self._inbox.append((reply, address))

    def pause(self, _seconds: float) -> None:
        self.pauses += 1

    def collect(self, _duration: float):
        while self._inbox:
            yield self._inbox.pop(0)

    def request(self, datagram: bytes, address: tuple[str, int], *, retries: int = 3):
        device = self.devices.get(address[0])
        reply = device.handle(datagram) if device is not None else None
        if reply is None:
            raise DeviceError(f"No usable reply from {address[0]}:{address[1]}")
        return protocol.parse_envelope(reply)

    def close(self) -> None:
        pass


@pytest.fixture(name="control")
def control_fixture() -> FakeControl:
    return FakeControl(
        supported={
            "Pow": 1,
            "Mod": 1,
            "SetTem": 22,
            "TemUn": 0,
            "TemRec": 0,
            "WdSpd": 0,
            "TemSen": 61,
            "Lig": 1,
        }
    )


def _bound(control: FakeControl) -> AcProDevice:
    transport = FakeTransport(control)
    info = device_module.discover(transport, targets=[HOST])[0]
    return device_module.bind(transport, info)


@pytest.mark.parametrize("version", [1, 2])
def test_discovery_detects_the_encryption_scheme(version: int) -> None:
    control = FakeControl(version=version)

    found = device_module.discover(FakeTransport(control), targets=[HOST])

    assert len(found) == 1
    assert found[0].mac == MAC
    assert found[0].name == "Hallway"
    assert found[0].model == "WK-010WD1"
    assert found[0].host == HOST
    assert found[0].encryption_version == version


def test_discovery_returns_nothing_when_no_control_answers() -> None:
    class Silent(FakeTransport):
        def send(self, datagram: bytes, address: tuple[str, int]) -> None:
            pass

    assert device_module.discover(Silent(FakeControl()), targets=[HOST]) == []


def test_discovery_finds_the_control_among_many_addresses(control: FakeControl) -> None:
    transport = FakeTransport(control)
    targets = [f"192.168.1.{last}" for last in range(1, 255)]

    found = device_module.discover(transport, targets=targets)

    assert [info.host for info in found] == [HOST]
    assert transport.sent == targets
    # The probes are spaced out rather than sent in one burst.
    assert transport.pauses == len(targets) - 1


def test_discovery_survives_addresses_it_cannot_send_to(
    control: FakeControl, caplog: pytest.LogCaptureFixture
) -> None:
    class Patchy(FakeTransport):
        def send(self, datagram: bytes, address: tuple[str, int]) -> None:
            if address[0] != self.host:
                raise OSError("Network is unreachable")
            super().send(datagram, address)

    targets = ["192.168.1.1", "192.168.1.2", HOST]

    found = device_module.discover(Patchy(control), targets=targets)

    assert [info.host for info in found] == [HOST]
    # One line for the lot, not one per address.
    warnings = [record for record in caplog.records if record.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "2 of 3 addresses" in warnings[0].getMessage()


def test_sweep_covers_the_hosts_network_but_not_the_host() -> None:
    addresses = device_module.sweep_addresses([IPv4Interface("192.168.1.10/24")])

    assert len(addresses) == 253
    assert addresses[0] == "192.168.1.1"
    assert addresses[-1] == "192.168.1.254"
    assert "192.168.1.10" not in addresses
    # Neither the network address nor the broadcast address is a host.
    assert "192.168.1.0" not in addresses
    assert "192.168.1.255" not in addresses


def test_sweep_of_a_large_network_stays_near_the_host(caplog: pytest.LogCaptureFixture) -> None:
    addresses = device_module.sweep_addresses([IPv4Interface("10.0.5.20/16")])

    assert len(addresses) == device_module.SWEEP_LIMIT - 1
    assert addresses[0] == "10.0.4.1"
    assert addresses[-1] == "10.0.5.254"
    assert "device_host" in caplog.text


def test_sweep_covers_every_interface_within_the_limit(caplog: pytest.LogCaptureFixture) -> None:
    interfaces = [IPv4Interface("192.168.1.10/24"), IPv4Interface("192.168.2.10/24")]

    addresses = device_module.sweep_addresses(interfaces)

    assert len(addresses) == 253 * 2
    assert addresses[0] == "192.168.1.1"
    assert addresses[-1] == "192.168.2.254"
    assert caplog.text == ""


def test_sweep_stops_at_the_limit(caplog: pytest.LogCaptureFixture) -> None:
    interfaces = [
        IPv4Interface("192.168.1.10/24"),
        IPv4Interface("192.168.2.10/24"),
        IPv4Interface("192.168.3.10/24"),
    ]

    addresses = device_module.sweep_addresses(interfaces)

    assert len(addresses) == device_module.SWEEP_LIMIT
    assert "192.168.3.1" in addresses
    assert "192.168.3.254" not in addresses
    assert "device_host" in caplog.text


def test_sweep_does_not_repeat_addresses_or_probe_the_hosts_own() -> None:
    # Two addresses on the same network, as with Ethernet and Wi-Fi both up.
    interfaces = [IPv4Interface("192.168.1.10/24"), IPv4Interface("192.168.1.11/24")]

    addresses = device_module.sweep_addresses(interfaces)

    assert len(addresses) == len(set(addresses)) == 252
    assert "192.168.1.10" not in addresses
    assert "192.168.1.11" not in addresses


def test_sweep_of_a_point_to_point_link() -> None:
    assert device_module.sweep_addresses([IPv4Interface("10.9.0.1/31")]) == ["10.9.0.0"]
    assert device_module.sweep_addresses([IPv4Interface("10.9.0.1/32")]) == []
    assert device_module.sweep_addresses([]) == []


def test_binding_yields_a_working_per_device_key(control: FakeControl) -> None:
    device = _bound(control)

    assert device.key == DEVICE_KEY
    assert device.refresh(["Pow"]) == {"Pow": 1}


def test_binding_failure_is_reported() -> None:
    class Refusing(FakeControl):
        def handle(self, datagram: bytes) -> bytes | None:
            envelope = protocol.parse_envelope(datagram)
            if envelope.get("t") == "scan":
                return super().handle(datagram)
            return self._reply(protocol.generic_cipher(self.version), {"t": "bindfail"})

    control = Refusing()
    transport = FakeTransport(control)
    info = device_module.discover(transport, targets=[HOST])[0]

    with pytest.raises(DeviceError, match="refused binding"):
        device_module.bind(transport, info)


def test_probe_keeps_only_the_columns_the_control_answers(control: FakeControl) -> None:
    device = _bound(control)

    supported = device.probe()

    assert supported == ["Pow", "Mod", "SetTem", "TemUn", "TemRec", "WdSpd", "TemSen", "Lig"]
    assert "SwUpDn" not in supported
    assert "Health" not in supported


def test_probe_works_when_the_control_answers_partially() -> None:
    """Firmware that ignores unknown columns instead of dropping the request."""
    control = FakeControl(supported={"Pow": 1, "Mod": 1, "SetTem": 22, "TemSen": 61}, strict=False)
    device = _bound(control)

    assert device.probe() == ["Pow", "Mod", "SetTem", "TemSen"]


def test_probe_reports_a_control_missing_the_essentials() -> None:
    control = FakeControl(supported={"Lig": 1})
    device = _bound(control)

    with pytest.raises(DeviceError, match="required properties"):
        device.probe()


def test_probe_honours_the_ignore_list(control: FakeControl) -> None:
    device = _bound(control)

    assert "Lig" not in device.probe(ignore=["Lig"])


def test_probe_populates_the_initial_state(control: FakeControl) -> None:
    device = _bound(control)
    device.probe()

    assert device.state["SetTem"] == 22
    assert device.state["TemSen"] == 61


def test_apply_writes_and_folds_in_the_acknowledgement(control: FakeControl) -> None:
    device = _bound(control)
    device.probe()

    state = device.apply({"SetTem": 24, "Mod": 4})

    assert state["SetTem"] == 24
    assert state["Mod"] == 4
    assert control.supported["SetTem"] == 24


def test_apply_with_nothing_to_write_is_a_no_op(control: FakeControl) -> None:
    device = _bound(control)
    device.probe()
    before = len(control.requests)

    device.apply({})

    assert len(control.requests) == before


def test_refresh_with_no_probed_columns_stays_quiet(control: FakeControl) -> None:
    device = _bound(control)
    before = len(control.requests)

    assert device.refresh() == {}
    assert len(control.requests) == before


def test_zip_columns_drops_values_that_are_not_numbers() -> None:
    paired = device_module._zip_columns(["Pow", "Mod", "SetTem", "Bogus"], [1, None, 22.0, "nope"])

    assert paired == {"Pow": 1, "SetTem": 22}


def test_zip_columns_tolerates_a_short_reply() -> None:
    assert device_module._zip_columns(["Pow", "Mod"], [1]) == {"Pow": 1}


def test_zip_columns_ignores_a_malformed_reply() -> None:
    assert device_module._zip_columns("Pow", [1]) == {}
    assert device_module._zip_columns(["Pow"], None) == {}


def test_display_name_falls_back_to_the_mac() -> None:
    info = DeviceInfo(mac=MAC, host="192.168.1.50", port=7000)

    assert info.display_name == "AC Pro aabbcc"


def test_transport_request_gives_up_after_retries() -> None:
    class DeadTransport(device_module.Transport):
        def __init__(self) -> None:
            self.attempts = 0
            self._timeout = 0.01
            self._socket = self

        def sendto(self, *_args: Any) -> None:
            self.attempts += 1

        def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
            raise TimeoutError("no reply")

        def settimeout(self, _timeout: float) -> None:
            pass

    transport = DeadTransport()

    with pytest.raises(DeviceError, match="No usable reply"):
        transport.request(b"{}", ("192.168.1.50", 7000), retries=2)

    assert transport.attempts == 2


def test_probe_ignores_duplicates_from_extra_properties(control: FakeControl) -> None:
    """extra_properties may name a column the add-on already knows about."""
    device = _bound(control)

    supported = device.probe(("Pow", "Mod", "SetTem", "Pow", "Lig"))

    assert supported == ["Pow", "Mod", "SetTem", "Lig"]


def test_probe_uses_fewer_retries_than_a_normal_read(control: FakeControl) -> None:
    """A control silently drops requests it cannot answer, so retrying is waste."""
    seen: list[int] = []
    device = _bound(control)
    original = device.transport.request

    def record(datagram: bytes, address: tuple[str, int], *, retries: int = 3):
        seen.append(retries)
        return original(datagram, address, retries=retries)

    device.transport.request = record
    device.probe(("Pow", "Mod", "SetTem"))
    probe_retries = list(seen)
    seen.clear()
    device.refresh()

    assert probe_retries == [device_module.PROBE_RETRIES]
    assert seen == [device_module.DEFAULT_RETRIES]


def test_a_stop_request_ends_the_wait_for_replies() -> None:
    stop = threading.Event()
    timer = threading.Timer(0.1, stop.set)
    with device_module.Transport(timeout=0.2, bind_host="127.0.0.1", stop=stop) as transport:
        timer.start()
        started = time.monotonic()
        found = device_module.discover(transport, targets=["127.0.0.1"], port=9, duration=30)
        elapsed = time.monotonic() - started
    timer.join()

    assert found == []
    assert elapsed < 5


def test_a_stop_request_ends_a_search_between_probes() -> None:
    transport = FakeTransport(FakeControl())
    transport.stopping = True

    found = device_module.discover(transport, targets=["192.168.1.1", "192.168.1.2", HOST])

    assert found == []
    assert transport.sent == []


def test_without_a_stop_request_the_wait_runs_its_course() -> None:
    with device_module.Transport(timeout=0.2, bind_host="127.0.0.1") as transport:
        started = time.monotonic()
        assert list(transport.collect(0.6)) == []
        assert time.monotonic() - started >= 0.55
        assert not transport.stopping
