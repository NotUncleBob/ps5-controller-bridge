# Private controller profiles

A profile is a private directory, normally outside the repository. It contains:

```text
profile.json
bt-controller.bin
feature-XX.bin
```

`profile.json` contains `address` (controller Bluetooth MAC), `type` (`dualsense`
or `dualshock4`) and integer `product_id`. Supported product IDs are Sony
`0x0CE6` for DualSense and `0x05C4`/`0x09CC` for DS4. Only DS4 `0x05C4` has physical
evidence in the single-radio experiments. Product matching alone does not
establish compatibility with clones or every firmware revision.

Each feature file contains the **complete HIDP PDU**, starting with `0xA3`, then
report ID, then payload. Lengths include both header bytes:

| Model | Feature ID: total bytes |
| --- | --- |
| DualSense | `05:42`, `09:21`, `0B:43`, `20:65` |
| DS4 | `02:38`, `05:42`, `06:54`, `A3:50`, `12:17`, `81:8` |

The USB capture command reads `02`, `A3`, `12`, and optionally `81`; it derives
Bluetooth `05` and `06`. Metadata marks derived features explicitly. If USB `81`
is unavailable, it is derived from `12` and marked too. Saved earlier captures
can be imported with `import-ds4 --capture DIR --profile DIR`; their files are
`feature-XX-usb.bin` and `metadata.json` with numeric `vendor` and `product`.

The console record is 1000 bytes: reverse-order controller address at `0..5`,
private link key at `16..31`, HID descriptor beginning at `256`. The validator
requires a gamepad application collection header and walks HID items and
collections to find its end. Actual descriptors were 312 and 320 bytes for the
two DualSense records and 364 for DS4. A fixed 312-byte slice is incorrect.
Record validation checks structure and identity, not whether the key is current
or genuine. Authentication with the console is the live test of that.

The tools never display key bytes. Profile publication refuses an existing
directory; record attachment refuses an existing file. To refresh a bond, import
the features into a fresh profile and attach the new record, preserving the old
profile. Finish preparing a profile before launching a session; do not edit it
while running. POSIX output permissions are directory `0700`, files `0600`.
On Windows, keep the directory under a private user ACL; POSIX mode bits do not
provide equivalent ACL isolation.

The runtime only reads existing bond material and rejects new pairing. For a
controller not registered with the PS5, register it normally first. Connecting
a DS4 to this PC for GetFeature reads is different from registering it by USB
with the PS5. Avoid unnecessary re-pairing that can replace a valid key.
