"""One device subscription per characteristic, shared (REQ-DIA-034)."""

import asyncio

from ble_diag_console.application.notify_hub import NotifyHub

UUID = "b4729bf7-3ada-4b0b-9181-b980131e6466"


class Device:
    def __init__(self):
        self.subs, self.calls = {}, []

    async def connect(self, address, *, on_disconnect=None):
        self.subs = {}

    async def subscribe(self, uuid, callback):
        self.calls.append(("subscribe", uuid))
        self.subs[uuid] = callback

    async def unsubscribe(self, uuid):
        self.calls.append(("unsubscribe", uuid))
        self.subs.pop(uuid)


def test_two_listeners_share_one_subscription():
    device = Device()
    hub = NotifyHub(device)
    a, b = hub.view(), hub.view()
    heard_a, heard_b = [], []

    async def scenario():
        await a.subscribe(UUID, heard_a.append)
        await b.subscribe(UUID, heard_b.append)
        device.subs[UUID](b"\x01")
        await b.unsubscribe(UUID)
        device.subs[UUID](b"\x02")
        await a.unsubscribe(UUID)

    asyncio.run(scenario())

    assert device.calls == [("subscribe", UUID), ("unsubscribe", UUID)]
    assert heard_a == [b"\x01", b"\x02"] and heard_b == [b"\x01"]


def test_a_new_link_starts_without_subscriptions():
    device = Device()
    hub = NotifyHub(device)
    view = hub.view()

    async def scenario():
        await hub.connect("AA")
        await view.subscribe(UUID, lambda _raw: None)
        await hub.connect("AA")  # reconnected: the device forgot the CCCD
        await view.unsubscribe(UUID)  # stale: nothing to undo on the device
        await view.subscribe(UUID, lambda _raw: None)

    asyncio.run(scenario())

    assert device.calls == [("subscribe", UUID), ("subscribe", UUID)]
