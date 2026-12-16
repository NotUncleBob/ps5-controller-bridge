"""Start the bundled elfldr only when the configured console has no loader on :9021."""
import hashlib
import http.client
import json
import socket
import struct
import time
import uuid
from importlib import resources
from urllib.parse import quote

ELFLDR_VERSION = 'v0.28'
ELFLDR_SHA256 = '66968bae6159d8fb06125fcd43fb99cf64d6bfdf730c70f37a6f5d056ff63458'
BOOTSTRAP_PORT = 9020
MANAGER_PORT = 8084
PROBE = b'GET /?uri=file:/data/ps5ctl/.elfldr-probe HTTP/1.1\r\nConnection: close\r\n\r\n'


class LoaderError(RuntimeError):
    pass


def image():
    elf = resources.files('ps5ctl').joinpath('elfldr-ps5.elf').read_bytes()
    if not elf.startswith(b'\x7fELF') or hashlib.sha256(elf).hexdigest() != ELFLDR_SHA256:
        raise LoaderError('the bundled elfldr image failed its SHA-256 check')
    return elf


def _abort(sock):
    # A silent client can wedge a stock elfldr. Reset a probe that got no answer.
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
    except OSError:
        pass


def probe(host, port=9021, connect_timeout=3, reply_timeout=3):
    """healthy, absent or unresponsive; a timeout is never treated as absence."""
    try:
        sock = socket.create_connection((host, port), timeout=connect_timeout)
    except ConnectionRefusedError:
        return 'absent'
    except OSError as exc:
        raise LoaderError(f'cannot reach the console loader: {exc}') from exc
    with sock:
        sock.settimeout(reply_timeout)
        try:
            sock.sendall(PROBE)
            sock.recv(64)  # An error line or a clean close means the listener answered.
            return 'healthy'
        except (OSError, TimeoutError):
            _abort(sock)
            return 'unresponsive'


def _send_bootstrap(host, elf, port=BOOTSTRAP_PORT):
    """The jailbreak's initial loader receives the ELF bytes on :9020, then EOF."""
    with socket.create_connection((host, port), timeout=3) as sock:
        sock.settimeout(15)
        sock.sendall(elf)
        sock.shutdown(socket.SHUT_WR)


def _manager_request(host, method, path, body=None):
    conn = http.client.HTTPConnection(host, MANAGER_PORT, timeout=15)
    headers = {'X-PLDMGR-Request': '1'}
    if body is not None:
        headers['Content-Type'] = 'application/octet-stream'
    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read(4 * 1024 * 1024 + 1)
        if len(data) > 4 * 1024 * 1024:
            raise LoaderError('Payload Manager response is too large')
        return response.status, data
    finally:
        conn.close()


def _manager_json(host, path):
    status, body = _manager_request(host, 'GET', path)
    if status != 200:
        raise LoaderError(f'Payload Manager returned HTTP {status} for {path.split("?")[0]}')
    try:
        return json.loads(body)
    except (UnicodeDecodeError, ValueError) as exc:
        raise LoaderError('Payload Manager returned invalid JSON') from exc


def _send_manager(host, elf):
    """Use the PS5Upload PoC route, with a unique temporary name and verified removal."""
    status, _ = _manager_request(host, 'GET', '/version')
    if status != 200:
        raise LoaderError(f'Payload Manager is unavailable (HTTP {status})')
    name = f'ps5ctl-elfldr-a{uuid.uuid4().hex[:10]}.elf'
    encoded = quote(name, safe='-_.~')
    check_path = f'/manage:check?filename={encoded}'
    check = _manager_json(host, check_path)
    if check.get('folder_name') != name[:-4] or check.get('folder_exists') or check.get('file_exists'):
        raise LoaderError('Payload Manager did not confirm an unused, isolated upload folder')

    attempted = False
    try:
        attempted = True
        status, _ = _manager_request(host, 'POST', f'/manage:upload?filename={encoded}', elf)
        if status != 200:
            raise LoaderError(f'Payload Manager upload failed (HTTP {status})')
        listing = _manager_json(host, '/list_payloads')
        paths = listing.get('items', listing.get('payloads', []))
        paths = [p if isinstance(p, str) else p.get('path', '') for p in paths if isinstance(p, (str, dict))]
        matches = [p for p in paths if isinstance(p, str) and p.startswith('/data/pldmgr/')
                   and p.endswith('/' + name)]
        if len(matches) != 1:
            raise LoaderError('Payload Manager did not list exactly one uploaded ELF')
        status, _ = _manager_request(host, 'POST', '/loadpayload:' + quote(matches[0], safe='/-_.~'))
        if status != 200:
            raise LoaderError(f'Payload Manager refused to launch elfldr (HTTP {status})')
        time.sleep(2)
    finally:
        if attempted:
            status, _ = _manager_request(host, 'POST', f'/manage:delete?filename={encoded}')
            if status != 200:
                raise LoaderError(f'Payload Manager did not remove the temporary ELF (HTTP {status})')
            after = _manager_json(host, check_path)
            if after.get('folder_exists') or after.get('file_exists'):
                raise LoaderError('the temporary ELF still exists in Payload Manager')


def ensure(host, port=9021, allow_temporary_cleanup=False, on_event=None):
    """Return the route used. Never replace a healthy or merely unresponsive loader."""
    def event(stage, **details):
        if on_event:
            on_event({'stage': stage, **details})

    health = probe(host, port)
    event('elfldr_checked', health=health)
    if health == 'healthy':
        return {'loader': 'already_running', 'version': None}
    if health != 'absent':
        raise LoaderError('elfldr accepts connections but does not answer; it will not be replaced automatically')
    elf = image()
    # Another service may have started elfldr while the image was checked.
    health = probe(host, port)
    if health == 'healthy':
        return {'loader': 'already_running', 'version': None}
    if health != 'absent':
        raise LoaderError('elfldr became unresponsive; it will not be replaced automatically')
    try:
        _send_bootstrap(host, elf)
        route = 'bootstrap_tcp'
    except ConnectionRefusedError:
        if not allow_temporary_cleanup:
            raise LoaderError('no bootstrap loader on :9020; Payload Manager needs approval to upload and remove a temporary ELF')
        event('elfldr_payload_manager')
        _send_manager(host, elf)
        route = 'payload_manager'
    except OSError as exc:
        raise LoaderError(f'could not send elfldr to the bootstrap loader: {exc}') from exc
    event('elfldr_sent', route=route, version=ELFLDR_VERSION)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        time.sleep(.75)
        health = probe(host, port, connect_timeout=2, reply_timeout=2)
        if health == 'healthy':
            event('elfldr_ready', route=route)
            return {'loader': route, 'version': ELFLDR_VERSION}
    raise LoaderError(f'elfldr was sent, but did not answer on :{port} within 20 seconds')
