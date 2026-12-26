"""Composition root wiring: builds the concrete adapters and use cases that
``ui/`` binds presenters to. Nothing inward of here imports this module.

Scanning has its own :class:`~ble_diag_console.adapters.bleak_transport.BleakDeviceScanner`;
every connected device gets its own
:class:`~ble_diag_console.adapters.bleak_transport.BleakTransport`, built by
:class:`~ble_diag_console.application.devices.DeviceManager` on connect.
"""

from functools import cached_property

from ..adapters.bleak_transport import BleakDeviceScanner, BleakTransport
from ..adapters.presenters.device_presenter import DevicePresenter
from ..adapters.presenters.diagnostics_presenter import DiagnosticsPresenter
from ..adapters.presenters.ota_presenter import OtaPresenter
from ..adapters.presenters.settings_presenter import SettingsPresenter
from ..application.devices import DeviceManager
from ..application.diagnostics import DiagnosticsSession
from ..application.ota import OtaSession
from ..application.ports import BleTransportPort
from ..application.settings import SettingsSession
from ..domain.profile import Profile
from .resources import bundled_profile_repository


class Container:
    def __init__(self, profile_name: str = "xiao-esp32c3") -> None:
        self.profile_name = profile_name
        self._profile_repository = bundled_profile_repository()

    @property
    def profile(self) -> Profile:
        return self._profile_repository.get(self.profile_name)

    # Built on first use, so __main__ can validate the profile before anything else.
    @cached_property
    def devices(self) -> DeviceManager:
        return DeviceManager(BleakDeviceScanner(), BleakTransport, self.profile)

    @cached_property
    def device_presenter(self) -> DevicePresenter:
        return DevicePresenter(self.devices)

    def new_diagnostics_presenter(self, address: str) -> DiagnosticsPresenter:
        """Build a diagnostics presenter for the device at ``address``, which must have
        a session. A fresh presenter is expected per connection."""
        diagnostics_session = DiagnosticsSession(self._transport(address), self.profile)
        return DiagnosticsPresenter(diagnostics_session, self.profile)

    def new_settings_presenter(self, address: str) -> SettingsPresenter:
        """Build a settings presenter for ``address``. Same lifecycle as
        :meth:`new_diagnostics_presenter`."""
        settings_session = SettingsSession(self._transport(address), self.profile)
        return SettingsPresenter(settings_session, self.profile)

    def new_ota_presenter(self, address: str) -> OtaPresenter:
        """Build an OTA presenter for ``address``. One instance is good for one upload
        attempt — call again to retry."""
        ota_session = OtaSession(self._transport(address), self.profile)
        return OtaPresenter(ota_session)

    def _transport(self, address: str) -> BleTransportPort:
        session = self.devices.session(address)
        if session is None:
            raise LookupError(f"no session for {address}")
        return session.transport
