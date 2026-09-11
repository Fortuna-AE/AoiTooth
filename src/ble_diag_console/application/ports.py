"""Abstract ports the use cases depend on. Concrete implementations live in ``adapters``.

Only :class:`ProfileRepositoryPort` exists so far; ``BleTransportPort`` arrives with
the BLE layer.
"""

from typing import Protocol

from ..domain.profile import Profile


class ProfileRepositoryPort(Protocol):
    """Supplies parsed GATT profiles by name."""

    def get(self, name: str) -> Profile: ...

    def available(self) -> list[str]: ...
