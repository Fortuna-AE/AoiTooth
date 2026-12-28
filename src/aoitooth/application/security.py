"""Security warm-up: proactively touch a well-known encrypted-read
characteristic right after connecting.

Some BLE stacks (macOS CoreBluetooth in particular) only auto-pair on an
encrypted Read, never on an encrypted Write — see docs/design-decisions.md
"既知の制約". Without this, a profile whose Settings/OTA services require
encryption only on Write leaves those centrals with no way to ever trigger
pairing, and every such Write fails with ATT Insufficient Encryption forever.

The probe characteristic is optional and looked up by the well-known name
"security_probe"; a profile without one (or an older firmware build) simply
has this warm-up report unsupported rather than failing.
"""

from ..domain.errors import UnknownCharacteristicError
from ..domain.profile import Profile
from .ports import BleTransportPort

PROBE_CHARACTERISTIC_NAME = "security_probe"


class SecuritySession:
    def __init__(self, transport: BleTransportPort, profile: Profile) -> None:
        self._transport = transport
        self._profile = profile

    @property
    def is_supported(self) -> bool:
        try:
            self._profile.characteristic(PROBE_CHARACTERISTIC_NAME)
        except UnknownCharacteristicError:
            return False
        return True

    async def warm_up(self) -> bool:
        """Read the probe characteristic to trigger the OS's encryption
        handshake. Returns False if the profile has no probe declared, or the
        read itself failed (encryption is not established; later encrypted
        writes will likely fail too)."""
        if not self.is_supported:
            return False
        uuid = self._profile.characteristic(PROBE_CHARACTERISTIC_NAME).uuid
        try:
            await self._transport.read(uuid)
        except Exception:
            return False
        return True
