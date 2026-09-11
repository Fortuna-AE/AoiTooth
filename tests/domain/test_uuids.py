import pytest

from ble_diag_console.domain.uuids import normalize_uuid


def test_dashed_128_bit_is_lowercased():
    assert (
        normalize_uuid("C8462A72-4D09-4AC9-85F8-0E5CB05099CF")
        == "c8462a72-4d09-4ac9-85f8-0e5cb05099cf"
    )


def test_compact_128_bit_gets_hyphens():
    assert (
        normalize_uuid("c8462a724d094ac985f80e5cb05099cf") == "c8462a72-4d09-4ac9-85f8-0e5cb05099cf"
    )


@pytest.mark.parametrize("value", ["0x2A00", "2a00", "00002A00"])
def test_short_uuid_expands_with_base(value):
    assert normalize_uuid(value) == "00002a00-0000-1000-8000-00805f9b34fb"


@pytest.mark.parametrize("value", ["", "not-a-uuid", "12345", "zzzz"])
def test_invalid_values_rejected(value):
    with pytest.raises(ValueError):
        normalize_uuid(value)
