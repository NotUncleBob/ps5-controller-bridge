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
from PIL import Image, ImageDraw


def slot(k):
    return (172, 126, 168) if k == 0 else (49 if k == 1 else 357 + (k - 2) * 114, 127, 106)


def youtube_icon_path():
    path = os.environ.get("PS5_CONNECT_YOUTUBE_ICON")
    if path is not None:
        return Path(path)
    local_asset = Path(__file__).parent / "youtube.png"
    return local_asset if local_asset.is_file() else (
        Path(__file__).resolve().parents[3] / "host" / "assets" / "youtube.png")


def youtube_logo():
    with Image.open(youtube_icon_path()) as im:
        return im.convert("RGB")


def y2jb_logo():
    im = Image.new("RGB", (512, 512), (105, 112, 124))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((88, 178, 424, 314), radius=34, fill=(175, 8, 35))
    draw.rectangle((140, 220, 178, 276), fill=(250, 250, 250))
    draw.rectangle((198, 220, 236, 276), fill=(250, 250, 250))
    draw.rectangle((256, 220, 294, 276), fill=(250, 250, 250))
    draw.rectangle((314, 220, 352, 276), fill=(250, 250, 250))
    draw.rectangle((88, 340, 420, 382), fill=(20, 22, 28))
    return im


def run(binary, alternate_checks=True):
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        refs = folder / "covers"
        refs.mkdir()
        for i, level in enumerate((20, 130, 230), 1):
            Image.new("RGB", (360, 360), (level,) * 3).save(refs / f"media-{i:03d}.png")

        def identify(target, neighbor, alternate=None, target_level=130, target_art=None, other_targets=()):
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
                art = target_art.resize((size, size)) if target_art is not None else Image.new(
                    "RGB", (size, size), (target_level,) * 3)
                frame.paste(art, (x, y))
            for other, art in other_targets:
                x, y, size = slot(other)
                frame.paste(art.resize((size, size)), (x, y))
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
        if alternate_checks:
            logo = youtube_logo()
            legacy = y2jb_logo()
            legacy_path = folder / "y2jb.png"
            legacy.save(legacy_path)
            alternate = "\n".join((str(legacy_path), str(youtube_icon_path())))
            legacy.resize((360, 360)).save(refs / "media-002.png")
            cases.append(("saved Y2JB logo matches selected large icon",
                          identify(0, 3, alternate, target_art=legacy), {"sel"}))
            cases.append(("saved Y2JB logo matches small row icon",
                          identify(2, 1, alternate, target_art=legacy), {"d1"}))
            cases.append(("alternate YouTube logo matches a selected 168px tile",
                          identify(0, 3, alternate, target_art=logo), {"sel"}))
            cases.append(("alternate YouTube logo matches a 106px row tile",
                          identify(2, 1, alternate, target_art=logo), {"d1"}))
            cases.append(("both artwork variants map to one library title",
                          identify(0, 3, alternate, target_art=legacy, other_targets=((2, logo),)),
                          {"sel", "d1"}))
            (refs / "media-002.png").write_bytes(b"unreadable reference")
            cases.append(("alternate still matches when the saved primary image is unreadable",
                          identify(0, 3, alternate, target_art=logo), {"sel"}))
            legacy.resize((360, 360)).save(refs / "media-002.png")
            logo.resize((360, 360)).save(refs / "media-003.png")
            cases.append(("alternate logo shared by another title stays ambiguous",
                          identify(0, 2, alternate, target_art=logo), set()))
            identical = folder / "identical.png"
            legacy.resize((360, 360)).save(identical)
            cases.append(("identical primary and alternate remain one signature",
                          identify(0, 3, identical, target_art=legacy), {"sel"}))
            Image.new("RGB", (360, 360), (130,) * 3).save(refs / "media-002.png")
            Image.new("RGB", (360, 360), (230,) * 3).save(refs / "media-003.png")

            def identify_alt(targets, cover_paths=alternate, verify_signature=None):
                frame = Image.new("RGB", (1920, 1080), "black")
                for k in range(15):
                    x, y, size = slot(k)
                    frame.paste(Image.new("RGB", (size, size), (90,) * 3), (x, y))
                for target, art in targets:
                    x, y, size = slot(target)
                    frame.paste(art.resize((size, size)), (x, y))
                path = folder / "home-alt.png"
                frame.save(path)
                p = subprocess.run([str(binary), "_row_alt", str(path), cover_paths],
                                   capture_output=True, text=True, timeout=10)
                if p.returncode:
                    raise RuntimeError(p.stderr)
                if verify_signature is not None and not re.search(
                        rf"firma alt{verify_signature}(?:\s|$)", p.stderr):
                    raise AssertionError(f"expected signature alt{verify_signature}, got: {p.stderr}")
                return int(p.stdout.strip())

            reversed_alternates = "\n".join((str(youtube_icon_path()), str(legacy_path)))
            invalid = folder / "invalid.png"
            invalid.write_bytes(b"not an image")
            skipped_first_alternate = "\n".join((str(invalid), str(legacy_path), str(youtube_icon_path())))
            cases += [("scanless Y2JB matches selected large icon", identify_alt(((0, legacy),)), 0),
                      ("scanless YouTube matches small row icon", identify_alt(((2, logo),)), 2),
                      ("reversed signatures still match Y2JB", identify_alt(((2, legacy),), reversed_alternates), 2),
                      ("reversed signatures still match YouTube", identify_alt(((0, logo),), reversed_alternates), 0),
                      ("first artwork signature is identifiable",
                       identify_alt(((0, legacy),), alternate, verify_signature=1), 0),
                      ("second artwork signature is identifiable",
                       identify_alt(((0, logo),), alternate, verify_signature=2), 0),
                      ("unreadable first artwork keeps later row signature numbers",
                       identify_alt(((0, logo),), skipped_first_alternate, verify_signature=3), 0),
                      ("reversed first artwork signature is identifiable",
                       identify_alt(((0, logo),), reversed_alternates, verify_signature=1), 0),
                      ("reversed second artwork signature is identifiable",
                       identify_alt(((0, legacy),), reversed_alternates, verify_signature=2), 0),
                      ("both different scanless signatures are ambiguous",
                       identify_alt(((0, legacy), (2, logo))), -2),
                      ("two scanless matching YouTube tiles are ambiguous",
                       identify_alt(((0, logo), (2, logo))), -2),
                      ("scanless alternate absent", identify_alt(()), -1)]
        Image.new("RGB", (360, 360), (230,) * 3).save(refs / "media-003.png")
        Image.new("RGB", (360, 360), (133,) * 3).save(refs / "media-003.png")
        cases.append(("near-identical competitor", identify(0, 2), set()))
        Image.new("RGB", (360, 360), (130,) * 3).save(refs / "media-003.png")
        cases.append(("identical competitor", identify(0, 2), set()))
        for label, got, expected in cases:
            shown = sorted(got) if isinstance(got, set) else got
            print(f"{'PASS' if got == expected else 'FAIL'} {label}: {shown}")
            if got != expected:
                failures.append(label)
    return failures


if __name__ == "__main__":
    failures = run(Path(sys.argv[1]).resolve())
    if len(sys.argv) > 2:
        print("Baseline:")
        old = run(Path(sys.argv[2]).resolve(), alternate_checks=False)
        if old != ["near-identical competitor", "identical competitor"]:
            raise SystemExit(f"unexpected baseline failures: {old}")
    raise SystemExit(bool(failures))
