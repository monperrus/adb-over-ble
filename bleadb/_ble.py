"""Get BLE channels from the phone: this computer advertises a request, the phone app connects.

The phone calls because this computer has a fixed address and the phone a rotating one. In the other
direction, Linux has the Bluetooth controller resolve the phone's address, without always giving it
the phone's key: the connection then never opens.
"""

from __future__ import annotations

import asyncio
import secrets
import socket
import struct
from typing import Annotated

from dbus_fast import BusType, DBusError, PropertyAccess, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.annotations import DBusSignature, DBusStr, DBusUInt32
from dbus_fast.service import ServiceInterface, dbus_method, dbus_property

SERVICE_UUID = "b1eadb00-7c1e-4d5a-9f0e-5a6d3c2e1f47"
"""Same value as TunnelService.SERVICE_UUID in the Android app."""

MAX_PACKET = 4096
"""Both directions. Android accepts more, but transfers with 16 or 64 kB packets stall."""

ADVERTISEMENT_PATH = "/net/monperrus/bleadb/request"
ADVERTISING_INTERVAL_MS = 100


def request_payload(psm: int, nonce: bytes) -> bytes:
    """Encode a request: L2CAP port (uint16, little endian), then an id the phone answers once."""
    return struct.pack("<H", psm) + nonce


class _Request(ServiceInterface):
    """The advertisement object that BlueZ reads."""

    def __init__(self, payload: bytes) -> None:
        super().__init__("org.bluez.LEAdvertisement1")
        self._payload = payload

    @dbus_method(name="Release")
    def release(self) -> Annotated[None, DBusSignature("")]:
        """BlueZ dropped the advertisement; waiting for the phone then times out."""

    @dbus_property(access=PropertyAccess.READ, name="Type")
    def kind(self) -> DBusStr:
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ, name="ServiceData")
    def service_data(self) -> Annotated[dict[str, Variant], DBusSignature("a{sv}")]:
        return {SERVICE_UUID: Variant("ay", self._payload)}

    @dbus_property(access=PropertyAccess.READ, name="MinInterval")
    def min_interval(self) -> DBusUInt32:
        return ADVERTISING_INTERVAL_MS

    @dbus_property(access=PropertyAccess.READ, name="MaxInterval")
    def max_interval(self) -> DBusUInt32:
        return ADVERTISING_INTERVAL_MS


def _listen() -> socket.socket:
    """Listen on a free LE L2CAP port."""
    if not hasattr(socket, "BDADDR_LE_PUBLIC"):
        raise OSError(
            "this Python was built without Bluetooth LE sockets (uv's own builds are)\n"
            "  fix: install bleadb with the system Python, /usr/bin/python3"
        )
    listener = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP)
    try:
        listener.bind((socket.BDADDR_ANY, 0, 0, socket.BDADDR_LE_PUBLIC))
        # HIGH refuses a key made without confirmation on both screens: adb does not authenticate
        # the phone, so the pairing has to. struct bt_security { __u8 level; __u8 key_size; }
        security = struct.pack("BB", socket.BT_SECURITY_HIGH, 0)
        listener.setsockopt(socket.SOL_BLUETOOTH, socket.BT_SECURITY, security)
        listener.setsockopt(socket.SOL_BLUETOOTH, socket.BT_RCVMTU, struct.pack("H", MAX_PACKET))
        listener.listen(1)
    except BaseException:
        listener.close()
        raise
    return listener


def _accept(listener: socket.socket, timeout: float, address: str | None) -> socket.socket:
    listener.settimeout(timeout)
    while True:
        channel, peer = listener.accept()
        if address is None or peer[0].upper() == address.upper():
            channel.settimeout(None)
            return channel
        channel.close()


async def _request_channel(timeout: float, address: str | None) -> socket.socket:
    with _listen() as listener:
        payload = request_payload(listener.getsockname()[1], secrets.token_bytes(4))
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        try:
            bus.export(ADVERTISEMENT_PATH, _Request(payload))
            adapter = "/org/bluez/hci0"
            introspection = await bus.introspect("org.bluez", adapter)
            proxy = bus.get_proxy_object("org.bluez", adapter, introspection)
            manager = proxy.get_interface("org.bluez.LEAdvertisingManager1")
            await manager.call_register_advertisement(ADVERTISEMENT_PATH, {})  # type: ignore[attr-defined]
            return await asyncio.to_thread(_accept, listener, timeout, address)
        finally:
            bus.disconnect()  # BlueZ stops advertising when its client leaves.


def connect(timeout: float, address: str | None = None) -> socket.socket:
    """Return an encrypted channel to a paired phone running the app."""
    try:
        return asyncio.run(_request_channel(timeout, address))
    except TimeoutError:
        raise TimeoutError(
            f"no phone answered within {timeout:g}s\n"
            "  fix: open the 'BLE adb' app on the paired phone, check that Bluetooth is on"
        ) from None
    except DBusError as error:
        raise OSError(f"BlueZ cannot advertise: {error.text}\n  fix: turn Bluetooth on") from error


def packet_size(channel: socket.socket) -> int:
    """Return how many bytes to send at a time on this channel."""
    raw = channel.getsockopt(socket.SOL_BLUETOOTH, socket.BT_SNDMTU, 2)
    return min(MAX_PACKET, int(struct.unpack("H", raw)[0]))
