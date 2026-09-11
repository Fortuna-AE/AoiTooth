import pytest

from ble_diag_console.domain.errors import EncodingError, ValueLengthError, ValueRangeError
from ble_diag_console.domain.value_types import (
    INT16,
    UINT8,
    UINT32,
    BytesType,
    IntType,
    StructField,
    StructType,
    Utf8Type,
)


class TestIntType:
    def test_little_endian_roundtrip(self):
        assert INT16.decode(b"\x2c\x01") == 300
        assert INT16.encode(300) == b"\x2c\x01"

    def test_signed_minimum(self):
        assert IntType(bits=8, signed=True).decode(b"\x80") == -128

    def test_unsigned_maximum(self):
        assert UINT8.decode(b"\xff") == 255

    def test_wrong_length_rejected(self):
        with pytest.raises(ValueLengthError):
            UINT32.decode(b"\x00\x00")

    def test_out_of_range_rejected(self):
        with pytest.raises(ValueRangeError):
            UINT8.encode(256)
        with pytest.raises(ValueRangeError):
            UINT8.encode(-1)

    def test_bool_is_not_an_int(self):
        with pytest.raises(EncodingError):
            UINT8.encode(True)


class TestUtf8Type:
    def test_roundtrip(self):
        assert Utf8Type().decode(b"xiao") == "xiao"
        assert Utf8Type().encode("xiao") == b"xiao"

    def test_max_bytes_enforced_both_ways(self):
        with pytest.raises(ValueLengthError):
            Utf8Type(max_bytes=4).encode("toolong")
        with pytest.raises(ValueLengthError):
            Utf8Type(max_bytes=4).decode(b"toolong")

    def test_invalid_utf8_rejected(self):
        with pytest.raises(EncodingError):
            Utf8Type().decode(b"\xff\xfe")


class TestBytesType:
    def test_roundtrip(self):
        assert BytesType().decode(b"\x01\x02") == b"\x01\x02"
        assert BytesType(max_len=512).encode(bytearray(b"\x03")) == b"\x03"

    def test_max_len_enforced(self):
        with pytest.raises(ValueLengthError):
            BytesType(max_len=2).encode(b"\x00\x00\x00")


class TestStructType:
    layout = StructType(
        fields=(
            StructField(name="state", type=UINT8),
            StructField(name="bytes_written", type=UINT32),
        )
    )

    def test_decode(self):
        assert self.layout.decode(b"\x01\x10\x00\x00\x00") == {
            "state": 1,
            "bytes_written": 16,
        }

    def test_encode_roundtrip(self):
        payload = {"state": 2, "bytes_written": 4096}
        assert self.layout.decode(self.layout.encode(payload)) == payload

    def test_wrong_length_rejected(self):
        with pytest.raises(ValueLengthError):
            self.layout.decode(b"\x01\x10\x00")

    def test_missing_field_rejected(self):
        with pytest.raises(EncodingError):
            self.layout.encode({"state": 1})
