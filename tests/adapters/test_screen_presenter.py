from ble_diag_console.adapters.presenters.screen_presenter import (
    Page,
    RightPane,
    ScreenPresenter,
    Tab,
    matches,
)


def test_the_window_opens_on_the_index_with_nothing_viewed():
    screen = ScreenPresenter()
    assert screen.screen.page is Page.INDEX
    assert screen.right_pane(has_session=False) is RightPane.NOTHING


def test_selecting_an_unconnected_device_opens_its_page_on_the_advertisement():
    screen = ScreenPresenter()
    screen.select("AA")
    assert screen.is_open("AA")
    assert screen.right_pane(has_session=False) is RightPane.ADVERTISEMENT


def test_user_connect_opens_that_device_on_diagnostics():
    screen = ScreenPresenter()
    screen.select("AA")
    assert screen.user_connected("BB") is Tab.DIAGNOSTICS
    assert screen.is_open("BB")
    assert screen.right_pane(has_session=True) is RightPane.DEVICE


def test_closing_the_viewed_device_falls_back_to_its_advertisement():
    screen = ScreenPresenter()
    screen.user_connected("AA")
    # The row stays; only the session ends.
    assert screen.right_pane(has_session=False) is RightPane.ADVERTISEMENT


def test_back_to_the_index_remembers_the_viewed_device():
    screen = ScreenPresenter()
    screen.select("AA")
    screen.show_index()
    assert screen.screen.page is Page.INDEX
    assert screen.is_viewed("AA") and not screen.is_open("AA")


def test_toggle_page_goes_between_the_index_and_the_viewed_device():
    screen = ScreenPresenter()
    assert screen.toggle_page() is Page.INDEX  # nothing viewed yet: stays
    screen.select("AA")
    assert screen.toggle_page() is Page.INDEX
    assert screen.toggle_page() is Page.DEVICE
    assert screen.is_open("AA")


def test_filter_matches_every_word_in_any_text_ignoring_case():
    assert matches("", "XIAO-A")
    assert matches("xiao", "XIAO-A", "AA:AA")
    assert matches("xiao aa:", "XIAO-A", "AA:AA")
    assert not matches("xiao bb", "XIAO-A", "AA:AA")
