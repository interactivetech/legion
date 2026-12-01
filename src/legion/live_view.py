"""Operator live viewer. Ctrl-C only releases this viewer's lease."""

import json
import shutil
import signal
import sys
import threading
import time
import unicodedata
from collections import deque

import typer

from legion.client import ClientError


def clean(value):
    return ''.join(c for c in str(value) if c in '\n\t' or
                   not unicodedata.category(c).startswith('C'))


def render(row, reasoning=True, as_json=False):
    if not reasoning and row['kind'] == 'reasoning':
        return None
    if as_json:
        return json.dumps(row, ensure_ascii=True)
    payload = row.get('payload') or {}
    value = payload.get('text')
    if value is None:
        value = json.dumps(payload, ensure_ascii=True)
    return clean(f"[{row.get('agent') or 'live'} {row['kind']}] {value}")


def clip(value, width, tail=False):
    """Fit one physical terminal line, including wide Unicode characters."""
    output, cells = [], 0
    for char in reversed(value) if tail else value:
        size = 0 if unicodedata.combining(char) else (
            2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1)
        if cells + size > width:
            break
        output.append(char)
        cells += size
    return ''.join(reversed(output) if tail else output)


class RollingView:
    """A small, bounded screen of recent actions; adjacent deltas share a row."""

    def __init__(self, swarm, lines=12):
        self.swarm = swarm
        self.rows = deque(maxlen=lines)
        self.updated = time.monotonic()

    def add(self, row):
        kind, payload = row['kind'], row.get('payload') or {}
        agent = row.get('agent') or 'live'
        key = (agent, kind, row.get('turn'), payload.get('id'), payload.get('index'))
        text = payload.get('text')
        if text is None:
            text = json.dumps(payload, ensure_ascii=False)
        text = clean(text)
        label = f"{agent} {kind}" + (f" {clean(payload['name'])}" if payload.get('name') else '')
        if kind in ('text', 'reasoning', 'tool_call_delta', 'tool_result') and self.rows and (
                self.rows[-1][0] == key and payload.get('mode') != 'replace'):
            _, label, previous = self.rows.pop()
            text = previous + text
        self.rows.append((key, label, text[-512:]))
        self.updated = time.monotonic()

    def frame(self, columns, height):
        width = max(1, columns - 1)  # spare the last column: no automatic terminal wrapping
        header = f'{self.swarm} | latest actions | Ctrl-C detaches | --scroll for full output'
        if height <= 1:
            return clip(header, width)
        count = max(0, min(self.rows.maxlen, height - 3))
        rows = list(self.rows)[-count:] if count else []
        body = []
        for _, label, text in rows:
            prefix = clip(' '.join(f'[{label}]'.split()) + ' ', width // 2)
            body.append(clip(prefix + clip(' '.join(text.split()), width - len(prefix), tail=True),
                             width))
        footer = f'Last update {time.monotonic() - self.updated:.0f}s ago; showing {len(rows)} recent actions'
        return '\n'.join([clip(header, width), *body, clip(footer, width)])

    def draw(self):
        columns, height = shutil.get_terminal_size()
        typer.echo('\x1b[H' + self.frame(columns, height) + '\x1b[J', nl=False)


def follow(api, swarm, agents=None, reasoning=True, as_json=False, scroll=False, lines=12):
    subscription, epoch, cursor = None, None, 0
    rolling = RollingView(swarm, lines) if sys.stdout.isatty() and not (as_json or scroll) else None
    previous_term = None

    def terminate_viewer(_signum, _frame):
        raise KeyboardInterrupt  # driver cleanup must restore the screen like Ctrl-C

    def output(row):
        if not reasoning and row['kind'] == 'reasoning':
            return
        if rolling is not None:
            rolling.add(row)
        else:
            typer.echo(render(row, reasoning, as_json))

    def notice(kind, text):
        output({'kind': kind, 'payload': {'text': text}})

    try:
        if rolling is not None:
            if threading.current_thread() is threading.main_thread():
                previous_term = signal.signal(signal.SIGTERM, terminate_viewer)
            typer.echo('\x1b[?1049h\x1b[?25l', nl=False)
            rolling.draw()
        while True:
            try:
                if subscription is None:
                    info = api.live_subscribe(swarm, agents)
                    subscription = info['id']
                    if epoch and info['epoch'] != epoch:
                        notice('reset', 'controller live buffer reset; some output is unavailable')
                        cursor = 0
                    epoch = info['epoch']
                    notice('notice', 'attached; waiting for live output (Ctrl-C detaches)')
                    if rolling is not None:
                        rolling.draw()
                page = api.live_poll(swarm, subscription, cursor, epoch)
                if page['reset']:
                    notice('reset', 'controller live buffer reset')
                if page['gap']:
                    notice('gap', 'live buffer rolled over; some output is unavailable')
                for row in page['records']:
                    output(row)
                epoch, cursor = page['epoch'], page['next']
                if not page['records']:
                    notice('waiting', 'no new live output')
                if rolling is not None:
                    rolling.draw()
            except ClientError as exc:
                if exc.status in (401, 403, 409, 422):
                    raise
                if subscription is None and exc.status == 404:
                    raise
                notice('reconnecting', str(exc))
                if rolling is not None:
                    rolling.draw()
                subscription = None
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if previous_term is not None:
            signal.signal(signal.SIGTERM, previous_term)
        if rolling is not None:
            typer.echo('\x1b[?25h\x1b[?1049l', nl=False)
        if subscription is not None:
            try:
                api.live_detach(swarm, subscription)
            except (ClientError, KeyboardInterrupt):
                pass  # an unreachable controller expires the lease within 30 seconds
