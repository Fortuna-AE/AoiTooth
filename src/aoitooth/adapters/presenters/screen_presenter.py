"""Which page the window shows, and for which device.

Qt-independent navigation rules. The window has two pages: the device index and one
device's page; the breadcrumb leads back to the index. Requirement IDs refer to
``docs/20-requirements/requirements.md``.
"""

from dataclasses import dataclass
from enum import Enum


class Page(Enum):
    INDEX = "index"  # every device, grouped (REQ-UI-001)
    DEVICE = "device"  # the viewed device


class RightPane(Enum):
    """What the device page shows for the viewed device."""

    NOTHING = "nothing"  # no device chosen yet
    ADVERTISEMENT = "advertisement"  # an unconnected device: what it advertises
    DEVICE = "device"  # a device with a session: its tabs


class Tab(Enum):
    DIAGNOSTICS = "diagnostics"
    OTA = "ota"


@dataclass(frozen=True)
class Screen:
    viewed: str | None = None  # address of the viewed device (REQ-UI-001)
    page: Page = Page.INDEX


class ScreenPresenter:
    def __init__(self) -> None:
        self.screen = Screen()

    def select(self, address: str) -> None:
        """The user picks a row of the device index: open that device's page."""
        self.screen = Screen(address, Page.DEVICE)

    def user_connected(self, address: str) -> Tab:
        """REQ-CON-004: a connection the user asked for shows that device's Diagnostics.
        Auto-reconnect and the OTA reconnect never come through here."""
        self.screen = Screen(address, Page.DEVICE)
        return Tab.DIAGNOSTICS

    def show_index(self) -> None:
        """The breadcrumb or the rail leads back; the viewed device is remembered
        (REQ-UI-004)."""
        self.screen = Screen(self.screen.viewed, Page.INDEX)

    def toggle_page(self) -> Page:
        """REQ-UI-002: between the index and the last viewed device's page."""
        if self.screen.page is Page.DEVICE or self.screen.viewed is None:
            self.show_index()
        else:
            self.screen = Screen(self.screen.viewed, Page.DEVICE)
        return self.screen.page

    def right_pane(self, *, has_session: bool) -> RightPane:
        """What the device page shows; ``has_session`` describes the viewed device."""
        if self.screen.viewed is None:
            return RightPane.NOTHING
        return RightPane.DEVICE if has_session else RightPane.ADVERTISEMENT

    def is_viewed(self, address: str) -> bool:
        return self.screen.viewed == address

    def is_open(self, address: str) -> bool:
        """The device's own page is on screen."""
        return self.screen.page is Page.DEVICE and self.is_viewed(address)


def matches(query: str, *texts: str) -> bool:
    """The filter in the top bar: every word appears in one of ``texts``, case ignored."""
    words = query.casefold().split()
    haystack = " ".join(texts).casefold()
    return all(word in haystack for word in words)
