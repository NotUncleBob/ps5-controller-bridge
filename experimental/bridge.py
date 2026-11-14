#!/usr/bin/env python3
"""Profile preparation and opt-in sessions. Default session action is offline."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from bt_common import validate_mac, validate_record
from bt_models import FEATURE_SIZES, controller_type, validate_feature
from sequence import parse_sequence, plan_seconds


def validate_profile(info, features):
    mac = validate_mac(info['address'])
    kind = controller_type(info)
    allowed = (0x05c4, 0x09cc) if kind == 'dualshock4' else (0x0ce6,)
    if info.get('product_id') not in allowed or set(features) != set(FEATURE_SIZES[kind]):
        raise ValueError('Unsupported product or incomplete feature set')
    for report, data in features.items():
        validate_feature(report, data, kind)
    if kind == 'dualshock4' and any(features[r][2:8] != bytes.fromhex(mac.replace(':', ''))[::-1] for r in (0x12, 0x81)):
        raise ValueError('Feature identity mismatch')
    return kind


def load_profile(root, record=True):
    root = Path(root)
    info = json.loads((root / 'profile.json').read_text(encoding='utf-8'))
    features = {r: (root / f'feature-{r:02x}.bin').read_bytes() for r in FEATURE_SIZES[controller_type(info)]}
    kind = validate_profile(info, features)
    descriptor = validate_record((root / 'bt-controller.bin').read_bytes(), info['address']) if record else b''
    return info, features, kind, descriptor


def write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def save_profile(root, info, features):
    validate_profile(info, features)
    root = Path(root).absolute()
    if root.exists() or root.is_symlink():
        raise ValueError('Profile already exists; choose a new private directory')
    root.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.profile-', dir=root.parent))
    created, published = False, []
    try:
        write_private(stage / 'profile.json', json.dumps(info, indent=2).encode())
        for report, data in features.items():
            write_private(stage / f'feature-{report:02x}.bin', data)
        # mkdir is exclusive: never merge into or replace another profile.
        root.mkdir(mode=0o700)
        created = True
        for path in stage.iterdir():
            os.replace(path, root / path.name)
            published.append(root / path.name)
    except BaseException:
        if created:
            for path in published:
                path.unlink()
            root.rmdir()
        raise
    finally:
        shutil.rmtree(stage)


def attach_record(root, source):
    info, _, _, _ = load_profile(root, record=False)
    data = Path(source).read_bytes()
    descriptor = validate_record(data, info['address'])
    target = Path(root) / 'bt-controller.bin'
    # Existing bonds must be refreshed into a separate profile. This avoids
    # racing a running session and preserves the old private record intact.
    write_private(target, data)
    return len(descriptor)


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('capture-ds4', 'import-ds4', 'import-profile', 'attach-record', 'validate', 'session'):
        sub = commands.add_parser(name)
        sub.add_argument('--profile', required=True, type=Path, help='Private profile directory outside this checkout')
        if name == 'import-ds4':
            sub.add_argument('--capture', required=True, type=Path)
        elif name == 'import-profile':
            sub.add_argument('--source', required=True, type=Path)
        elif name == 'attach-record':
            sub.add_argument('--record', required=True, type=Path)
        elif name == 'session':
            sub.add_argument('--console', required=True)
            mode = sub.add_mutually_exclusive_group(required=True)
            mode.add_argument('--neutral', action='store_true')
            mode.add_argument('--sequence')
            sub.add_argument('--execute', action='store_true', help='Reserve internal hci0 and connect to the console')
    args = parser.parse_args(argv)
    try:
        if args.command in ('capture-ds4', 'import-ds4'):
            import ds4_usb
            info, features = ds4_usb.capture() if args.command == 'capture-ds4' else ds4_usb.load_capture(args.capture)
            save_profile(args.profile, info, features)
            result = dict(ok=True, type='dualshock4', needs_console_record=True)
        elif args.command == 'import-profile':
            info, features, kind, _ = load_profile(args.source, record=False)
            save_profile(args.profile, info, features)
            result = dict(ok=True, type=kind, needs_console_record=True)
        elif args.command == 'attach-record':
            result = dict(ok=True, descriptor_bytes=attach_record(args.profile, args.record))
        else:
            info, _, kind, descriptor = load_profile(args.profile)
            result = dict(ok=True, type=kind, descriptor_bytes=len(descriptor))
            if args.command == 'session':
                console = validate_mac(args.console)
                steps = parse_sequence(args.sequence or '')
                if not args.neutral and not steps:
                    raise ValueError('Empty sequence')
                result.update(dry_run=not args.execute, steps=len(steps), planned_seconds=plan_seconds(steps))
                if args.execute:
                    if sys.platform != 'linux':
                        raise ValueError('Live sessions require Linux')
                    env = dict(os.environ, PS5_PAD_DIR=str(args.profile.resolve()), PS5_BRIDGE_CONSOLE=console,
                               PS5_DIAGNOSTIC_ONLY='1' if args.neutral else '0', PS5_INPUT_SEQUENCE=args.sequence or '',
                               PS5_SEQUENCE_BUDGET='21')
                    return subprocess.run([sys.executable, str(Path(__file__).with_name('bridge_runtime.py'))], env=env).returncode
        print(json.dumps(result))
        return 0
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        # No exception payloads: malformed files and paths can contain secrets.
        print(json.dumps(dict(ok=False, error=type(exc).__name__, detail='Check profile format, files, identity and command arguments')), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
