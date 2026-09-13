"""Device connection ViewModel: formats scan results for the GUI's top bar."""

from dataclasses import dataclass

from ...application.device import DEFAULT_SCAN_TIMEOUT, DeviceSession


@dataclass(frozen=True)
class DeviceViewModel:
    address: str
    label: str


class DevicePresenter:
    """Formats :class:`DeviceSession` output; GUI and CLI both bind to this."""

    def __init__(self, session: DeviceSession) -> None:
        self._session = session

    async def scan(self, timeout: float = DEFAULT_SCAN_TIMEOUT) -> list[DeviceViewModel]:
        devices = await self._session.scan(timeout=timeout)
        return [DeviceViewModel(address=d.address, label=d.name or d.address) for d in devices]

    async def connect(self, address: str) -> None:
        await self._session.connect(address)

    async def disconnect(self) -> None:
        await self._session.disconnect()

    async def is_connected(self) -> bool:
        return await self._session.is_connected()
