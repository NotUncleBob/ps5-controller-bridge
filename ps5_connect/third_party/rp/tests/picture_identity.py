"""Offline regressions against rp's actual library matcher; requires Pillow and a built rp binary.

python rp/tests/picture_identity.py /path/to/rp
An optional second binary (the old matcher with the _libmatch test entry point) demonstrates the regressions.
Fixtures are generated, with no personal screen captures or console connection.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw


def tile(level):
    im = Image.new("RGB", (296, 296), (level, level, level))
    draw = ImageDraw.Draw(im)
    draw.rectangle((90, 60, 205, 200), fill=(level + 10,) * 3)
    return im


def run(binary):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        refs = folder / "covers"
        refs.mkdir()
        for i, (name, level) in enumerate((("Other", 20), ("YouTube", 130), ("Third", 230)), 1):
            (refs / f"media-{i:03d}.name").write_text(name + "\nseguro\n", encoding="utf-8")
            tile(level).save(refs / f"media-{i:03d}.sel.png")
            tile(level).save(refs / f"media-{i:03d}.png")

        def match(col=1, image=None, name="YouTube", old_neighbors=False):
            screen = Image.new("RGB", (1920, 1080), "black")
            # New neighbors, deliberately unlike the old scan, and the target moved to any column.
            for c in range(5):
                screen.paste(tile(60), (172 + c * 320, 312))
            if old_neighbors:
                screen.paste(tile(20), (172, 312))
                screen.paste(tile(230), (172 + 2 * 320, 312))
            screen.paste(image or tile(130), (172 + col * 320, 312))
            frame = folder / "frame.png"
            screen.save(frame)
            p = subprocess.run([str(binary), "_libmatch", str(frame), str(refs), "media", "2", name,
                                str(col), "312"], capture_output=True, text=True, timeout=10)
            if p.returncode:
                raise RuntimeError(p.stderr)
            return int(p.stdout.strip())

        cases = [("new neighbors", match(), 1)]
        cases += [(f"relocated column {c}", match(col=c), 1) for c in (0, 2, 3, 4)]
        cases += [("compression/brightness variation", match(image=tile(133)), 1),
                  ("wrong app at cached index", match(image=tile(20)), 0),
                  ("wrong reference name", match(name="YouTube Max'd"), 0)]
        # Matching old neighbors must NOT authorize an ambiguous selected cover.
        tile(131).save(refs / "media-003.sel.png")
        cases.append(("ambiguous lookalike", match(old_neighbors=True), 0))
        (refs / "media-002.sel.png").unlink()
        cases.append(("missing reference", match(), -1))
        failures = []
        for label, got, expected in cases:
            print(f"{'PASS' if got == expected else 'FAIL'} {label}: got {got}, expected {expected}")
            if got != expected:
                failures.append(label)
        return failures


if __name__ == "__main__":
    failures = run(Path(sys.argv[1]).resolve())
    if len(sys.argv) > 2:
        print("Baseline:")
        old_failures = run(Path(sys.argv[2]).resolve())
        if "new neighbors" not in old_failures:
            raise SystemExit("baseline did not reproduce the changed-neighbor regression")
    raise SystemExit(bool(failures))
