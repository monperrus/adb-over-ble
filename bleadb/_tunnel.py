"""Relay local TCP connections (from the adb server) to BLE channels, one channel each."""

from __future__ import annotations

import socket
import sys
import threading
from collections.abc import Callable

RECEIVE_SIZE = 65535


def _log(message: str) -> None:
    print(f"bleadb: {message}", file=sys.stderr)


def _copy(source: socket.socket, sink: socket.socket, chunk: int) -> None:
    """Copy until either side ends, then shut both down so that the opposite copy ends too."""
    try:
        while data := source.recv(chunk):
            sink.sendall(data)
    except OSError:
        pass  # A reset on either side ends the relay like an orderly close.
    finally:
        for end in (source, sink):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # Already closed by the peer.


def relay(tcp: socket.socket, channel: socket.socket, packet: int) -> None:
    """Relay both ways until one side closes, sending the phone at most `packet` bytes at once."""
    with tcp, channel:
        upstream = threading.Thread(target=_copy, args=(tcp, channel, packet), daemon=True)
        upstream.start()
        # A channel keeps packet boundaries: a shorter read would drop the end of a packet.
        _copy(channel, tcp, RECEIVE_SIZE)
        upstream.join()


class Tunnel:
    """A loopback TCP port whose connections reach the phone's adbd."""

    def __init__(
        self,
        connect: Callable[[], socket.socket],
        packet_size: Callable[[socket.socket], int],
        port: int = 0,
    ) -> None:
        self._connect = connect
        self._packet_size = packet_size
        self._listener = socket.create_server(("127.0.0.1", port))
        self.port: int = self._listener.getsockname()[1]

    def _handle(self, tcp: socket.socket) -> None:
        try:
            channel = self._connect()
        except OSError as error:
            _log(f"cannot open the BLE channel: {error}")
            tcp.close()
            return
        relay(tcp, channel, self._packet_size(channel))

    def serve_forever(self) -> None:
        """Accept connections until `close` is called."""
        while True:
            try:
                tcp, _ = self._listener.accept()
            except OSError:
                return  # The listener was closed.
            tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self._handle, args=(tcp,), daemon=True).start()

    def start(self) -> None:
        """Serve in a background thread."""
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def close(self) -> None:
        """Stop accepting; relays under way end with their connections."""
        try:
            self._listener.shutdown(socket.SHUT_RDWR)  # Wakes a blocked accept().
        except OSError:
            pass
        self._listener.close()
