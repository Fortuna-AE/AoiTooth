"""ATT error responses from bleak become AttError with code and name (REQ-WRT-006).
No radio: a stand-in client raises what bleak's CoreBluetooth backend raises."""

import asyncio

import pytest
from bleak.exc import BleakGATTProtocolError

from ble_diag_console.adapters.bleak_transport import BleakTransport
from ble_diag_console.domain.errors import AttError


class RejectingClient:
    def __init__(self, code):
        self.code = code

    async def read_gatt_char(self, uuid):
        raise BleakGATTProtocolError(self.code)

    async def write_gatt_char(self, uuid, data, response=True):
        raise BleakGATTProtocolError(self.code)

    async def start_notify(self, uuid, handler):
        raise BleakGATTProtocolError(self.code)


def transport_with(client):
    transport = BleakTransport()
    transport._client = client
    return transport


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (0x0D, "ATT 0x0D Invalid Attribute Value Length"),
        (0x0F, "ATT 0x0F Insufficient Encryption"),
        (0x13, "ATT 0x13 Value Not Allowed"),
        (0x80, "ATT 0x80 Unknown Error"),
    ],
)
def test_write_rejection_names_the_att_error(code, text):
    transport = transport_with(RejectingClient(code))

    with pytest.raises(AttError) as error:
        asyncio.run(transport.write("u", b"\x00"))

    assert str(error.value) == text
    assert error.value.code == code


def test_read_and_subscribe_rejections_are_translated_too():
    transport = transport_with(RejectingClient(0x02))

    with pytest.raises(AttError, match="Read Not Permitted"):
        asyncio.run(transport.read("u"))
    with pytest.raises(AttError, match="Read Not Permitted"):
        asyncio.run(transport.subscribe("u", lambda _: None))
