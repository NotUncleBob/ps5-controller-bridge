"""Bounded button plans, usable without Bluetooth dependencies."""
import re

FACE = {'square':(0,0x10),'cross':(0,0x20),'x':(0,0x20),'circle':(0,0x40),'o':(0,0x40),'triangle':(0,0x80),
        'l1':(1,1),'r1':(1,2),'l2':(1,4),'r2':(1,8),'create':(1,0x10),'share':(1,0x10),
        'options':(1,0x20),'l3':(1,0x40),'r3':(1,0x80),'ps':(2,1),'touchpad':(2,2)}
HAT = {'up':0,'right':2,'down':4,'left':6}
GAP_MS = 250


def parse_sequence(text):
    if len(text) > 4096:
        raise ValueError('Sequence is too long')
    steps = []
    for token in text.lower().split():
        if token.startswith('wait:'):
            value = token[5:]
            if not value.isdigit() or not 1 <= int(value) <= 20000:
                raise ValueError('Wait must be 1..20000 ms')
            steps.append(('wait', None, int(value)))
        else:
            match = re.fullmatch(r'(?:(\d{1,2})x)?([a-z0-9]+)(?::(\d{1,4}))?', token)
            if not match:
                raise ValueError('Invalid button token')
            count, name, hold = match.groups()
            count, hold = int(count or 1), int(hold or 100)
            if name not in FACE and name not in HAT:
                raise ValueError('Unknown button')
            if not 1 <= count <= 50 or not 1 <= hold <= 2000:
                raise ValueError('Repeat must be 1..50 and hold must be 1..2000 ms')
            steps.extend([('press', name, hold)] * count)
        if len(steps) > 60:
            raise ValueError('Sequence has too many steps')
    if plan_seconds(steps) > 20:
        raise ValueError('Sequence exceeds 20 seconds')
    return steps


def plan_seconds(steps):
    return sum(ms if kind == 'wait' else ms + GAP_MS for kind, _, ms in steps) / 1000
