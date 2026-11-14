# Optional read-only console probe

`experimental/bt_registry_probe.c` calls only `sceRegMgrGetBin`; it never writes
the registry. It scans 32 controller slots starting at key 302055680, stride
65536. It saves a record only when exactly one address matches. It prints
status, slot and size, never binary contents or keys. Console registry layouts
outside the tested environment are unverified.

Build using a separately installed PS5 payload SDK:

```sh
make -C experimental -f Makefile.probe PS5_PAYLOAD_SDK=/path/to/ps5-payload-sdk
```

Prepare a unique request with the helper, which stamps a copy of the ELF and
creates its target file in a new local directory:

```sh
python experimental/prepare_probe.py --elf experimental/bt_registry_probe.elf --address AA:BB:CC:DD:EE:01 --output /private/probe-request
```

Using your own console loader/file tools, copy `target-<request>.txt` to
`/data/ps5-controller-bridge/`, then load the stamped ELF. The unmodified ELF
refuses to run. Fetch `probe-summary-<request>.json` and require `ok: true`, one
matching record and 1000 saved bytes. Fetch the corresponding private
`controller-<MAC>-<request>-slot-NN.bin`, then use `bridge.py attach-record` to
validate its identity and descriptor before use. Never upload that record to
GitHub. Each request uses distinct filenames to prevent a stale result being
mistaken for the current probe.

This repository does not include an executable payload, jailbreak or remote
console uploader. Building and loading the probe is separate from offline
preparation and from Bluetooth session execution.
