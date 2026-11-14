# DualShock 4 findings

Measured on 2026-11-14 with an original Sony `054C:05C4`, an internal Raspberry
Pi Bluetooth adapter, and a PS5. These observations apply to the predecessor
laboratory scripts. The extracted public implementation has offline validation
only, pending a separately authorized deployment and live regression.

## Preparation

Three Bluetooth pairing attempts discovered the DS4, opened a baseband link and
exchanged SSP capabilities, but authentication timed out. No usable captured
profile resulted. Bluetooth-only preparation remains an open implementation
task, not a demonstrated impossibility.

Read-only Windows USB GetFeature obtained calibration `02`, firmware `A3`, and
identity `12`/`81`. USB feature `05` was unavailable. No SetFeature `13`/`14`,
host/key writes or firmware changes were sent. A console read-only registry
probe found one matching existing record in slot 05, with a 364-byte HID
descriptor. The DS4 was not re-paired to the console after PC capture.

## Feature conversion

All stored PDUs include HIDP `A3` and report ID. Bluetooth calibration `05` is
derived from USB calibration `02`: copy the USB report including ID, change its
ID to `05`, reorder six 16-bit endpoint fields, then append little-endian CRC32
over HIDP `A3` plus the report. Offsets below are relative to the report ID,
excluding the HIDP byte:

| Destination | USB source |
| --- | --- |
| 7 | 7 |
| 9 | 11 |
| 11 | 15 |
| 13 | 9 |
| 15 | 13 |
| 17 | 17 |

Bluetooth firmware `06` is USB firmware `A3` with ID changed to `06` and the same
feature CRC construction appended. These are **derived reports**, not captured
Bluetooth responses. Initial neutral diagnostics without `06` repeatedly saw
GET `06`, SET `03` and GET `04`. Supplying derived `06` was followed by GET `02`
and `A3`, and accepted input became possible.

## Connection and reports

The virtual DS4 authenticated and encrypted the existing bond. HID PSMs 17/19
were carried directly on the initial C1 console connection. No DualSense-style
C2 handover was observed. DualSense still needs its play link and calibration
before button reports are accepted; do not remove those gates for both models.

Full DS4 input uses report `11`, 78 bytes excluding HIDP `A1`, axes at `3..6`,
buttons at `7..9`, PS at bit 0 of byte 9, counter in its upper six bits, a
16-bit timestamp at 12, acceleration Z at 25 and battery at 32. The last four
bytes are little-endian CRC32 over `A1` plus the preceding report bytes.
The smaller initial report `01` is ten bytes. Neutral hats use value 8.

With the physical DS4 off and unplugged, screen observation confirmed down,
three rights and three lefts, then a separate PS followed by one X. Each press
was followed by neutral reports. Channel availability and successful encryption
alone had not established input acceptance in earlier DualSense diagnostics.

## Duration tests

| Test | Result |
| --- | --- |
| First 30-second attempt | Channel lost or changed after 17 pulses, about 16.1 s; no reconnect |
| Repeated 30-second attempt | 30.028 s, PS/X plus 28 arrows; all movements heard |
| 100-second attempt | 100.025 s, 100 pulses, no reconnect; HID remained available through completion |

The 100-second sequence pressed PS at 0 s, X at 1 s, then 98 arrows alternating
left, left, right, right. Press starts were one second apart, with 100 ms held.
The observer counted 31 accepted arrows before movement stopped. If consecutive,
arrow 31 began at about 32.001 s and arrow 32 at about 33.001 s. This estimates
an acceptance window around 32–33 seconds; it is not a directly measured cutoff
and does not demonstrate a universal DS4 limit.

SET `03`, GET `04` and authentication feature `F0` remain unresolved. The
100-second test counted 30 combined SET `03`/`F0` requests. Unsupported requests
were rejected; successful authentication responses were not fabricated.
Keeping a Bluetooth channel alive for 100 seconds did not keep input accepted.

## Recovery and remaining work

Earlier experiments restored the adapter address and BlueZ Powered state;
no power cycles, host restarts or firmware changes were used for the DS4 work.
The public runtime additionally snapshots Alias, Discoverable, Pairable and
Powered for restoration and verification. A child watchdog inherits the session
lock, including when the parent dies. This mechanism still needs live fault
testing in the extracted version.

Pending: Bluetooth-only profile capture, USB capture on the Pi, DS4 `09CC`,
long-session authentication, direct audio/video timing of acceptance, controlled
reconnect, wake behavior, incorrect-shutdown warning behavior, normal physical
DS4 reuse, DualSense regressions, and deployment/recovery tests of this public
extraction. A previous CYW43455 incident after seven sessions in 16 minutes
required a host restart, so do not chain repeated experiments automatically.
