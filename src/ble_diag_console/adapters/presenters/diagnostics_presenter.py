"""Diagnostics ViewModel: decodes raw bytes into display-ready values and drives
live updates. Qt-independent — the GUI only reads what this produces.

Scope for the "Diagnostics" surface is every characteristic in the profile that is
readable and not writable — i.e. read-only telemetry, regardless of which service
declares it. This keeps the dashboard profile-driven instead of hardcoded to any
one device's service names.
"""

from collections.abc import Callable
from dataclasses import dataclass

from ...application.diagnostics import DiagnosticsSession
from ...domain.profile import Characteristic, Profile
from ..codec import Codec


@dataclass(frozen=True)
class DiagnosticsFieldViewModel:
    name: str
    service: str
    display: str
    is_error: bool = False


UpdateCallback = Callable[[str, DiagnosticsFieldViewModel], None]


class DiagnosticsPresenter:
    def __init__(self, session: DiagnosticsSession, profile: Profile) -> None:
        self._session = session
        self._codec = Codec(profile)
        self._fields: list[tuple[str, Characteristic]] = [
            (service.name, characteristic)
            for service in profile.services
            for characteristic in service.characteristics
            if characteristic.readable and not characteristic.writable
        ]

    @property
    def field_names(self) -> list[str]:
        return [characteristic.name for _, characteristic in self._fields]

    async def load_all(self) -> dict[str, DiagnosticsFieldViewModel]:
        return {
            characteristic.name: await self._read_one(service_name, characteristic)
            for service_name, characteristic in self._fields
        }

    async def start_live_updates(self, on_update: UpdateCallback) -> None:
        for service_name, characteristic in self._fields:
            if not characteristic.notifiable:
                continue
            handler = self._make_handler(service_name, characteristic, on_update)
            await self._session.subscribe(characteristic.name, handler)

    async def stop_live_updates(self) -> None:
        for _, characteristic in self._fields:
            if characteristic.notifiable:
                await self._session.unsubscribe(characteristic.name)

    async def _read_one(
        self, service_name: str, characteristic: Characteristic
    ) -> DiagnosticsFieldViewModel:
        try:
            raw = await self._session.read(characteristic.name)
            return self._decode(service_name, characteristic, raw)
        except Exception as exc:  # surfaced as a card, not a crash
            return DiagnosticsFieldViewModel(
                characteristic.name, service_name, str(exc), is_error=True
            )

    def _decode(
        self, service_name: str, characteristic: Characteristic, raw: bytes
    ) -> DiagnosticsFieldViewModel:
        decoded = self._codec.decode(characteristic.name, raw)
        return DiagnosticsFieldViewModel(characteristic.name, service_name, str(decoded))

    def _make_handler(
        self, service_name: str, characteristic: Characteristic, on_update: UpdateCallback
    ) -> Callable[[bytes], None]:
        def handler(raw: bytes) -> None:
            try:
                vm = self._decode(service_name, characteristic, raw)
            except Exception as exc:  # surfaced as a card, not a crash
                vm = DiagnosticsFieldViewModel(
                    characteristic.name, service_name, str(exc), is_error=True
                )
            on_update(characteristic.name, vm)

        return handler
