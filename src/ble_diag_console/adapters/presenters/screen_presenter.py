"""Which device the window shows, and what the right side shows for it.

Qt-independent navigation rules. Requirement IDs refer to
``docs/20-requirements/requirements.md``.
"""

from dataclasses import dataclass
from enum import Enum


class RightPane(Enum):
    NOTHING = "nothing"  # no device chosen yet
    ADVERTISEMENT = "advertisement"  # an unconnected device: what it advertises
    DEVICE = "device"  # a device with a session: its tabs


class Tab(Enum):
    DIAGNOSTICS = "diagnostics"
    SETTINGS = "settings"
    OTA = "ota"


@dataclass(frozen=True)
class Screen:
    viewed: str | None = None  # address of the viewed device (REQ-UI-001)
    list_visible: bool = True  # REQ-UI-002


class ScreenPresenter:
    def __init__(self) -> None:
        self.screen = Screen()

    def select(self, address: str) -> None:
        """The user picks a row of the device list."""
        self.screen = Screen(address, self.screen.list_visible)

    def user_connected(self, address: str) -> Tab:
        """REQ-CON-004: a connection the user asked for shows that device's Diagnostics.
        Auto-reconnect and the OTA reconnect never come through here."""
        self.screen = Screen(address, self.screen.list_visible)
        return Tab.DIAGNOSTICS

    def toggle_list(self) -> bool:
        """REQ-UI-002; returns whether the list is now visible."""
        self.screen = Screen(self.screen.viewed, not self.screen.list_visible)
        return self.screen.list_visible

    def right_pane(self, *, has_session: bool) -> RightPane:
        """What to show for the viewed device; ``has_session`` describes that device."""
        if self.screen.viewed is None:
            return RightPane.NOTHING
        return RightPane.DEVICE if has_session else RightPane.ADVERTISEMENT

    def is_viewed(self, address: str) -> bool:
        return self.screen.viewed == address
