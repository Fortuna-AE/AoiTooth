"""Composition root wiring: builds the concrete adapters and use cases that
``ui/`` binds presenters to. Nothing inward of here imports this module.

Scanning has its own :class:`~ble_diag_console.adapters.bleak_transport.BleakDeviceScanner`;
every connected device gets its own
:class:`~ble_diag_console.adapters.bleak_transport.BleakTransport`, built by
:class:`~ble_diag_console.application.devices.DeviceManager` on connect.
"""

from functools import cached_property
from pathlib import Path

from ..adapters.bleak_transport import BleakDeviceScanner, BleakTransport
from ..adapters.codec import Codec
from ..adapters.presenters.characteristic_presenter import CharacteristicPresenter
from ..adapters.presenters.device_presenter import DevicePresenter
from ..adapters.presenters.ota_presenter import OtaPresenter
from ..adapters.presenters.recording_presenter import RecordingPresenter
from ..application.characteristics import CharacteristicSession
from ..application.devices import DeviceManager
from ..application.ota import OtaSession
from ..application.ports import BleTransportPort, NotifyPreferencesPort
from ..domain.profile import Profile
from .display_preferences import QSettingsTimeAxis
from .motion import reduce_motion
from .notify_preferences import QSettingsNotifyPreferences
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

    @cached_property
    def recording_presenter(self) -> RecordingPresenter:
        """Auto-recordings go to a fixed folder; letting the user choose is undecided."""
        directory = Path.home() / "Documents" / "ble-diag-console"
        return RecordingPresenter(self.devices, self.profile, directory=directory)

    @cached_property
    def time_axis(self) -> QSettingsTimeAxis:
        return QSettingsTimeAxis()

    @cached_property
    def notify_preferences(self) -> NotifyPreferencesPort:
        return QSettingsNotifyPreferences()

    @cached_property
    def reduce_motion(self) -> bool:
        """Read once at start-up (REQ-DIA-014)."""
        return reduce_motion()

    def new_characteristic_presenter(self, address: str) -> CharacteristicPresenter:
        """Build the Characteristic table presenter for the device at ``address``,
        which must have a session. A fresh presenter is expected per connection."""
        session = CharacteristicSession(
            self._transport(address), self.profile, self.notify_preferences
        )

        def can_write() -> bool:  # REQ-WRT-002
            row = self.device_presenter.device(address)
            return row is not None and row.connected and not row.read_only

        def security() -> str:  # REQ-DIA-013
            row = self.device_presenter.device(address)
            return row.security if row is not None else ""

        return CharacteristicPresenter(
            session, Codec(self.profile), can_write=can_write, security=security
        )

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
