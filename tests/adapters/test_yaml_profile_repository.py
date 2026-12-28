import pytest

from ble_diag_console.adapters.yaml_profile_repository import YamlProfileRepository
from ble_diag_console.domain.errors import ProfileValidationError
from ble_diag_console.domain.profile import AccessRequirement, Chart, Property
from ble_diag_console.domain.value_types import INT16, UINT16, StructType, Utf8Type
from ble_diag_console.infrastructure.resources import bundled_profile_repository


@pytest.fixture
def xiao():
    return bundled_profile_repository().get("xiao-esp32c3")


class TestBundledProfile:
    def test_services(self, xiao):
        assert [service.name for service in xiao.services] == [
            "diagnostics",
            "security",
            "settings",
            "ota",
        ]

    def test_diagnostics_characteristic_count(self, xiao):
        diagnostics = next(s for s in xiao.services if s.name == "diagnostics")
        assert len(diagnostics.characteristics) == 8

    def test_temperature_shape(self, xiao):
        temperature = xiao.characteristic("temperature")
        assert temperature.value is INT16
        assert temperature.scale == 0.01
        assert temperature.unit == "degC"
        assert temperature.properties == frozenset({Property.READ, Property.NOTIFY})
        assert temperature.write_requirement is AccessRequirement.NONE

    def test_lookup_by_uuid(self, xiao):
        by_uuid = xiao.characteristic("C8462A72-4D09-4AC9-85F8-0E5CB05099CF")
        assert by_uuid.name == "temperature"

    def test_settings_writes_inherit_encryption_requirement(self, xiao):
        label = xiao.characteristic("device_label")
        assert label.writable
        assert label.write_requirement is AccessRequirement.ENCRYPTION
        assert label.read_requirement is AccessRequirement.NONE
        assert label.value == Utf8Type(max_bytes=16)

    def test_factory_reset_constant(self, xiao):
        factory_reset = xiao.characteristic("factory_reset")
        assert factory_reset.const == 0xDEAD
        assert factory_reset.value is UINT16
        assert factory_reset.properties == frozenset({Property.WRITE})

    def test_ota_status_is_a_struct(self, xiao):
        status = xiao.characteristic("ota_status")
        assert isinstance(status.value, StructType)
        assert [field.name for field in status.value.fields] == ["state", "bytes_written"]

    def test_rssi_sentinel(self, xiao):
        rssi = xiao.characteristic("rssi")
        assert rssi.sentinels == {-128: "disconnected or read failed"}


class TestValidation:
    def test_empty_services_rejected(self):
        with pytest.raises(ProfileValidationError):
            YamlProfileRepository.loads("name: x\nservices: []\n")

    def test_unknown_value_type_rejected(self):
        text = (
            "name: x\n"
            "services:\n"
            "  - name: s\n"
            "    uuid: 0x1234\n"
            "    characteristics:\n"
            "      - name: c\n"
            "        uuid: 0x1235\n"
            "        properties: [read]\n"
            "        value: {type: float32}\n"
        )
        with pytest.raises(ProfileValidationError):
            YamlProfileRepository.loads(text)

    def test_duplicate_uuid_rejected(self):
        text = (
            "name: x\n"
            "services:\n"
            "  - name: s\n"
            "    uuid: 0x1234\n"
            "    characteristics:\n"
            "      - name: a\n"
            "        uuid: 0x1235\n"
            "        properties: [read]\n"
            "        value: {type: uint8}\n"
            "      - name: b\n"
            "        uuid: 0x1235\n"
            "        properties: [read]\n"
            "        value: {type: uint8}\n"
        )
        with pytest.raises(ProfileValidationError):
            YamlProfileRepository.loads(text)

    def test_non_little_endian_rejected(self):
        with pytest.raises(ProfileValidationError):
            YamlProfileRepository.loads("name: x\nbyte_order: big\nservices: []\n")


def _one_characteristic(extra: str, value: str = "{type: uint8}") -> str:
    return (
        "name: x\n"
        "services:\n"
        "  - name: s\n"
        '    uuid: "0x1234"\n'
        "    characteristics:\n"
        "      - name: c\n"
        '        uuid: "0x1235"\n'
        "        properties: [read, notify]\n"
        f"        value: {value}\n"
        f"{extra}"
    )


class TestChart:
    def test_chart_defaults_to_none(self):
        profile = YamlProfileRepository.loads(_one_characteristic(""))
        assert profile.characteristic("c").chart is None

    def test_chart_true_has_no_bounds(self):
        profile = YamlProfileRepository.loads(_one_characteristic("        chart: true\n"))
        assert profile.characteristic("c").chart == Chart()

    def test_chart_mapping_gives_bounds(self):
        text = _one_characteristic("        chart: {low: -100, high: -30}\n")
        chart = YamlProfileRepository.loads(text).characteristic("c").chart
        assert chart == Chart(low=-100.0, high=-30.0)

    @pytest.mark.parametrize(
        ("chart", "message"),
        [
            ("yes please", "must be true, false or a mapping"),
            ("{low: 5, high: 5}", "'low' must be less than 'high'"),
            ("{low: a}", "'low' must be a number"),
            ("{color: red}", "unknown keys"),
            ("{threshold: missing}", "is not a characteristic"),
        ],
    )
    def test_invalid_chart_is_rejected(self, chart, message):
        with pytest.raises(ProfileValidationError, match=message):
            YamlProfileRepository.loads(_one_characteristic(f"        chart: {chart}\n"))

    def test_chart_only_applies_to_integers(self):
        with pytest.raises(ProfileValidationError, match="integer types"):
            YamlProfileRepository.loads(
                _one_characteristic("        chart: true\n", value="{type: utf8}")
            )

    def test_record_only_applies_to_integers_and_structs(self):
        with pytest.raises(ProfileValidationError, match="integer and struct"):
            YamlProfileRepository.loads(
                _one_characteristic("        record: true\n", value="{type: utf8}")
            )

    def test_bundled_profile_charts_and_records(self):
        from ble_diag_console.infrastructure.resources import bundled_profile_repository

        profile = bundled_profile_repository().get("xiao-esp32c3")
        charted = {c.name: c.chart for c in profile.characteristics() if c.chart}
        recorded = [c.name for c in profile.characteristics() if c.record]
        assert charted["temperature"].threshold == "temperature_threshold"
        assert set(charted) == {"temperature", "free_heap", "rssi"}
        assert recorded == ["temperature", "uptime", "free_heap", "rssi", "ota_status"]
