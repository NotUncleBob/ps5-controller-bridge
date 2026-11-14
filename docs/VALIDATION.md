# Validation of this extraction

Local checks on 2026-11-14:

* Python: 24 offline tests passed on Linux (WSL, Python 3.12).
* Windows: 15 passed, nine Linux-only tests skipped.
* All Python sources compiled without syntax errors.
* Probe source compiled locally with `-Wall -Wextra -Werror` against a fake
  registry. Cases include malformed targets, duplicate matches, no match,
  short writes, EINTR and write failure. No PS5 payload was loaded.
* The original C++ test build was attempted but the local environment lacks
  `zlib.h` and `bluetooth/bluetooth.h`. No C++ source was changed.

The Python tests exercise report conversion and CRC corruption, identity
mismatch, descriptor parsing at 312/320/364 bytes, bounded plans, private file
publication, neutral dry runs, key-free error output, model-specific HID gates,
release on failed sequences, existing-connection races, exclusive radio
ownership and watchdog recovery signals. HID tests execute the runtime's actual
classes with fake transport objects; they do not emulate controller firmware or
the console's authentication implementation.

The CI workflow repeats offline checks, imports the runtime with its pinned
Bumble dependency on Linux, and builds the unchanged C++ tests with sanitizers.
CI results are distinct from the local checks above.

No live Bluetooth session, console registry read, USB access, deployment,
restart or power cycle was performed while extracting this repository.
Hardware results in DS4_FINDINGS.md refer to earlier laboratory scripts.
