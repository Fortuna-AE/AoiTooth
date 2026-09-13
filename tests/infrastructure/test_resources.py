"""Every bundled profile must parse and build a codec.

This used to be ``__main__.py``'s job (a "profile smoke" you ran by hand /
in CI), back when the entry point had nothing else to do. Now that
``__main__.py`` launches the GUI, this check lives here instead so it stays an
automated regression test rather than a manual command.
"""

from ble_diag_console.adapters.codec import Codec
from ble_diag_console.domain.errors import BleDiagError
from ble_diag_console.infrastructure.container import Container
from ble_diag_console.infrastructure.resources import bundled_profile_repository


def test_every_bundled_profile_loads_and_builds_a_codec():
    repository = bundled_profile_repository()
    names = repository.available()
    assert names, "no bundled profiles found"

    for name in names:
        profile = repository.get(name)  # raises BleDiagError on an invalid profile
        Codec(profile)  # constructs without raising


def test_xiao_esp32c3_profile_shape():
    profile = bundled_profile_repository().get("xiao-esp32c3")
    characteristic_count = sum(len(service.characteristics) for service in profile.services)

    assert len(profile.services) == 3
    assert characteristic_count == 18
    assert profile.targets_firmware_contract == "0.8.0"


def test_container_validates_the_configured_profile_eagerly():
    """Mirrors what ``__main__.py`` does before opening any window."""
    container = Container()
    try:
        _ = container.profile
    except BleDiagError as exc:
        raise AssertionError(f"bundled default profile should be valid: {exc}") from exc
