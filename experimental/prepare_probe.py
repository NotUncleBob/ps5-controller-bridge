"""Prepare a public request nonce. No controller record or key is required."""
import argparse
import json
from pathlib import Path
import uuid
from bridge import write_private
from bt_common import validate_mac

STAMP = b'PS5BT_REQUEST_' + b'0' * 32


def stamp_probe(elf, request):
    if len(request) != 32 or any(c not in '0123456789abcdef' for c in request) or elf.count(STAMP) != 1:
        raise ValueError('Invalid probe or request stamp')
    return elf.replace(STAMP, b'PS5BT_REQUEST_' + request.encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--elf', type=Path, required=True)
    parser.add_argument('--address', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    address = validate_mac(args.address)
    request = uuid.uuid4().hex
    data = args.elf.read_bytes()
    if not data.startswith(b'\x7fELF'):
        parser.error('Input is not an ELF')
    data = stamp_probe(data, request)
    args.output.mkdir(mode=0o700)  # Refuse to reuse a previous request directory.
    write_private(args.output / 'probe.elf', data)
    write_private(args.output / f'target-{request}.txt', (address + '\n').encode())
    print(json.dumps({'request': request, 'prepared': True}))


if __name__ == '__main__':
    main()
