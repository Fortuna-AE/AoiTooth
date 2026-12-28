"""BLE log: lines per device (REQ-LOG-001, 004, 008), the GATT operations of a
transport (REQ-LOG-003, REQ-DIA-021) and the course of a session."""

import asyncio
from datetime import datetime, timedelta
from functools import partial

import pytest

from ble_diag_console.application.ble_log import COMMON, BleLog, Level, LoggingTransport
from ble_diag_console.application.connection import ConnectionSession
from ble_diag_console.application.devices import DeviceManager
from ble_diag_console.application.ports import (
    DiscoveredCharacteristic,
    DiscoveredDevice,
    DiscoveredService,
)
from ble_diag_console.domain.errors import AttError
from ble_diag_console.infrastructure.resources import bundled_profile_repository

T0 = datetime(2026, 12, 28, 9, 0, 0)
EXTRA = "e1a3c0d2-5b7f-4c11-9e2a-3f6d8b0c4a17"


@pytest.fixture
def profile():
    return bundled_profile_repository().get("xiao-esp32c3")


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def texts(log, device, level=Level.DEBUG):
    return [e.text for e in log.entries(device) if e.level <= level]


# ---- BleLog ----


def test_lines_are_kept_per_device_and_count_time_from_the_connection():
    clock = Clock()
    log = BleLog(wall_clock=clock)
    log.info("scan(3 秒)")
    log.begin("AA")
    clock.advance(1.25)
    log.warn("→ 切断", "AA")

    assert texts(log, COMMON) == ["scan(3 秒)"]
    (entry,) = log.entries("AA")
    assert entry.level is Level.WARN
    assert entry.since == 1.25
    assert log.entries(COMMON)[0].since is None  # outside any connection
    assert log.devices() == ["AA"]


def test_each_device_keeps_only_its_newest_lines():  # REQ-LOG-008
    log = BleLog(max_lines=3)
    for i in range(5):
        log.debug(f"notify {i}", "AA")
    log.info("scan", COMMON)

    assert texts(log, "AA") == ["notify 2", "notify 3", "notify 4"]
    assert texts(log, COMMON) == ["scan"]  # not pushed out by another device's lines


def test_listeners_hear_every_line():
    log = BleLog()
    heard = []
    log.subscribe(heard.append)
    log.error("x", "AA")
    assert [(e.device, e.level) for e in heard] == [("AA", Level.ERROR)]


# ---- LoggingTransport (REQ-LOG-003) ----


class Gatt:
    def __init__(self, profile):
        self.profile = profile
        self.callbacks = {}
        self.fail_read = None

    async def connect(self, address, *, on_disconnect=None):
        pass

    async def disconnect(self):
        pass

    async def discover(self):
        services = [
            DiscoveredService(
                s.uuid,
                tuple(DiscoveredCharacteristic(c.uuid, frozenset()) for c in s.characteristics),
            )
            for s in self.profile.services
        ]
        services[0] = DiscoveredService(
            services[0].uuid,
            services[0].characteristics + (DiscoveredCharacteristic(EXTRA, frozenset({"read"})),),
        )
        return services

    async def read(self, uuid):
        if self.fail_read:
            raise self.fail_read
        return b"\xd0\x09"

    async def write(self, uuid, data, *, response=True):
        pass

    async def subscribe(self, uuid, callback):
        self.callbacks[uuid] = callback

    async def unsubscribe(self, uuid):
        self.callbacks.pop(uuid, None)


def wrapped(profile):
    log = BleLog()
    gatt = Gatt(profile)
    names = {c.uuid: c.name for c in profile.characteristics()}

    def describe(uuid, raw):
        return f"{names.get(uuid, '?')}={raw.hex()}" if uuid in names else None

    return log, gatt, LoggingTransport(gatt, log, "AA", profile, describe)


def test_read_is_logged_with_its_value_and_its_bytes(profile):
    log, _, transport = wrapped(profile)
    uuid = profile.characteristic("temperature").uuid

    asyncio.run(transport.read(uuid))

    assert texts(log, "AA", Level.INFO) == ["read(temperature) → temperature=d009"]
    assert texts(log, "AA")[1] == "read temperature ← D0 09"


def test_a_failed_read_is_an_error(profile):
    log, gatt, transport = wrapped(profile)
    gatt.fail_read = AttError(0x0F)
    uuid = profile.characteristic("security_probe").uuid

    with pytest.raises(AttError):
        asyncio.run(transport.read(uuid))

    (entry,) = log.entries("AA")
    assert entry.level is Level.ERROR
    assert entry.text.startswith("read(security_probe)  ※暗号化必須 → ATT 0x0F")


def test_write_notify_and_cccd_are_logged(profile):
    log, gatt, transport = wrapped(profile)
    label = profile.characteristic("device_label").uuid
    temperature = profile.characteristic("temperature").uuid

    async def scenario():
        await transport.connect("AA")
        await transport.write(label, b"lab")
        await transport.subscribe(temperature, lambda _raw: None)
        gatt.callbacks[temperature](b"\x01\x02")
        await transport.unsubscribe(temperature)

    asyncio.run(scenario())

    assert texts(log, "AA") == [
        "connect(AA)",
        "write(device_label, device_label=6c6162)  ※暗号化必須",
        "write device_label → 6C 61 62",
        "subscribe(temperature)",
        "write CCCD temperature → 01 00",
        "notify temperature ← 01 02（temperature=0102）",
        "unsubscribe(temperature)",
        "write CCCD temperature → 00 00",
    ]


def test_unsubscribing_after_the_link_dropped_is_not_logged(profile):
    log, _, transport = wrapped(profile)
    temperature = profile.characteristic("temperature").uuid

    async def scenario():
        await transport.connect("AA")
        await transport.subscribe(temperature, lambda _raw: None)
        await transport.disconnect()
        await transport.unsubscribe(temperature)

    asyncio.run(scenario())

    assert not any(t.startswith("unsubscribe") for t in texts(log, "AA"))


def test_ota_data_chunks_are_not_logged_one_by_one(profile):
    log, _, transport = wrapped(profile)
    asyncio.run(transport.write(profile.characteristic("ota_data").uuid, b"\x00" * 200))
    assert log.entries("AA") == []


def test_discover_warns_about_characteristics_the_profile_lacks(profile):  # REQ-DIA-021
    log, _, transport = wrapped(profile)

    asyncio.run(transport.discover())

    warnings = [e.text for e in log.entries("AA") if e.level is Level.WARN]
    first = profile.services[0].name
    assert warnings == [
        f"プロファイルに無い characteristic {EXTRA}（service {first}）。生の値のみ表示します"
    ]
    services = [t for t in texts(log, "AA") if t.startswith("service ")]
    assert len(services) == len(profile.services)  # REQ-LOG-003: the service UUIDs


# ---- the session's course (DeviceManager) ----


class Scanner:
    def __init__(self, *devices):
        self.devices = devices
        self.callback = None

    async def start(self, on_advertisement):
        self.callback = on_advertisement

    async def stop(self):
        pass

    async def round(self, _timeout):
        for d in self.devices:
            self.callback(d)


class Link:
    instances: list = []

    def __init__(self):
        self.fail = False
        self.on_disconnect = None
        Link.instances.append(self)

    async def connect(self, address, *, on_disconnect=None):
        if self.fail or Link.fail_all:
            raise ConnectionError("not found")
        self.on_disconnect = on_disconnect

    async def disconnect(self):
        pass

    async def read(self, uuid):
        return b"\x01"


Link.fail_all = False


async def _no_wait(_seconds):
    await asyncio.sleep(0)


def setup_manager(profile):
    Link.instances, Link.fail_all = [], False
    scanner = Scanner(DiscoveredDevice("AA", "XIAO-A", rssi=-50, tx_power=4))
    m = DeviceManager(
        scanner,
        Link,
        profile,
        sleep=scanner.round,
        session_factory=partial(ConnectionSession, sleep=_no_wait),
    )
    return m


def test_scan_and_advertisements_go_to_the_common_log(profile):
    m = setup_manager(profile)
    asyncio.run(m.scan())
    assert texts(m.log, COMMON) == ["scan(3 秒)", "adv XIAO-A rssi=-50 dBm tx=4 dBm", "→ 1 台検出"]


def test_connect_and_user_disconnect(profile):
    m = setup_manager(profile)

    async def scenario():
        await m.scan()
        await m.connect("AA")
        await m.disconnect("AA")

    asyncio.run(scenario())

    info = texts(m.log, "AA", Level.INFO)
    assert info[0] == "connect(XIAO-A)"
    assert "→ 接続しました（暗号化: 確立）" in info
    assert info[-1] == "切断しました（ユーザー操作）"


def test_a_failed_first_connection_is_an_error(profile):
    m = setup_manager(profile)
    Link.fail_all = True

    async def scenario():
        await m.scan()
        with pytest.raises(ConnectionError):
            await m.connect("AA")

    asyncio.run(scenario())

    errors = [e.text for e in m.log.entries("AA") if e.level is Level.ERROR]
    assert errors == ["→ XIAO-A に接続できませんでした"]
    assert "→ connect に失敗: not found" in texts(m.log, "AA", Level.WARN)


def test_link_loss_reconnects_and_giving_up_is_an_error(profile):
    m = setup_manager(profile)

    async def scenario():
        await m.scan()
        await m.connect("AA")
        Link.fail_all = True
        Link.instances[0].on_disconnect()
        await asyncio.sleep(0)
        await m.session("AA").wait_reconnect()

    asyncio.run(scenario())

    lines = [(e.level, e.text) for e in m.log.entries("AA") if e.level <= Level.INFO]
    course = [line for line in lines if not line[1].startswith(("read", "→ connect"))]
    assert course[2:] == [
        (Level.WARN, "→ 切断（デバイス側またはリンクの切断）"),
        (Level.INFO, "自動再接続 1/3"),
        (Level.INFO, "自動再接続 2/3"),
        (Level.INFO, "自動再接続 3/3"),
        (Level.ERROR, "→ 3 回試しましたが再接続できませんでした"),
    ]


def test_the_ota_reboot_is_not_logged_as_a_link_loss(profile):
    from ble_diag_console.domain.session import SessionState

    m = setup_manager(profile)
    connected = SessionState().user_connect().connect_done(secure=True)
    running = connected.start_ota()
    m._notify("AA", connected)
    m._notify("AA", running)
    m._notify("AA", running.ota_reboot_starts())
    m._notify("AA", running.ota_reboot_starts().ota_reboot_lost())

    lines = texts(m.log, "AA", Level.INFO)
    assert lines[-1] == "→ OTA が完了したため、デバイスが再起動します（切断）"
    assert not any("自動再接続" in t or "再接続できませんでした" in t for t in lines)
