"""Tests for the poll/command loop and its availability policy."""

from __future__ import annotations

import json
import logging
import threading
import time
from ipaddress import IPv4Interface
from pathlib import Path

import pytest

from acpro_thermostat import __main__ as main_module
from acpro_thermostat import config
from acpro_thermostat.config import Options
from acpro_thermostat.device import DeviceError
from test_device import DEVICE_KEY, HOST, MAC, FakeControl, FakeTransport


class StubBridge:
    """Drives :func:`_serve` through a scripted sequence of poll results."""

    def __init__(self, results: list[bool], commands: list[bool] | None = None) -> None:
        self._results = list(results)
        self._commands = list(commands or [])
        self.availability: list[bool] = []
        self.polls = 0
        self.drains = 0
        self.stop: threading.Event | None = None

    def drain_commands(self, timeout: float) -> bool:
        self.drains += 1
        if self._commands:
            return self._commands.pop(0)
        assert self.stop is not None
        if not self._results:
            # The script is spent; end the loop from where the real bridge
            # would be waiting rather than letting it poll again.
            self.stop.set()
            return False
        # The real bridge blocks on its command queue for the timeout, and the
        # poll loop relies on that to pace itself.
        time.sleep(min(timeout, 0.01))
        return False

    def poll(self) -> bool:
        self.polls += 1
        assert self._results, "the poll loop ran past the end of the script"
        return self._results.pop(0)

    def publish_availability(self, available: bool) -> None:
        self.availability.append(available)


def _serve(bridge: StubBridge, scan_interval: float = 0.02) -> None:
    stop = threading.Event()
    bridge.stop = stop
    main_module._serve(bridge, Options(scan_interval=scan_interval), stop)


def test_a_single_failed_poll_does_not_flap_availability() -> None:
    bridge = StubBridge([False, True])

    _serve(bridge)

    assert bridge.availability == []


def test_repeated_failures_mark_the_device_unavailable_once() -> None:
    bridge = StubBridge([False, False, False, False])

    _serve(bridge)

    assert bridge.availability == [False]


def test_recovery_marks_the_device_available_again() -> None:
    bridge = StubBridge([False, False, False, True])

    _serve(bridge)

    assert bridge.availability == [False, True]


def test_a_run_of_failures_forces_rediscovery() -> None:
    bridge = StubBridge([False] * main_module.FAILURES_BEFORE_UNAVAILABLE * 2)

    with pytest.raises(DeviceError, match="rediscovering"):
        _serve(bridge)


def test_a_command_cuts_the_polling_interval_short() -> None:
    """Without this the dashboard would show the old value for a whole interval."""
    bridge = StubBridge([True, True], commands=[False, True])

    started = time.monotonic()
    _serve(bridge, scan_interval=30)
    elapsed = time.monotonic() - started

    # Two polls happened despite a 30 second interval, because the queued
    # command interrupted the wait after the first one.
    assert bridge.polls >= 2
    assert elapsed < 5


def test_stopping_ends_the_loop() -> None:
    bridge = StubBridge([True, True])
    stop = threading.Event()
    bridge.stop = stop
    stop.set()

    main_module._serve(bridge, Options(), stop)

    assert bridge.polls == 0


def test_waiting_to_retry_returns_at_once_when_stopping() -> None:
    stop = threading.Event()
    stop.set()

    main_module._wait_before_retry(stop)  # would otherwise block for RETRY_SECONDS


# --- finding the control ----------------------------------------------------

LAN = [IPv4Interface("192.168.1.10/24")]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _locator(
    options: Options | None = None,
    *,
    known: list[str] | None = None,
    interfaces: list[IPv4Interface] | None = None,
    clock: Clock | None = None,
) -> main_module.Locator:
    return main_module.Locator(
        options or Options(),
        clock=clock or Clock(),
        known=lambda: list(known or []),
        interfaces=lambda: LAN if interfaces is None else interfaces,
    )


def test_a_configured_host_is_the_only_address_probed() -> None:
    locator = _locator(Options(device_host="192.168.7.7"), known=["192.168.1.50"])

    assert list(locator.rounds()) == [["192.168.7.7"]]
    assert locator.retry_delay() == main_module.RETRY_SECONDS


def test_with_nothing_remembered_the_hosts_network_is_searched() -> None:
    rounds = list(_locator().rounds())

    # The search is sent twice, so one lost datagram does not cost minutes.
    assert len(rounds) == 2
    assert rounds[0] == rounds[1]
    assert len(rounds[0]) == 253
    assert "192.168.1.50" in rounds[0]


def test_the_last_known_address_is_asked_before_searching() -> None:
    locator = _locator(known=["192.168.1.50"])
    rounds = locator.rounds()

    assert next(rounds) == ["192.168.1.50"]
    assert not locator.searched
    # Only when that stays silent does the search follow. It asks the known
    # address again, first: the one datagram it was sent may have been lost.
    search = next(rounds)
    assert locator.searched
    assert len(search) == 253
    assert search[0] == "192.168.1.50"
    assert search.count("192.168.1.50") == 1


def test_no_search_is_started_when_the_known_address_answers() -> None:
    asked: list[str] = []

    def interfaces() -> list[IPv4Interface]:
        asked.append("supervisor")
        return LAN

    locator = main_module.Locator(
        Options(), clock=Clock(), known=lambda: ["192.168.1.50"], interfaces=interfaces
    )

    assert next(locator.rounds()) == ["192.168.1.50"]
    assert asked == []


def test_searches_are_spaced_out_while_the_control_stays_missing() -> None:
    clock = Clock()
    locator = _locator(clock=clock)

    assert len(list(locator.rounds())) == 2
    # Nothing to ask again until the next search is due, so wait for that.
    assert locator.retry_delay() == main_module.SWEEP_INTERVAL_SECONDS

    clock.now += 60
    assert list(locator.rounds()) == []
    assert locator.retry_delay() == main_module.SWEEP_INTERVAL_SECONDS - 60

    clock.now += main_module.SWEEP_INTERVAL_SECONDS
    assert len(list(locator.rounds())) == 2


def test_a_remembered_address_is_retried_at_the_normal_pace() -> None:
    clock = Clock()
    locator = _locator(known=["192.168.1.50"], clock=clock)

    assert len(list(locator.rounds())) == 3
    assert locator.retry_delay() == main_module.RETRY_SECONDS

    clock.now += main_module.RETRY_SECONDS
    assert list(locator.rounds()) == [["192.168.1.50"]]


def test_an_address_that_answered_is_remembered_without_the_cache() -> None:
    """A control that was found but could not be bound is asked again directly."""
    clock = Clock()
    locator = _locator(clock=clock)
    list(locator.rounds())

    locator.seen("192.168.1.50")
    clock.now += main_module.RETRY_SECONDS

    assert next(locator.rounds()) == ["192.168.1.50"]
    assert locator.retry_delay() == main_module.RETRY_SECONDS


def test_a_control_that_was_found_and_then_lost_is_looked_for_again_soon() -> None:
    """The search that found it must not hold up looking for it once it is lost."""
    clock = Clock()
    locator = _locator(clock=clock)
    rounds = locator.rounds()
    next(rounds)
    locator.seen("192.168.1.50")
    locator.connected()

    # The session ran for a while and then the control stopped answering,
    # well inside the interval that spaces out fruitless searches.
    clock.now += 60

    assert locator.retry_delay() == main_module.RETRY_SECONDS
    again = list(locator.rounds())
    # Its last address first, then the network at once: it may have moved.
    assert again[0] == ["192.168.1.50"]
    assert len(again) == 3
    assert len(again[1]) == 253

    # Still missing, so from here on searches are spaced out again.
    clock.now += main_module.RETRY_SECONDS
    assert list(locator.rounds()) == [["192.168.1.50"]]


def test_a_control_that_answers_but_will_not_connect_does_not_bring_searches_closer() -> None:
    """Only a session that came up lets the next search start straight away.

    Otherwise a control that answers discovery and then refuses to bind, on a
    link that also loses the odd datagram, has the network searched on every
    other attempt.
    """
    clock = Clock()
    locator = _locator(clock=clock)
    assert len(list(locator.rounds())) == 2
    locator.seen("192.168.1.50")

    for _attempt in range(5):
        clock.now += main_module.RETRY_SECONDS
        # Whether or not the control answers this time, only it is asked.
        assert list(locator.rounds()) == [["192.168.1.50"]]
        assert not locator.searched
        assert locator.retry_delay() == main_module.RETRY_SECONDS

    clock.now += main_module.SWEEP_INTERVAL_SECONDS
    assert len(list(locator.rounds())) == 3
    assert locator.searched


def test_fruitless_searches_grow_further_apart() -> None:
    clock = Clock()
    locator = _locator(clock=clock)
    waits = []

    for _search in range(6):
        assert len(list(locator.rounds())) == 2
        waits.append(locator.retry_delay())
        # One second short of that, it is still too early.
        clock.now += waits[-1] - 1
        assert list(locator.rounds()) == []
        clock.now += 1

    assert waits == [300, 600, 1200, 1800, 1800, 1800]
    assert waits[0] == main_module.SWEEP_INTERVAL_SECONDS
    assert waits[-1] == main_module.SWEEP_INTERVAL_MAX_SECONDS


def test_a_session_puts_searches_back_to_their_first_spacing() -> None:
    clock = Clock()
    locator = _locator(clock=clock)
    for _search in range(3):
        list(locator.rounds())
        clock.now += locator.retry_delay()

    locator.seen("192.168.1.50")
    locator.connected()
    assert len(list(locator.rounds())) == 3
    clock.now += main_module.SWEEP_INTERVAL_SECONDS
    assert len(list(locator.rounds())) == 3


def test_an_unhelpful_supervisor_is_asked_again_soon(caplog: pytest.LogCaptureFixture) -> None:
    locator = _locator(interfaces=[])

    assert list(locator.rounds()) == []
    assert not locator.searched
    assert "device_host" in caplog.text
    # Nothing can be done until the add-on is told where the control is.
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    # No search was made, so there is none to space the next one out from.
    assert locator.retry_delay() == main_module.RETRY_SECONDS


def test_an_unhelpful_supervisor_matters_less_with_an_address_to_ask(
    caplog: pytest.LogCaptureFixture,
) -> None:
    locator = _locator(known=["192.168.1.50"], interfaces=[])

    with caplog.at_level(logging.WARNING):
        assert list(locator.rounds()) == [["192.168.1.50"]]
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


@pytest.fixture(name="cache")
def cache_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "device.json"
    monkeypatch.setattr(config, "STATE_PATH", str(path))
    return path


def _control() -> FakeControl:
    return FakeControl(supported={"Pow": 1, "Mod": 1, "SetTem": 22, "TemSen": 61}, strict=False)


def test_the_control_is_found_by_searching_and_then_remembered(cache: Path) -> None:
    transport = FakeTransport(_control())
    locator = _locator()

    device = main_module._connect_device(Options(), transport, locator)

    assert device.info.host == HOST
    assert device.properties == ["Pow", "Mod", "SetTem", "TemSen"]
    assert json.loads(cache.read_text())[MAC]["host"] == HOST
    assert config.known_hosts(str(cache)) == [HOST]


def test_no_answer_anywhere_is_reported(cache: Path) -> None:
    transport = FakeTransport(_control(), host="192.168.99.50")

    with pytest.raises(DeviceError, match="No AC Pro control answered"):
        main_module._connect_device(Options(), transport, _locator())

    # Every address was asked, twice over.
    assert len(transport.sent) == 253 * 2


def test_a_control_that_moved_is_found_again_and_its_address_updated(cache: Path) -> None:
    control = _control()
    control.bound = True
    cache.write_text(
        json.dumps(
            {
                MAC: {
                    "host": "192.168.1.99",
                    "key": DEVICE_KEY,
                    "encryption_version": 1,
                    "properties": ["Pow", "Mod", "SetTem"],
                    "probe_signature": config.probe_signature(Options()),
                }
            }
        ),
        encoding="utf-8",
    )
    transport = FakeTransport(control)

    device = main_module._connect_device(Options(), transport, _locator(known=["192.168.1.99"]))

    # The old address was tried first, then the network searched.
    assert transport.sent[0] == "192.168.1.99"
    assert device.info.host == HOST
    # The stored key and columns were reused rather than binding again...
    assert not any(request.get("t") == "bind" for request in control.requests)
    # ...and the new address is what the next start will ask first.
    assert json.loads(cache.read_text())[MAC]["host"] == HOST


def test_a_cache_from_before_addresses_were_stored_gains_one(cache: Path) -> None:
    control = _control()
    control.bound = True
    cache.write_text(
        json.dumps(
            {
                MAC: {
                    "key": DEVICE_KEY,
                    "encryption_version": 1,
                    "properties": ["Pow", "Mod", "SetTem"],
                    "probe_signature": config.probe_signature(Options()),
                }
            }
        ),
        encoding="utf-8",
    )

    device = main_module._connect_device(Options(), FakeTransport(control), _locator())

    assert device.properties == ["Pow", "Mod", "SetTem"]
    assert not any(request.get("t") == "bind" for request in control.requests)
    assert json.loads(cache.read_text())[MAC]["host"] == HOST


STRANGER = "0007a8112233"


def _stranger() -> FakeControl:
    """Another make of air conditioner that speaks the same protocol."""
    return FakeControl(supported={"Pow": 1, "Mod": 1, "SetTem": 22}, strict=False, mac=STRANGER)


def _paired(cache: Path, mac: str = MAC, *, host: str | None = None) -> None:
    entry = {
        "key": DEVICE_KEY,
        "encryption_version": 1,
        "properties": ["Pow", "Mod", "SetTem"],
        "probe_signature": config.probe_signature(Options()),
    }
    if host:
        entry["host"] = host
    cache.write_text(json.dumps({mac: entry}), encoding="utf-8")


def test_another_device_at_the_controls_old_address_is_not_mistaken_for_it(cache: Path) -> None:
    """After a power cut the router may hand the panel's address to something else."""
    control = _control()
    control.bound = True
    stranger = _stranger()
    _paired(cache, host="192.168.1.99")
    transport = FakeTransport(control, others={"192.168.1.99": stranger})

    device = main_module._connect_device(Options(), transport, _locator(known=["192.168.1.99"]))

    assert device.info.mac == MAC
    assert device.info.host == HOST
    assert stranger.requests == []
    assert json.loads(cache.read_text())[MAC]["host"] == HOST
    assert STRANGER not in json.loads(cache.read_text())


def test_another_device_is_not_used_before_the_network_has_been_searched(cache: Path) -> None:
    clock = Clock()
    locator = _locator(known=["192.168.1.99"], clock=clock)
    _paired(cache, host="192.168.1.99")
    nothing = FakeTransport(_control(), host="192.168.99.50")
    with pytest.raises(DeviceError, match="No AC Pro control answered"):
        main_module._connect_device(Options(), nothing, locator)

    # Half a minute later something else has taken the address, and the next
    # search is still minutes off.
    clock.now += main_module.RETRY_SECONDS
    stranger = _stranger()
    transport = FakeTransport(stranger, host="192.168.1.99")
    with pytest.raises(DeviceError, match=f"{STRANGER} at 192.168.1.99.*not a control"):
        main_module._connect_device(Options(), transport, locator)

    assert transport.sent == ["192.168.1.99"]
    assert stranger.requests == []
    assert set(json.loads(cache.read_text())) == {MAC}


def test_a_replacement_panel_is_taken_once_a_search_finds_no_paired_one(cache: Path) -> None:
    _paired(cache, "502cc6000001", host="192.168.1.99")
    control = _control()
    transport = FakeTransport(control)

    device = main_module._connect_device(Options(), transport, _locator(known=["192.168.1.99"]))

    assert device.info.mac == MAC
    assert any(request.get("t") == "bind" for request in control.requests)
    assert set(json.loads(cache.read_text())) == {"502cc6000001", MAC}


def test_a_paired_control_is_preferred_among_several_that_answer(
    cache: Path, caplog: pytest.LogCaptureFixture
) -> None:
    control = _control()
    control.bound = True
    stranger = _stranger()
    # A cache from before addresses were stored, so the search is all there is.
    _paired(cache)
    assert STRANGER < MAC
    transport = FakeTransport(control, others={"192.168.1.20": stranger})

    device = main_module._connect_device(Options(), transport, _locator())

    assert device.info.mac == MAC
    assert stranger.requests == []
    assert "Found 2 controls" not in caplog.text


def test_with_nothing_paired_the_first_of_several_is_used_as_before(
    cache: Path, caplog: pytest.LogCaptureFixture
) -> None:
    stranger = _stranger()
    transport = FakeTransport(_control(), others={"192.168.1.20": stranger})

    device = main_module._connect_device(Options(), transport, _locator())

    assert device.info.mac == STRANGER
    assert "Found 2 controls" in caplog.text


def test_a_configured_host_is_used_whatever_was_paired_before(cache: Path) -> None:
    _paired(cache, "502cc6000001", host="192.168.1.99")
    control = _control()
    locator = _locator(Options(device_host=HOST))

    device = main_module._connect_device(Options(device_host=HOST), FakeTransport(control), locator)

    assert device.info.mac == MAC


def test_a_stop_request_ends_the_search_for_the_control(cache: Path) -> None:
    transport = FakeTransport(_control())
    transport.stopping = True

    with pytest.raises(DeviceError, match="Stopped"):
        main_module._connect_device(Options(), transport, _locator())

    assert transport.sent == []


class _NoTransport:
    def __init__(self, **_kwargs: object) -> None:
        pass

    def close(self) -> None:
        pass


def _run_once(
    monkeypatch: pytest.MonkeyPatch, connect: object, stop: threading.Event
) -> list[float]:
    """Run the main loop for one attempt and return how long it then waited."""
    waits: list[float] = []

    def wait(_stop: threading.Event, seconds: float = main_module.RETRY_SECONDS) -> None:
        waits.append(seconds)
        stop.set()

    monkeypatch.setattr(main_module, "Transport", _NoTransport)
    monkeypatch.setattr(main_module, "_connect_device", connect)
    monkeypatch.setattr(main_module, "_wait_before_retry", wait)
    main_module._run(Options(mqtt_host="broker.example"), stop)
    return waits


def test_a_failed_attempt_waits_as_long_as_the_locator_says(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def connect(_options: Options, _transport: object, locator: main_module.Locator) -> None:
        monkeypatch.setattr(locator, "retry_delay", lambda: 123.0)
        raise DeviceError("No AC Pro control answered")

    assert _run_once(monkeypatch, connect, threading.Event()) == [123.0]
    assert "No AC Pro control answered" in caplog.text


def test_an_attempt_cut_short_by_a_stop_request_is_not_logged_as_an_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    stop = threading.Event()

    def connect(_options: Options, _transport: object, _locator: main_module.Locator) -> None:
        stop.set()
        raise DeviceError("Stopped before the control was found")

    _run_once(monkeypatch, connect, stop)

    assert caplog.text == ""
