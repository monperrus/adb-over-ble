"""The relay, against an in-process phone: SEQPACKET pairs keep boundaries as L2CAP does."""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from bleadb import _ble, _cli
from bleadb._tunnel import Tunnel

MTU = 990


def _echo(phone: socket.socket, sizes: list[int]) -> None:
    with phone:
        while packet := phone.recv(65535):
            sizes.append(len(packet))
            phone.sendall(packet)


@pytest.fixture
def sizes() -> list[int]:
    return []


@pytest.fixture
def tunnel(sizes: list[int]) -> Iterator[Tunnel]:
    def connect() -> socket.socket:
        host, phone = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        threading.Thread(target=_echo, args=(phone, sizes), daemon=True).start()
        return host

    tunnel = Tunnel(connect, lambda channel: MTU)
    tunnel.start()
    yield tunnel
    tunnel.close()


def _read_exactly(client: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        data += client.recv(65536)
    return data


def test_bytes_survive_both_directions_within_mtu(tunnel: Tunnel, sizes: list[int]) -> None:
    blob = os.urandom(1_000_000)
    with socket.create_connection(("127.0.0.1", tunnel.port), timeout=20) as client:
        threading.Thread(target=client.sendall, args=(blob,), daemon=True).start()
        assert _read_exactly(client, len(blob)) == blob
    assert max(sizes) <= MTU


def test_connections_are_independent(tunnel: Tunnel) -> None:
    address = ("127.0.0.1", tunnel.port)
    with (
        socket.create_connection(address, timeout=5) as one,
        socket.create_connection(address, timeout=5) as two,
    ):
        one.sendall(b"one")
        two.sendall(b"two")
        assert (_read_exactly(one, 3), _read_exactly(two, 3)) == (b"one", b"two")


def test_phone_hangup_reaches_the_client() -> None:
    def connect() -> socket.socket:
        host, phone = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        phone.close()
        return host

    _assert_closed(connect)


def test_failed_channel_closes_the_client(capsys: pytest.CaptureFixture[str]) -> None:
    def connect() -> socket.socket:
        raise TimeoutError("timed out")

    _assert_closed(connect)
    assert "timed out" in capsys.readouterr().err


def _assert_closed(connect: Callable[[], socket.socket]) -> None:
    tunnel = Tunnel(connect, lambda channel: MTU)
    tunnel.start()
    with socket.create_connection(("127.0.0.1", tunnel.port), timeout=5) as client:
        assert client.recv(1) == b""
    tunnel.close()


def test_request_payload_is_port_then_id() -> None:
    assert _ble.request_payload(0x80, b"abcd") == b"\x80\x00abcd"


def _fake_adb(tmp_path: Path, connect_output: str) -> str:
    adb = tmp_path / "adb"
    adb.write_text(
        f'#!/bin/sh\necho "$@" >> {tmp_path}/calls\n'
        f'case $1 in connect) echo "{connect_output}";; -s) exit 7;; esac\n'
    )
    adb.chmod(0o755)
    return str(adb)


def test_run_adb_returns_the_remote_status_and_disconnects(tmp_path: Path, tunnel: Tunnel) -> None:
    adb = _fake_adb(tmp_path, "connected to x")
    assert _cli.run_adb(adb, tunnel, ["shell", "exit 7"]) == 7
    serial = f"127.0.0.1:{tunnel.port}"
    assert (tmp_path / "calls").read_text().splitlines() == [
        f"connect {serial}",
        f"-s {serial} shell exit 7",
        f"disconnect {serial}",
    ]


def test_run_adb_refuses_a_failed_connect_that_exits_0(tmp_path: Path, tunnel: Tunnel) -> None:
    adb = _fake_adb(tmp_path, "failed to connect to x")
    with pytest.raises(_cli.TransportError, match="adb tcpip 5555"):
        _cli.run_adb(adb, tunnel, ["shell", "id"])
