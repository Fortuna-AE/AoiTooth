"""Composition root wiring: builds the concrete adapters and use cases that
``ui/`` binds presenters to. Nothing inward of here imports this module.

Holds one :class:`~ble_diag_console.adapters.bleak_transport.BleakTransport` for
the app's lifetime, matching that class's "one instance per device session"
contract: reused across scan/connect/disconnect, one connection at a time.
"""

from ..adapters.bleak_transport import BleakTransport
from ..adapters.presenters.device_presenter import DevicePresenter
from ..adapters.presenters.diagnostics_presenter import DiagnosticsPresenter
from ..adapters.presenters.ota_presenter import OtaPresenter
from ..adapters.presenters.security_presenter import SecurityPresenter
from ..adapters.presenters.settings_presenter import SettingsPresenter
from ..application.device import DeviceSession
from ..application.diagnostics import DiagnosticsSession
from ..application.ota import OtaSession
from ..application.security import SecuritySession
from ..application.settings import SettingsSession
from ..domain.profile import Profile
from .resources import bundled_profile_repository


class Container:
    def __init__(self, profile_name: str = "xiao-esp32c3") -> None:
        self.profile_name = profile_name
        self._profile_repository = bundled_profile_repository()

        self.transport = BleakTransport()
        self.device_session = DeviceSession(self.transport)
        self.device_presenter = DevicePresenter(self.device_session)

    @property
    def profile(self) -> Profile:
        return self._profile_repository.get(self.profile_name)

    def new_diagnostics_presenter(self) -> DiagnosticsPresenter:
        """Build a diagnostics presenter for the current connection.

        Call after :attr:`device_presenter` reports a connected device; a fresh
        presenter is expected per connection.
        """
        diagnostics_session = DiagnosticsSession(self.transport, self.profile)
        return DiagnosticsPresenter(diagnostics_session, self.profile)

    def new_settings_presenter(self) -> SettingsPresenter:
        """Build a settings presenter for the current connection. Same lifecycle
        as :meth:`new_diagnostics_presenter`."""
        settings_session = SettingsSession(self.transport, self.profile)
        return SettingsPresenter(settings_session, self.profile)

    def new_ota_presenter(self) -> OtaPresenter:
        """Build an OTA presenter for the current connection. One instance is
        good for one upload attempt — call again to retry."""
        ota_session = OtaSession(self.transport, self.profile)
        return OtaPresenter(ota_session)

    def new_security_presenter(self) -> SecurityPresenter:
        """Build a security presenter for the current connection."""
        security_session = SecuritySession(self.transport, self.profile)
        return SecurityPresenter(security_session)
