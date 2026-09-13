import pytest

from ble_diag_console.adapters.codec import Codec
from ble_diag_console.domain.errors import EncodingError, ValueRangeError
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def codec():
    return Codec(bundled_profile_repository().get("xiao-esp32c3"))


class TestDecode:
    def test_scaled_temperature(self, codec):
        decoded = codec.decode("temperature", b"\x2c\x09")
        assert decoded.value == pytest.approx(23.48)
        assert decoded.numeric == 2348
        assert decoded.unit == "degC"
        assert str(decoded) == "23.48 degC"

    def test_sentinel_rssi(self, codec):
        decoded = codec.decode("rssi", b"\x80")
        assert decoded.is_sentinel
        assert decoded.value is None
        assert str(decoded) == "disconnected or read failed"

    def test_enum_label(self, codec):
        decoded = codec.decode("power_save_mode", b"\x01")
        assert decoded.label == "enabled"
        assert decoded.numeric == 1
        assert str(decoded) == "enabled (1)"

    def test_string_value(self, codec):
        assert codec.decode("firmware_version", b"1.4.2").value == "1.4.2"

    def test_struct_value(self, codec):
        decoded = codec.decode("ota_status", b"\x01\x10\x00\x00\x00")
        assert decoded.value == {"state": 1, "bytes_written": 16}
        assert str(decoded) == "state=1, bytes_written=16"


class TestEncode:
    def test_scaled_float_is_rounded_to_raw_units(self, codec):
        assert codec.encode("temperature_threshold", 25.0) == b"\xc4\x09"

    def test_enum_label_accepted(self, codec):
        assert codec.encode("connection_priority", "low_power") == b"\x01"

    def test_unknown_enum_label_rejected(self, codec):
        with pytest.raises(EncodingError):
            codec.encode("connection_priority", "turbo")

    def test_constant_characteristic(self, codec):
        assert codec.encode("factory_reset", None) == b"\xad\xde"
        assert codec.encode("factory_reset", 0xDEAD) == b"\xad\xde"
        with pytest.raises(ValueRangeError):
            codec.encode("factory_reset", 0x1234)

    def test_out_of_range_rejected(self, codec):
        with pytest.raises(ValueRangeError):
            codec.encode("power_save_mode", 999)
