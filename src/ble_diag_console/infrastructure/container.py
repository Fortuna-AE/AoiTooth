"""Composition root wiring: builds the concrete adapters and use cases that
``ui/`` binds presenters to. Nothing inward of here imports this module.

Scanning has its own :class:`~ble_diag_console.adapters.bleak_transport.BleakDeviceScanner`;
every connected device gets its own
:class:`~ble_diag_console.adapters.bleak_transport.BleakTransport`, built by
:class:`~ble_diag_console.application.devices.DeviceManager` on connect.
"""

import platform
from functools import cached_property
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from ..adapters.bleak_transport import BleakDeviceScanner, BleakTransport
from ..adapters.codec import Codec
from ..adapters.presenters.characteristic_presenter import CharacteristicPresenter
from ..adapters.presenters.device_presenter import DevicePresenter
from ..adapters.presenters.log_presenter import LogPresenter
from ..adapters.presenters.ota_presenter import OtaPresenter
from ..adapters.presenters.recording_presenter import RecordingPresenter
from ..adapters.presenters.report_presenter import Environment, ReportPresenter
from ..application.ble_log import BleLog, Level
from ..application.characteristics import CharacteristicSession
from ..application.devices import DeviceManager
from ..application.ota import OtaFlow, OtaRecord
from ..application.ports import NotifyPreferencesPort
from ..domain.errors import BleDiagError
from ..domain.profile import Profile
from .display_preferences import QSettingsLogLevel, QSettingsTimeAxis
from .motion import reduce_motion
from .notify_preferences import QSettingsNotifyPreferences
from .resources import bundled_profile_repository


class Container:
    def __init__(self, profile_name: str = "xiao-esp32c3") -> None:
        self.profile_name = profile_name
        self._profile_repository = bundled_profile_repository()
        self._last_ota: dict[str, OtaRecord] = {}  # per device, for the bug report

    @property
    def profile(self) -> Profile:
        return self._profile_repository.get(self.profile_name)

    # Built on first use, so __main__ can validate the profile before anything else.
    @cached_property
    def devices(self) -> DeviceManager:
        profile = self.profile
        codec = Codec(profile)

        def describe(uuid: str, raw: bytes) -> str | None:  # REQ-LOG-003
            try:
                return str(codec.decode(profile.characteristic(uuid).name, raw))
            except BleDiagError:
                return None

        return DeviceManager(
            BleakDeviceScanner(), BleakTransport, profile, log=BleLog(), describe=describe
        )

    @cached_property
    def log_presenter(self) -> LogPresenter:
        return LogPresenter(self.devices.log, self.devices)

    @cached_property
    def report_presenter(self) -> ReportPresenter:
        try:
            app = f"ble-diag-console {version('ble-diag-console')}"
        except PackageNotFoundError:
            app = "ble-diag-console"
        return ReportPresenter(
            self.devices,
            self.profile,
            self.log_presenter,
            environment=Environment(app=app, os=platform.platform()),
            last_ota=self._last_ota.get,
        )

    @cached_property
    def log_level(self) -> QSettingsLogLevel:
        return QSettingsLogLevel()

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
            self.devices.transport(address), self.profile, self.notify_preferences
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
        """Build the OTA presenter for ``address``, which must have a session. One per
        session: it keeps the last OTA's outcome across the reboot (REQ-OTA-005)."""
        devices, profile, log = self.devices, self.profile, self.devices.log
        session = devices.session(address)
        if session is None:
            raise LookupError(f"no session for {address}")

        def remember(record: OtaRecord) -> None:
            self._last_ota[address] = record

        flow = OtaFlow(
            session,
            devices.transport(address),
            profile,
            wait_advertisement=lambda timeout: devices.wait_advertisement(address, timeout),
            log=lambda level, text: log.add(Level(level), text, address),
            on_record=remember,
        )
        version = profile.characteristic("firmware_version")

        def current_version() -> str | None:  # REQ-OTA-003: as last read
            recording = devices.recorder.recording(address)
            raw = recording.latest.get(version.uuid) if recording else None
            if raw is None:
                return None
            try:
                return str(version.value.decode(raw))
            except BleDiagError:
                return None

        return OtaPresenter(flow, current_version=current_version)
