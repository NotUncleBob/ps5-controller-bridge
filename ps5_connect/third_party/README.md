# Remote Play client provenance

`rp/` is copied from `rp-ps5-homeassistant/rp_ps5/backend/rp` at commit
`4b38b6e2dfe8a9c45b792538e0f199c58a09d110` (working tree clean for
these files when copied). Its `SOURCE` file records the earlier upstream base.
The accompanying GPL-3.0 license is `RP-LICENSE-GPL-3.0.txt`.

This client provides standard Remote Play registration and control for the
PS5 Connect app. The executable is built in the app image from these sources
and a pinned chiaki-ng source revision. It does not include console
credentials.

The local client also accepts an edited profile code on standard input when
PS5 Connect sets RP_LOGIN_STDIN for a user-requested session test. It only
uses the code if the console asks for it and saves it after acceptance.

`ps5ctl/bt/` contains the Bluetooth session, radio recovery watchdog,
controller model, read-only DualShock 4 USB reader and record validation modules copied from
`rp-ps5-homeassistant/rp_ps5/backend/ps5ctl/bt` at commit
`4b38b6e2dfe8a9c45b792538e0f199c58a09d110`. The accompanying license is
`PS5CTL-LICENSE-GPL-3.0.txt`. The USB reader acquires controller information
without changing its pairing. The app does not bundle identity records,
keys, a console probe, or a jailbreak payload.
The local copy of the record reader also accepts the existing bridge file
names (`profile.json`, `bt-controller.bin`) and derives the DS4 paired host
from feature report 0x12. It reads those files in place without rewriting them.

`ps5ctl/loader.py`, `ps5ctl/bt/keyread.py`, the read-only probe source and
`bt_record_probe.elf`, and the official elfldr v0.28 image are copied from
`rp-ps5-homeassistant/rp_ps5/backend/ps5ctl` at commit
`4b38b6e2dfe8a9c45b792538e0f199c58a09d110`. The loader checks the bundled
elfldr SHA-256 before sending it. The probe reads the PS5 Bluetooth registry
and returns one matching controller record; it does not modify the console.
All components are covered by the accompanying PS5CTL GPL-3.0 license.
