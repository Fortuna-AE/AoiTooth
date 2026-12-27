from ble_diag_console.adapters.presenters.screen_presenter import RightPane, ScreenPresenter, Tab


def test_nothing_is_shown_before_a_device_is_chosen():
    assert ScreenPresenter().right_pane(has_session=False) is RightPane.NOTHING


def test_selecting_an_unconnected_device_shows_its_advertisement():
    screen = ScreenPresenter()
    screen.select("AA")
    assert screen.is_viewed("AA")
    assert screen.right_pane(has_session=False) is RightPane.ADVERTISEMENT


def test_user_connect_views_that_device_on_diagnostics():
    screen = ScreenPresenter()
    screen.select("AA")
    assert screen.user_connected("BB") is Tab.DIAGNOSTICS
    assert screen.is_viewed("BB")
    assert screen.right_pane(has_session=True) is RightPane.DEVICE


def test_closing_the_viewed_device_falls_back_to_its_advertisement():
    screen = ScreenPresenter()
    screen.user_connected("AA")
    # The row stays; only the session ends.
    assert screen.right_pane(has_session=False) is RightPane.ADVERTISEMENT


def test_toggle_list_keeps_the_viewed_device():
    screen = ScreenPresenter()
    screen.select("AA")
    assert screen.toggle_list() is False
    assert screen.toggle_list() is True
    assert screen.is_viewed("AA")
