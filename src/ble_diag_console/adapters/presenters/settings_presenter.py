"""Settings ViewModel: formats writable characteristics for the GUI's Settings tab,
and encodes/decodes user input through the profile's codec. Qt-independent.

Scope mirrors ``DiagnosticsPresenter``'s approach — profile-driven, no hardcoded
characteristic names: every characteristic that is writable *and* either also
readable (a normal read/write setting) or has a fixed ``const`` (a write-only
action like factory reset). This cleanly excludes write-only characteristics
with hand-rolled framing and no fixed value — e.g. OTA control/data, which
aren't plain settings and would be actively wrong to expose as a free-text field.
"""

from dataclasses import dataclass, field

from ...application.settings import SettingsSession
from ...domain.errors import EncodingError
from ...domain.profile import AccessRequirement, Characteristic, Profile
from ...domain.value_types import IntType, Utf8Type
from ..codec import Codec


@dataclass(frozen=True)
class SettingsFieldViewModel:
    name: str
    service: str
    is_action: bool  # True: write-only const, rendered as a single button (no current value)
    requires_encryption: bool
    current_display: str | None = None  # human-readable, for the "現在: ..." caption
    edit_value: str | None = None  # pre-fills a line edit; always round-trips via parse_input
    enum_labels: tuple[str, ...] = field(default_factory=tuple)


class SettingsPresenter:
    def __init__(self, session: SettingsSession, profile: Profile) -> None:
        self._session = session
        self._codec = Codec(profile)
        self._fields: dict[str, tuple[str, Characteristic]] = {
            characteristic.name: (service.name, characteristic)
            for service in profile.services
            for characteristic in service.characteristics
            if characteristic.writable
            and (characteristic.readable or characteristic.const is not None)
        }

    @property
    def field_names(self) -> list[str]:
        return list(self._fields)

    async def load_current_values(self) -> dict[str, SettingsFieldViewModel]:
        return {name: await self._load_one(name) for name in self._fields}

    async def reload_field(self, name: str) -> SettingsFieldViewModel:
        """Re-read one field — call after a successful write so the GUI can show
        the new value instead of the one seen at bind time."""
        return await self._load_one(name)

    async def write(self, name: str, value: object) -> None:
        """Encode ``value`` and write it. Pass ``None`` for an action field (e.g.
        factory reset) to write its fixed ``const``."""
        raw = self._codec.encode(name, value)
        await self._session.write(name, raw)

    def parse_input(self, name: str, text: str) -> object:
        """Turn a line-edit string into a value :meth:`write` (via the codec) accepts."""
        _, characteristic = self._fields[name]
        spec = characteristic.value
        if characteristic.enum:
            return text  # a label; the codec maps it back to its integer
        if isinstance(spec, IntType):
            return float(text) if characteristic.scale is not None else int(text)
        if isinstance(spec, Utf8Type):
            return text
        raise EncodingError(f"{name} does not support free-text input")

    async def _load_one(self, name: str) -> SettingsFieldViewModel:
        service_name, characteristic = self._fields[name]
        requires_encryption = characteristic.write_requirement == AccessRequirement.ENCRYPTION
        enum_labels = tuple(characteristic.enum.values())

        if not characteristic.readable:
            return SettingsFieldViewModel(
                name, service_name, is_action=True, requires_encryption=requires_encryption
            )

        try:
            raw = await self._session.read(name)
            decoded = self._codec.decode(name, raw)
            # The plain label (e.g. "disabled"), not "disabled (0)" — it must
            # round-trip as one of enum_labels so the GUI can preselect a dropdown.
            display = decoded.label if decoded.label is not None else str(decoded)
            edit_value = (
                display if characteristic.enum else self._edit_text(characteristic, decoded)
            )
        except Exception as exc:  # surfaced as a field message, not a crash
            display = f"読み取り失敗: {exc}"
            edit_value = None

        return SettingsFieldViewModel(
            name,
            service_name,
            is_action=False,
            requires_encryption=requires_encryption,
            current_display=display,
            edit_value=edit_value,
            enum_labels=enum_labels,
        )

    @staticmethod
    def _edit_text(characteristic: Characteristic, decoded) -> str:
        """A plain string for ``decoded``'s value that :meth:`parse_input` can turn
        back into the same value — unlike ``str(decoded)``, which may carry a unit
        suffix (e.g. ``"23.10 degC"``) that ``parse_input`` does not expect."""
        if isinstance(characteristic.value, IntType) and characteristic.scale is not None:
            return f"{decoded.value:.2f}"
        return str(decoded.value)
