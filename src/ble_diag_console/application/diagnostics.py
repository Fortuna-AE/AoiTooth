"""Diagnostics use case: read and subscribe to characteristics by profile name.

Deals only in raw bytes and profile-declared UUIDs — decoding raw bytes into
display-ready values is a presenter's job (``adapters/presenters``), since that
needs the codec, which lives one ring further out than this module is allowed
to depend on.
"""

from collections.abc import Iterable

from ..domain.profile import Profile
from .ports import BleTransportPort, NotifyCallback


class DiagnosticsSession:
    """Reads and subscribes to characteristics on an already-connected transport."""

    def __init__(self, transport: BleTransportPort, profile: Profile) -> None:
        self._transport = transport
        self._profile = profile

    async def read(self, name: str) -> bytes:
        uuid = self._profile.characteristic(name).uuid
        return await self._transport.read(uuid)

    async def read_many(self, names: Iterable[str]) -> dict[str, bytes]:
        return {name: await self.read(name) for name in names}

    async def subscribe(self, name: str, callback: NotifyCallback) -> None:
        uuid = self._profile.characteristic(name).uuid
        await self._transport.subscribe(uuid, callback)

    async def unsubscribe(self, name: str) -> None:
        uuid = self._profile.characteristic(name).uuid
        await self._transport.unsubscribe(uuid)
