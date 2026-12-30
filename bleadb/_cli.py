"""Command line of bleadb."""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys

from bleadb import _ble
from bleadb._tunnel import Tunnel

EXIT_TRANSPORT = 255
"""The phone was not reached, as opposed to a status of the remote command (like ssh)."""


class TransportError(Exception):
    """The phone cannot be reached; the message says what to do."""


def adb_connect(adb: str, serial: str) -> None:
    """Attach the adb server to the tunnel; `adb connect` may exit 0 on failure."""
    result = subprocess.run([adb, "connect", serial], capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    if result.returncode != 0 or not output.startswith(("connected to", "already connected to")):
        raise TransportError(
            f"adb connect: {output}\n"
            "  fix: over USB, run `adb tcpip 5555` (needed after each reboot of the phone)\n"
            "  and accept this computer's key on the phone"
        )


def run_adb(adb: str, tunnel: Tunnel, command: list[str]) -> int:
    """Run one adb command through the tunnel and return its exit status."""
    serial = f"127.0.0.1:{tunnel.port}"
    tunnel.start()
    try:
        adb_connect(adb, serial)
        return subprocess.run([adb, "-s", serial, *command]).returncode
    finally:
        subprocess.run([adb, "disconnect", serial], capture_output=True)
        tunnel.close()


def _shell(args: argparse.Namespace) -> int:
    # `adb connect` gives up after 10 s, a BLE link can take longer: open the channel first.
    ready = [_ble.connect(args.timeout, args.address)]

    def connect() -> socket.socket:
        return ready.pop() if ready else _ble.connect(args.timeout, args.address)

    return run_adb(args.adb, Tunnel(connect, _ble.packet_size, args.port), ["shell", *args.command])


def _tunnel(args: argparse.Namespace) -> int:
    tunnel = Tunnel(lambda: _ble.connect(args.timeout, args.address), _ble.packet_size, args.port)
    serial = f"127.0.0.1:{tunnel.port}"
    if args.json:
        print(json.dumps({"serial": serial}), flush=True)
    else:
        print(f"adb connect {serial}", flush=True)
    try:
        tunnel.serve_forever()
    finally:
        tunnel.close()
    return 0


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--address", help="phone Bluetooth address (default: first to answer)")
    common.add_argument("--timeout", type=float, default=15.0, help="seconds to wait for the phone")
    parser = argparse.ArgumentParser(
        prog="bleadb",
        description="Run adb commands on an Android phone over Bluetooth Low Energy.",
        epilog="Exit status: that of the remote command; 255 when the phone is not reached.",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    shell = commands.add_parser("shell", parents=[common], help="run a command on the phone")
    shell.add_argument("--adb", default="adb", help="adb program to use")
    shell.add_argument("--port", type=int, default=0, help="local TCP port (default: any)")
    shell.add_argument(
        "command", nargs=argparse.REMAINDER, help="command (none: interactive shell)"
    )
    shell.set_defaults(run=_shell)

    tunnel = commands.add_parser(
        "tunnel", parents=[common], help="keep a local port open for any adb command"
    )
    tunnel.add_argument("--port", type=int, default=5556, help="local TCP port (0: any)")
    tunnel.add_argument("--json", action="store_true", help='print {"serial": ...}')
    tunnel.set_defaults(run=_tunnel)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command line and return the exit status."""
    args = _parser().parse_args(argv)
    try:
        status: int = args.run(args)
    except KeyboardInterrupt:
        return 130
    except (TransportError, OSError) as error:
        print(f"bleadb: {error}", file=sys.stderr)
        return EXIT_TRANSPORT
    return status


if __name__ == "__main__":
    sys.exit(main())
