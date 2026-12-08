"""Profile-driven BLE diagnostics and OTA console."""

from importlib.metadata import PackageNotFoundError, version

# pyproject.toml is the single source of the version; read it from the installed metadata.
try:
    __version__ = version("ble-diag-console")
except PackageNotFoundError:  # running from a source tree without `pip install -e .`
    __version__ = "0.0.0+unknown"
