"""Test the real home-row image matcher with generated PNGs; no console. Requires Pillow and a built rp.

python rp/tests/home_row_images.py /path/to/rp [old-rp]
The old binary should recognize changed neighbors too, but fails the ambiguity regressions.
"""
from pathlib import Path
import re
import os
import subprocess
import sys
import tempfile
from PIL import Image


def slot(k):
    return (172, 126, 168) if k == 0 else (49 if k == 1 else 357 + (k - 2) * 114, 127, 106)


def run(binary):
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        refs = folder / "covers"
        refs.mkdir()
        for i, level in enumerate((20, 130, 230), 1):
            Image.new("RGB", (360, 360), (level,) * 3).save(refs / f"media-{i:03d}.png")

        def identify(target, neighbor, alternate=None, target_level=130):
            frame = Image.new("RGB", (1920, 1080), "black")
            # Unknown newly installed icon (TitanCore): it does not exist in the saved catalog.
            for k in range(15):
                x, y, size = slot(k)
                frame.paste(Image.new("RGB", (size, size), (90,) * 3), (x, y))
            if neighbor is not None:
                x, y, size = slot(neighbor)
                frame.paste(Image.new("RGB", (size, size), (60,) * 3), (x, y))
            if target is not None:
                x, y, size = slot(target)
                frame.paste(Image.new("RGB", (size, size), (target_level,) * 3), (x, y))
            path = folder / "home.png"
            frame.save(path)
            env = os.environ.copy()
            env.pop("RP_ROW_ALT_COVER", None)
            if alternate is not None:
                env["RP_ROW_ALT_COVER"] = str(alternate)
            p = subprocess.run([str(binary), "_row", str(path), str(refs), "media", "2"],
                               capture_output=True, text=True, timeout=10, env=env)
            if p.returncode:
                raise RuntimeError(p.stderr)
            line = next(line for line in p.stderr.splitlines() if "fila por imagen:" in line)
            found = {m[1] for m in re.finditer(r"(sel|izq|d\d+):2\(", line)}
            return found

        cases = []
        for target, neighbor in ((0, 2), (1, 0), (2, 3), (3, 2), (5, 4), (14, 13)):
            label = "sel" if target == 0 else "izq" if target == 1 else f"d{target - 1}"
            cases.append((f"target {label}, unknown neighbor", identify(target, neighbor), {label}))
        cases.append(("target outside visible row", identify(None, 2), set()))
        alternate = folder / "youtube.png"
        Image.new("RGB", (360, 360), (210,) * 3).save(alternate)
        cases.append(("alternate YouTube logo matches the saved media place",
                      identify(0, 3, alternate, target_level=210), {"sel"}))
        Image.new("RGB", (360, 360), (210,) * 3).save(refs / "media-003.png")
        cases.append(("alternate logo shared by another title stays ambiguous",
                      identify(0, 2, alternate, target_level=210), set()))
        Image.new("RGB", (360, 360), (230,) * 3).save(refs / "media-003.png")
        Image.new("RGB", (360, 360), (133,) * 3).save(refs / "media-003.png")
        cases.append(("near-identical competitor", identify(0, 2), set()))
        Image.new("RGB", (360, 360), (130,) * 3).save(refs / "media-003.png")
        cases.append(("identical competitor", identify(0, 2), set()))
        for label, got, expected in cases:
            print(f"{'PASS' if got == expected else 'FAIL'} {label}: {sorted(got)}")
            if got != expected:
                failures.append(label)
    return failures


if __name__ == "__main__":
    failures = run(Path(sys.argv[1]).resolve())
    if len(sys.argv) > 2:
        print("Baseline:")
        old = run(Path(sys.argv[2]).resolve())
        if old != ["near-identical competitor", "identical competitor"]:
            raise SystemExit(f"unexpected baseline failures: {old}")
    raise SystemExit(bool(failures))
