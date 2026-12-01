"""Operator live viewer. Ctrl-C only releases this viewer's lease."""

import json
import time
import unicodedata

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


def follow(api, swarm, agents=None, reasoning=True, as_json=False):
    subscription, epoch, cursor = None, None, 0

    def notice(kind, text):
        typer.echo(render({'kind': kind, 'payload': {'text': text}}, as_json=as_json))

    try:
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
                page = api.live_poll(swarm, subscription, cursor, epoch)
                if page['reset']:
                    notice('reset', 'controller live buffer reset')
                if page['gap']:
                    notice('gap', 'live buffer rolled over; some output is unavailable')
                for row in page['records']:
                    line = render(row, reasoning, as_json)
                    if line is not None:
                        typer.echo(line)
                epoch, cursor = page['epoch'], page['next']
                if not page['records']:
                    notice('waiting', 'no new live output')
            except ClientError as exc:
                if exc.status in (401, 403, 409, 422):
                    raise
                if subscription is None and exc.status == 404:
                    raise
                notice('reconnecting', str(exc))
                subscription = None
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        if subscription is not None:
            try:
                api.live_detach(swarm, subscription)
            except (ClientError, KeyboardInterrupt):
                pass  # an unreachable controller expires the lease within 30 seconds
