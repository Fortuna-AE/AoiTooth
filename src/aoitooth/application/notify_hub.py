"""One device subscription per characteristic, shared by every part of the app.

The Characteristic table and OTA can both want ``ota_status``. A device has one
CCCD per characteristic, so two separate subscriptions would overwrite each other's
callback, and the first to unsubscribe would cut the other off. :class:`NotifyHub`
subscribes the device once and hands each value to every listener; the device is
unsubscribed when the last listener leaves. That is also REQ-DIA-034's 「元の状態に
戻す」: OTA joins and leaves without touching what the table chose. Requirement IDs
refer to ``docs/20-requirements/requirements.md``.
"""

from ..domain.uuids import normalize_uuid
from .ports import BleTransportPort, DisconnectCallback, DiscoveredService, NotifyCallback


class NotifyHub:
    """Wraps one device's transport. Use it directly for the link, and :meth:`view`
    for each part of the app that subscribes."""

    def __init__(self, inner: BleTransportPort) -> None:
        self._inner = inner
        self._listeners: dict[str, list[NotifyCallback]] = {}

    def view(self) -> SharedTransport:
        return SharedTransport(self)

    def subscribed(self, uuid: str) -> bool:
        return bool(self._listeners.get(normalize_uuid(uuid)))

    # ---- the link ----

    async def connect(
        self, address: str, *, on_disconnect: DisconnectCallback | None = None
    ) -> None:
        await self._inner.connect(address, on_disconnect=on_disconnect)
        self._listeners.clear()  # a new link has no subscriptions yet

    async def disconnect(self) -> None:
        await self._inner.disconnect()

    async def is_connected(self) -> bool:
        return await self._inner.is_connected()

    async def discover(self) -> list[DiscoveredService]:
        return await self._inner.discover()

    async def read(self, uuid: str) -> bytes:
        return await self._inner.read(uuid)

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        await self._inner.write(uuid, data, response=response)

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None:
        await self._add(normalize_uuid(uuid), callback)

    async def unsubscribe(self, uuid: str) -> None:
        """Drop every listener of ``uuid``; prefer a view's unsubscribe."""
        key = normalize_uuid(uuid)
        if self._listeners.pop(key, None):
            await self._inner.unsubscribe(key)

    # ---- listeners ----

    async def _add(self, uuid: str, callback: NotifyCallback) -> None:
        listeners = self._listeners.get(uuid)
        if listeners:
            listeners.append(callback)
            return
        self._listeners[uuid] = [callback]
        try:
            await self._inner.subscribe(uuid, lambda raw: self._fan_out(uuid, raw))
        except Exception:
            self._listeners.pop(uuid, None)
            raise

    async def _remove(self, uuid: str, callback: NotifyCallback) -> None:
        listeners = self._listeners.get(uuid)
        if not listeners or callback not in listeners:
            return  # the link was replaced since
        listeners.remove(callback)
        if not listeners:
            del self._listeners[uuid]
            await self._inner.unsubscribe(uuid)

    def _fan_out(self, uuid: str, raw: bytes) -> None:
        for callback in list(self._listeners.get(uuid, ())):
            callback(raw)


class SharedTransport:
    """One part of the app's handle on a :class:`NotifyHub`: its subscriptions are
    its own, everything else goes to the device."""

    def __init__(self, hub: NotifyHub) -> None:
        self._hub = hub
        self._mine: dict[str, NotifyCallback] = {}

    async def connect(
        self, address: str, *, on_disconnect: DisconnectCallback | None = None
    ) -> None:
        await self._hub.connect(address, on_disconnect=on_disconnect)

    async def disconnect(self) -> None:
        await self._hub.disconnect()

    async def is_connected(self) -> bool:
        return await self._hub.is_connected()

    async def discover(self) -> list[DiscoveredService]:
        return await self._hub.discover()

    async def read(self, uuid: str) -> bytes:
        return await self._hub.read(uuid)

    async def write(self, uuid: str, data: bytes, *, response: bool = True) -> None:
        await self._hub.write(uuid, data, response=response)

    async def subscribe(self, uuid: str, callback: NotifyCallback) -> None:
        key = normalize_uuid(uuid)
        if key in self._mine:
            await self.unsubscribe(key)
        await self._hub._add(key, callback)
        self._mine[key] = callback

    async def unsubscribe(self, uuid: str) -> None:
        key = normalize_uuid(uuid)
        callback = self._mine.pop(key, None)
        if callback is not None:
            await self._hub._remove(key, callback)
