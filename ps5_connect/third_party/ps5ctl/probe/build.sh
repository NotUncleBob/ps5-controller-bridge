#!/bin/bash
# Builds bt_record_probe.elf with the PS5 payload SDK (https://github.com/ps5-payload-dev/sdk).
#   PS5_PAYLOAD_SDK=/path/to/ps5-payload-sdk ./build.sh
set -euo pipefail
cd "$(dirname "$0")"
: "${PS5_PAYLOAD_SDK:=$HOME/ps5dev/sdk/ps5-payload-sdk}"
export PS5_PAYLOAD_SDK
make bt_record_probe.elf
ls -l bt_record_probe.elf
