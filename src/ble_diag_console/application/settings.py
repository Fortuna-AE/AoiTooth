"""Settings use case: read current values and write new ones by characteristic name.

Deals only in raw bytes and profile-declared UUIDs — encoding/decoding is a
presenter's job (``adapters/codec.py``), one ring further out than this module
can depend on. The one piece of domain knowledge surfaced here is which writes
require encryption, since the caller needs that to explain a slow write (the OS
pairing prompt) or a failed one — the actual pairing handshake itself happens
inside the transport/OS, not here.
"""

from ..domain.profile import AccessRequirement, Profile
from .ports import BleTransportPort


class SettingsSession:
    def __init__(self, transport: BleTransportPort, profile: Profile) -> None:
        self._transport = transport
        self._profile = profile

    async def read(self, name: str) -> bytes:
        uuid = self._profile.characteristic(name).uuid
        return await self._transport.read(uuid)

    async def write(self, name: str, data: bytes) -> None:
        uuid = self._profile.characteristic(name).uuid
        await self._transport.write(uuid, data, response=True)

    def requires_encryption(self, name: str) -> bool:
        return self._profile.characteristic(name).write_requirement == AccessRequirement.ENCRYPTION
