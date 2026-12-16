"""Offline regressions against rp's actual library matcher; requires Pillow and a built rp binary.

python rp/tests/picture_identity.py /path/to/rp
An optional second binary (the old matcher with the _libmatch test entry point) demonstrates the regressions.
Fixtures are generated, with no personal screen captures or console connection.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw


def tile(level):
    im = Image.new("RGB", (296, 296), (level, level, level))
    draw = ImageDraw.Draw(im)
    draw.rectangle((90, 60, 205, 200), fill=(level + 10,) * 3)
    return im


def youtube_icon_path():
    path = os.environ.get("PS5_CONNECT_YOUTUBE_ICON")
    if path is not None:
        return Path(path)
    local_asset = Path(__file__).parent / "youtube.png"
    return local_asset if local_asset.is_file() else (
        Path(__file__).resolve().parents[3] / "host" / "assets" / "youtube.png")


def youtube_logo():
    """Load the same standard YouTube artwork used by the production matcher."""
    with Image.open(youtube_icon_path()) as im:
        return im.convert("RGB")


def y2jb_logo():
    im = Image.new("RGB", (512, 512), (105, 112, 124))
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((88, 178, 424, 314), radius=34, fill=(175, 8, 35))
    for x in (140, 198, 256, 314):
        draw.rectangle((x, 220, x+38, 276), fill=(250, 250, 250))
    draw.rectangle((88, 340, 420, 382), fill=(20, 22, 28))
    return im


def run(binary, alternate_checks=True):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        refs = folder / "covers"
        refs.mkdir()
        for i, (name, level) in enumerate((("Other", 20), ("YouTube", 130), ("Third", 230)), 1):
            (refs / f"media-{i:03d}.name").write_text(name + "\nseguro\n", encoding="utf-8")
            tile(level).save(refs / f"media-{i:03d}.sel.png")
            tile(level).save(refs / f"media-{i:03d}.png")

        def match(col=1, image=None, name="YouTube", old_neighbors=False, alternate=None,
                  reference=2, has_name=True, verify_signature=None):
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
            name_path = refs / f"media-{reference:03d}.name" if reference > 0 else None
            if has_name and name_path:
                name_path.write_text("YouTube\nseguro\n", encoding="utf-8")
            elif not has_name:
                for saved_name in refs.glob("*.name"):
                    saved_name.unlink()
            env = None
            if alternate is not None:
                env = dict(os.environ)
                env["RP_LIBRARY_ALT_COVER"] = str(alternate)
            p = subprocess.run([str(binary), "_libmatch", str(frame), str(refs), "media",
                                str(reference), name, str(col), "312"],
                               capture_output=True, text=True, timeout=10, env=env)
            if p.returncode:
                raise RuntimeError(p.stderr)
            if verify_signature is not None and f"firma alt{verify_signature}" not in p.stderr:
                raise AssertionError(f"expected signature alt{verify_signature}, got: {p.stderr}")
            return int(p.stdout.strip())

        def library_decision(category, title, reference, visual, exact_name):
            p = subprocess.run([str(binary), "_libdecision", category, title, str(reference),
                                str(visual), "1" if exact_name else "0"],
                               capture_output=True, text=True, timeout=10)
            if p.returncode:
                raise RuntimeError(p.stderr)
            return int(p.stdout.strip())

        cases = [("new neighbors", match(), 1)]
        cases += [(f"relocated column {c}", match(col=c), 1) for c in (0, 2, 3, 4)]
        cases += [("compression/brightness variation", match(image=tile(133)), 1),
                  ("wrong app at cached index", match(image=tile(20)), 0),
                  ("wrong reference name", match(name="YouTube Max'd"), 0)]
        if alternate_checks:
            logo = youtube_logo()
            logo_path = youtube_icon_path()
            legacy = y2jb_logo()
            legacy_path = folder / "y2jb.png"
            legacy.save(legacy_path)
            alternate = "\n".join((str(legacy_path), str(logo_path)))
            legacy_296 = legacy.resize((296, 296))
            target_ref = refs / "media-002.sel.png"
            legacy_296.save(target_ref)
            legacy_296.save(refs / "media-002.png")
            cases.append(("saved Y2JB artwork remains a valid library match",
                          match(image=legacy_296, alternate=alternate), 1))
            standard_296 = logo.resize((296, 296))
            cases.append(("alternate high-resolution YouTube logo",
                          match(image=standard_296, alternate=alternate), 1))
            cases.append(("library identifies standard YouTube as the second signature",
                          match(image=standard_296, alternate=alternate, verify_signature=2), 1))
            # Make the saved scan differ so the result proves that the alternate signature itself won.
            standard_296.save(target_ref)
            cases.append(("library identifies the first Y2JB signature",
                          match(image=legacy_296, alternate=alternate, verify_signature=1), 1))
            legacy_296.save(target_ref)
            cases.append(("library identifies the second standard YouTube signature",
                          match(image=standard_296, alternate=alternate, verify_signature=2), 1))
            target_ref = refs / "media-002.sel.png"
            target_ref.write_bytes(b"unreadable selected reference")
            cases.append(("alternate logo works with an unreadable saved primary",
                          match(image=logo.resize((296, 296)), alternate=alternate), 1))
            cases.append(("Y2JB alternate works without a scan name or index",
                          match(image=legacy_296, alternate=alternate, reference=0, has_name=False), 1))
            cases.append(("YouTube alternate works without a scan name or index",
                          match(image=standard_296, alternate=alternate,
                                reference=0, has_name=False), 1))
            reversed_alternates = "\n".join((str(logo_path), str(legacy_path)))
            invalid = folder / "invalid.png"
            invalid.write_bytes(b"not an image")
            skipped_first_alternate = "\n".join((str(invalid), str(legacy_path), str(logo_path)))
            cases.append(("reversed signature order still matches Y2JB without a scan",
                          match(image=legacy_296, alternate=reversed_alternates,
                                reference=0, has_name=False), 1))
            cases.append(("reversed signature order still matches YouTube without a scan",
                          match(image=standard_296, alternate=reversed_alternates,
                                reference=0, has_name=False), 1))
            cases.append(("unreadable first artwork keeps later library signature numbers",
                          match(image=standard_296, alternate=skipped_first_alternate,
                                reference=0, has_name=False, verify_signature=3), 1))
            standard_296.save(target_ref)
            cases.append(("library tracks Y2JB after reversing signature order",
                          match(image=legacy_296, alternate=reversed_alternates,
                                verify_signature=2), 1))
            legacy_296.save(target_ref)
            cases.append(("library tracks YouTube after reversing signature order",
                          match(image=standard_296, alternate=reversed_alternates,
                                verify_signature=1), 1))
            cases.append(("missing scan name cannot authorize an indexed alternate alone",
                          match(image=logo.resize((296, 296)), alternate=alternate,
                                reference=2, has_name=False), -1))
            cases.append(("unrelated tile does not match alternate signatures without a scan",
                          match(image=tile(20), alternate=alternate, reference=0, has_name=False), 0))
            cases += [("without a scan, exact YouTube text cannot bypass a mismatched icon",
                       library_decision("media", "YouTube", 0, 0, True), 0),
                      ("without a scan, a matching logo plus exact YouTube text is accepted",
                       library_decision("media", "YouTube", 0, 1, True), 1),
                      ("without a scan, a matching logo without exact text is rejected",
                       library_decision("media", "YouTube", 0, 1, False), 0),
                      ("failed confirmation capture aborts indexed OCR candidate",
                       library_decision("media", "YouTube", 2, -1, True), -1),
                      ("other titles keep their exact-name fallback without an icon signature",
                       library_decision("media", "Netflix", 0, 0, True), 1)]
            legacy_296.save(target_ref)
            identical = folder / "youtube-identical.png"
            legacy_296.save(identical)
            duplicate_alternates = "\n".join((str(identical), str(legacy_path), str(logo_path)))
            cases.append(("identical Y2JB references plus YouTube remain both signatures",
                          match(image=legacy_296, alternate=duplicate_alternates), 1))
            tile(130).save(target_ref)
            logo.resize((296, 296)).save(refs / "media-003.sel.png")
            cases.append(("alternate logo shared by another title stays ambiguous",
                          match(image=logo.resize((296, 296)), alternate=alternate), 0))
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
        old_failures = run(Path(sys.argv[2]).resolve(), alternate_checks=False)
        if "new neighbors" not in old_failures:
            raise SystemExit("baseline did not reproduce the changed-neighbor regression")
    raise SystemExit(bool(failures))
