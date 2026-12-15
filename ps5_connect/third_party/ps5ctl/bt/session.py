"""Running a Bluetooth session from the orchestration: rate limit, adapter health, a subprocess, its summary.

The session itself runs in its own process (emulate.py) so its watchdog can always give the adapter back.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .radio import Adapter, busy

# Measured: the Pi 4's chip hung after 7 sessions in ~16 minutes. Defaults stay well under that.
DEFAULT_MIN_GAP = 20.0
DEFAULT_MAX_PER_WINDOW = 6
WINDOW = 600.0


class SessionRefused(RuntimeError):
    pass


def _history_file(data):
    return Path(data) / 'bt' / 'sessions.json'


def _history(data):
    try:
        return [t for t in json.loads(_history_file(data).read_text()) if time.time() - t < WINDOW]
    except (OSError, ValueError):
        return []


def _note(data):
    path = _history_file(data)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    times = _history(data) + [time.time()]
    path.write_text(json.dumps(times))


def wait_needed(data, min_gap=DEFAULT_MIN_GAP, max_per_window=DEFAULT_MAX_PER_WINDOW):
    """Seconds until another session is allowed (0 = now)."""
    times = _history(data)
    wait = 0.0
    if times:
        wait = max(wait, min_gap - (time.time() - times[-1]))
    if len(times) >= max_per_window:
        wait = max(wait, WINDOW - (time.time() - times[-max_per_window]))
    return max(0.0, wait)


def run(data, controller, mode, console_bt, *, console_ip='', adapter=0, sequence='', dry_run=False,
        min_gap=DEFAULT_MIN_GAP, max_per_window=DEFAULT_MAX_PER_WINDOW, max_wait=30.0, on_event=None, timeout=150):
    """Runs one session; returns its summary dict (always has 'ok'). Waits up to max_wait for the rate limit."""
    wait = wait_needed(data, min_gap, max_per_window)
    if wait > max_wait:
        raise SessionRefused(f'Bluetooth rate limit: next session allowed in {wait:.0f} s (protects the adapter)')
    if wait:
        if on_event:
            on_event({'stage': 'rate_limit_wait', 'seconds': round(wait, 1)})
        time.sleep(wait)
    if busy(data):
        raise SessionRefused('another Bluetooth session is running')
    health = Adapter(data, adapter).health()
    if not health['ok'] and not health.get('dirty'):
        raise SessionRefused(f'Bluetooth adapter not usable: {health.get("error")}')
    cmd = [sys.executable, '-m', 'ps5ctl.bt.emulate', mode, '--data', str(data), '--controller', controller,
           '--console-bt', console_bt or '', '--adapter', str(adapter)]
    if console_ip:
        cmd += ['--console-ip', console_ip]
    if sequence:
        cmd += ['--sequence', sequence]
    if dry_run:
        cmd.append('--dry-run')
    _note(data)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    summary = None
    # A session that hangs is terminated; its own watchdog then gives the adapter back.
    killer = threading.Timer(timeout, proc.terminate)
    killer.start()
    errors = []
    reader = threading.Thread(target=lambda: errors.extend(proc.stderr), daemon=True)
    reader.start()
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith('{'):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('stage') == 'summary':
                summary = event
            elif on_event:
                on_event(event)
        proc.wait()
    finally:
        killer.cancel()
        reader.join(timeout=2)
        err = ''.join(errors)
    if summary is None:
        tail = (err or '').strip().splitlines()[-3:]
        summary = dict(ok=False, mode=mode, error='the session ended without a summary: ' + ' | '.join(tail))
    return summary


def open_interactive(data, controller, console_bt, *, adapter=0, max_wait=40.0,
                     rate_limit=True):
    """Start a bounded input session; the caller owns its stdin and stdout pipes."""
    if rate_limit:
        wait = wait_needed(data)
        if wait > max_wait:
            raise SessionRefused(f'Bluetooth rate limit: next session allowed in {wait:.0f} s')
        if wait:
            time.sleep(wait)
    if busy(data):
        raise SessionRefused('another Bluetooth session is running')
    health = Adapter(data, adapter).health()
    if not health['ok'] and not health.get('dirty'):
        raise SessionRefused(f'Bluetooth adapter not usable: {health.get("error")}')
    command = [sys.executable, '-m', 'ps5ctl.bt.emulate', 'interactive', '--data', str(data),
               '--controller', controller, '--console-bt', console_bt, '--adapter', str(adapter)]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    if rate_limit:
        _note(data)
    return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env)
