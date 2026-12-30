# adb over Bluetooth Low Energy

Run adb commands on an Android phone with no cable and no Wi-Fi. No root needed.

```bash
bleadb shell id          # uid=2000(shell), exit status of the remote command
bleadb shell             # interactive
bleadb tunnel            # keep a port open, then use any adb command:
adb connect 127.0.0.1:5556
adb -s 127.0.0.1:5556 logcat
```

adb itself speaks USB and TCP, not Bluetooth. `bleadb` carries its TCP connection over BLE, between a
command line on Linux and a small Android app.

## Setup

**Computer**: Linux with BlueZ, `adb`, and a Python 3.14 built with Bluetooth headers. The system
Python of a distribution usually is; the builds that uv downloads are not.

```bash
git clone https://github.com/monperrus/adb-over-ble && cd adb-over-ble
uv venv --python /usr/bin/python3 && uv pip install -e '.[dev]'
```

**Phone**: Android 12 or later, Bluetooth on, paired with the computer (confirm the code on both
screens), USB debugging on. Wireless debugging alone is not enough: Android ends it when the phone
leaves its Wi-Fi.

Once, over USB or wireless adb:

```bash
android/build.sh         # needs a JDK and the Android SDK, not Gradle
adb install android/build/bleadb.apk
adb tcpip 5555           # again after each reboot of the phone
```

Then open the *BLE adb* app and allow *Nearby devices*. It keeps running behind a notification.

## How it works

```
adb server -- TCP loopback -- bleadb ~~ BLE L2CAP channel ~~ app -- TCP loopback -- adbd:5555
```

1. `adb tcpip 5555` makes the phone's own adb daemon, adbd, listen on TCP. An ordinary app may connect
   to it on loopback.
2. `bleadb` listens on an L2CAP channel and advertises a request: a service UUID, the L2CAP port
   (PSM) and a random id.
3. The app scans for that UUID, checks that the computer is paired, and opens an encrypted L2CAP
   channel to it. L2CAP connection-oriented channels are BLE's byte pipes: there is no GATT service.
4. Both ends copy bytes. Each connection of the adb server gets its own channel.

The commands are run by adbd, thus as the `shell` user with the permissions they have over USB. An app
that ran the commands itself would only have its own permissions.

## Security

- The phone only answers paired computers, and adbd still checks the computer's adb key.
- adb does not authenticate the phone, so `bleadb` does: it only accepts an encrypted link whose
  pairing was confirmed on both screens (`BT_SECURITY_HIGH`).
- `adb tcpip 5555` makes adbd listen on every interface, **Wi-Fi included**, protected by the adb key
  only. `adb usb` or a reboot ends it.

## In a sandbox

Where Bluetooth sockets are refused, a program outside the sandbox can open the channels. `bleadb` uses it when
`BLUETOOTH_CHANNELS` names its Unix socket, with one connection per channel and one line of JSON per message:

```
bleadb -> {"receive_mtu": 4096}
bleadb <- {"psm": 128}
bleadb <- {"address": "AA:BB:CC:DD:EE:FF"}   with the connected L2CAP socket (SCM_RIGHTS), or {"error": "..."}
```

That program must require `BT_SECURITY_HIGH`. `bleadb` still advertises over the system D-Bus itself. If only some
local ports are open, choose one with `bleadb shell --port`, and one for the adb server with `ANDROID_ADB_SERVER_PORT`.

## Limits

- Measured on one pair of devices, a Pixel 7 Pro (Android 17) and a computer with an Intel controller
  (Linux 7.0, BlueZ 5.85): a command takes 1 to 2 s, sometimes up to 7 s. Transfers run at 20 to
  95 kB/s: good for commands and logs, not for large files.
- The app scans all the time, which costs some battery (not measured); its *Stop* button ends it.
- Without root, Android forgets `adb tcpip` at reboot: run it again over USB or wireless adb.

## Pitfalls of BLE L2CAP between Linux and Android

What it took to make this work, for whoever builds something similar:

- **Let the phone connect to the computer.** The phone advertises from a rotating private address. To
  connect to it, Linux had the controller filter on the phone's fixed address and resolve the rotating
  one. The HCI trace shows that the controller's resolving list had been cleared and that the phone's
  key was not loaded again, so nothing matched and `connect()` timed out, although a scan saw the
  phone at -52 dBm. It had worked at first; the reason for the change is not known. The computer's
  address is fixed, so the other direction does not depend on any of this.
- **Keep packets small.** Android announces an L2CAP MTU of 65535, but transfers with packets of 64 kB
  (to the phone) and 16 kB (from it) stalled. With 4 kB they do not.
- **Ask for a fast link.** Pushes ran at 3 to 6 kB/s with the default connection parameters. Only a
  GATT client can ask for better ones, so the app also opens a GATT connection and calls
  `requestConnectionPriority(CONNECTION_PRIORITY_HIGH)` and `setPreferredPhy` (2M).
- **Do not filter a BlueZ scan by a UUID present only in service data**: BlueZ then reports nothing.
- **Give Android's scan a filter**, or it stops when the screen turns off.
- **Open the channel before `adb connect`**, which gives up after 10 s.
- **`btmon` is the tool that tells**: a timeout looks the same from the socket API whatever its cause.

## Development

```bash
.venv/bin/pytest && .venv/bin/ruff check . && .venv/bin/mypy bleadb tests
BLEADB=.venv/bin/bleadb tests/e2e.sh     # acceptance check, needs the phone
```

`tunnel --json` gives machine-readable output. Exit status 255 means that the phone was not reached.

## License

MIT
