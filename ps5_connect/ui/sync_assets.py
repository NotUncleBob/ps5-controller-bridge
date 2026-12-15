"""Keep Home Assistant's shipped DualSense assets in sync with their source."""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "ps5_connect" / "ui"
TARGET = ROOT / "custom_components" / "ps5_connect" / "static"
FILES = ("dualsense-pad.mjs", "dualsense-pad.css")


def sync(check: bool = False) -> None:
    if not check:
        TARGET.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        source = SOURCE / name
        target = TARGET / name
        expected = source.read_bytes()
        if target.is_file() and target.read_bytes() == expected:
            continue
        if check:
            raise SystemExit(f"Panel asset is out of date: {target}")
        target.write_bytes(expected)
        print(f"Updated {target.relative_to(ROOT)}")
    if check:
        print("Panel assets match their source")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    sync(parser.parse_args().check)
