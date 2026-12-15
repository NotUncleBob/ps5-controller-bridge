# PS5 Connect

Proyecto en desarrollo. Consulta el [diseño de la fusión](docs/PS5_CONNECT_DESIGN.md), la [integración AVA1 inicial](custom_components/ps5_connect/README.md), el [mando visual](ps5_connect/ui/README.md) y el [estado del empaquetado](docs/HA_APP_PACKAGING.md). La app de host 0.1.0 ofrece solo estado y descubrimiento, y todavía no sustituye el flujo de control. Consulta también la [procedencia de código](docs/SOURCE_PROVENANCE.md).

## Base conservada: ps5-controller-bridge

Bluetooth controller tools for PS5, combining a physical DualSense relay with
experimental single-radio DualSense and DualShock 4 sessions.

This project builds on [eddeeh/dualsense-ps5-mitm](https://github.com/eddeeh/dualsense-ps5-mitm).
The original C++ relay, protocol research, tools and Git history are preserved.
The new Python tools add DS4 USB profile preparation, model-specific HID reports,
registry-record validation, bounded input sequences and recovery supervision.

## Choose a mode

| Mode | Controllers | Purpose | Status |
| --- | --- | --- | --- |
| C++ physical relay | DualSense | Two Bluetooth radios and a real controller relay input, feedback and authentication | Original implementation; see the [relay guide](docs/UPSTREAM_RELAY.md) |
| Python single-radio session | DualSense, DualShock 4 | Reuse an existing console bond to send neutral reports or bounded inputs | Experimental; authentication for sustained synthetic input remains unresolved |

DS4 support belongs to the Python path. The C++ physical relay has not been
adapted or tested with a DS4. The extracted Python tools have offline tests;
their predecessor was tested with real controllers. This public extraction has
not yet been deployed or tested on hardware.

## Single-radio quick start

Python 3.10+ is required. Offline preparation has no third-party dependencies.
For the live runtime, install `experimental/requirements.txt` in a virtual
environment on Linux. The initial adapter support is deliberately limited to
the internal serial `hci0` on a Raspberry Pi using the Broadcom address command
`0xFC01`. Other adapters are unsupported. Live sessions require root, BlueZ,
`busctl` and `dbus-send`.

Prepare an already PS5-paired DS4 on a Windows PC, using a private directory
outside the checkout:

```powershell
python experimental/bridge.py capture-ds4 --profile "$HOME\controller-profiles\ds4"
```

This reads USB features; it does not write pairing, host, key or firmware data.
Disconnect and turn off the physical DS4 before a virtual session. The USB
capture is needed once per profile; later steps do not require it. Bluetooth-only
DS4 preparation is not implemented: three attempts in the earlier experiment
did not complete authentication. That is not proof that USB is universally
required by the controller protocol.

Obtain the existing bond record from your own console, using the optional
[read-only probe](docs/REGISTRY_PROBE.md) on a jailbroken console, and copy it
privately to the profile host. No jailbreak or console access is performed by
the commands below:

```sh
python experimental/bridge.py attach-record --profile /private/profiles/ds4 --record /private/controller-record.bin
python experimental/bridge.py validate --profile /private/profiles/ds4
python experimental/bridge.py session --profile /private/profiles/ds4 --console AA:BB:CC:DD:EE:10 --neutral
```

The last command is an **offline dry run**. To connect, add `--execute`. A button
sequence is also a dry run until that flag is supplied:

```sh
python experimental/bridge.py session --profile /private/profiles/ds4 --console AA:BB:CC:DD:EE:10 --sequence "ps wait:650 x wait:650 2xleft 2xright"
```

Buttons default to 100 ms held, followed by 250 ms neutral. `wait:650` therefore
places the following press about one second after the preceding press begins.
Plans are limited to 20 seconds, with no automatic reconnect or replay.
Connection success and transmitted reports do not prove console acceptance;
observe the screen or sound.

DualSense profiles can be imported from a directory containing `profile.json`
and their captured feature files with `import-profile --source DIR --profile DIR`.
See [profile format](docs/PROFILES.md). The original relay guide describes its
own USB registration procedure. The new Python tools do not yet implement
DualSense Bluetooth feature capture or new console registration.

## What was learned

Real DS4 tests accepted directions, PS and X without re-pairing the DS4 to the
console after read-only USB capture. A repeat completed 30 seconds of audible
movement. In a 100-second test the HID link remained available, but the observed
movements stopped around 32–33 seconds. DS4 authentication requests remain
unanswered; this is not an unlimited controller replacement. Full evidence,
report conversion details and untested cases are in [DS4 findings](docs/DS4_FINDINGS.md).

Re-pairing a controller can replace its bond key, requiring a refreshed private
record. It does not permanently sacrifice the controller. Normal reuse without
re-pairing was not systematically tested.

## Recovery and testing

The Python runtime validates material before reserving the radio. It snapshots
the adapter address and BlueZ properties, uses an exclusive lock inherited by a
watchdog, and restores in `finally`. Restoration failure is an error; the
watchdog retains ownership while attempting recovery. A crashed OS or wedged
chip cannot be repaired by a Python watchdog. Repeated sessions once wedged a
CYW43455 after seven sessions in 16 minutes; avoid rapid repeated experiments.
Use a dedicated adapter environment, with no other Bluetooth automation running.
Separate applications do not share this project's lock automatically.

```sh
python -m unittest discover -s experimental/tests -v
```

The original C++ tests and build instructions remain in [tests/README.md](tests/README.md)
and the [relay guide](docs/UPSTREAM_RELAY.md). No tests here contact a console or
controller. Do not publish profiles, registry records, captures or link keys.
Ignored file patterns are an extra guard, not a replacement for review.

## Credits and license

Based on **dualsense-ps5-mitm by eddeeh**, whose DualSense relay and protocol work
provide the foundation. The DS4 profile pipeline and single-radio experiments
extend the project with a separate implementation and documented measurements.
The original MIT copyright and license are retained in [LICENSE](LICENSE).
