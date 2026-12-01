"""Leased operator viewers and incarnation-checked transient publication."""

import asyncio
import json
import time
import uuid
from typing import Annotated

from fastapi import Body, HTTPException

from legion.streaming import LiveBuffer


def add_live_routes(api, store, now=time.monotonic):
    buffers, leases, sources = {}, {}, {}

    def prune():
        for key, lease in list(leases.items()):
            if lease['expires'] < now() or store.get_swarm(lease['swarm']) is None:
                del leases[key]
        active = {lease['swarm'] for lease in leases.values()}
        for swarm in list(buffers):
            if swarm not in active:
                del buffers[swarm]
                sources.pop(swarm, None)

    def worker(worker_id, incarnation):
        w = store.get_worker(worker_id)
        if w is None:
            raise HTTPException(404, 'no worker')
        if incarnation != w['incarnation']:
            raise HTTPException(409, 'worker incarnation is not current')
        return w

    @api.post('/swarms/{swarm}/live/subscriptions')
    async def subscribe(swarm: str, body: Annotated[dict, Body()]):
        prune()
        sw = store.get_swarm(swarm)
        if sw is None:
            raise HTTPException(404, 'no swarm')
        agents = body.get('agents') or None
        if agents is not None and (not isinstance(agents, list) or
                                   any(not isinstance(a, str) for a in agents)):
            raise HTTPException(422, 'agents must be a list of names')
        if agents and any((a := store.get_agent(name)) is None or a['swarm'] != swarm
                          for name in agents):
            raise HTTPException(404, 'agent does not belong to swarm')
        types = {store.get_agent(a)['type'] for a in agents} if agents else set(sw['spec'].types)
        for name in types:
            ts = sw['spec'].types[name]
            config = ts.harbor.config if ts.harbor else {}
            if (ts.harbor is None or config.get('harness', 'pi') != 'pi' or
                    config.get('environment', {}).get('backend', 'podman') not in ('docker', 'podman')):
                raise HTTPException(409, f'live streaming requires Pi on Docker or Podman: {name}')
        if len(leases) >= 128:
            raise HTTPException(429, 'too many live viewers')
        key = uuid.uuid4().hex
        leases[key] = {'swarm': swarm, 'agents': agents, 'expires': now() + 30}
        buffer = buffers.setdefault(swarm, LiveBuffer(8 * 1024 * 1024))
        return {'id': key, 'epoch': buffer.epoch, 'lease_seconds': 30}

    @api.get('/swarms/{swarm}/live/subscriptions/{key}')
    async def output(swarm: str, key: str, after: int = 0, epoch: str | None = None,
                     wait: float = 15):
        prune()
        lease = leases.get(key)
        if lease is None or lease['swarm'] != swarm:
            raise HTTPException(404, 'live subscription expired; attach again')
        lease['expires'] = now() + 30
        buffer = buffers[swarm]
        deadline = time.monotonic() + max(0, min(wait, 15))
        while True:
            result = buffer.read(max(0, after), epoch, lease['agents'])
            if result['records'] or result['gap'] or result['reset'] or time.monotonic() >= deadline:
                return result
            await asyncio.sleep(0.1)

    @api.delete('/swarms/{swarm}/live/subscriptions/{key}')
    async def detach(swarm: str, key: str):
        if key in leases and leases[key]['swarm'] == swarm:
            del leases[key]
        prune()
        return {'ok': True}

    @api.get('/workers/{worker_id}/live/subscriptions')
    async def subscriptions(worker_id: str, incarnation: str | None = None):
        prune()
        w = worker(worker_id, incarnation)
        selected = [{'id': key, 'agents': lease['agents']} for key, lease in leases.items()
                    if lease['swarm'] == w['swarm']]
        buffer = buffers.get(w['swarm'])
        return {'epoch': buffer.epoch if buffer else None, 'subscriptions': selected}

    @api.post('/workers/{worker_id}/live/output')
    async def publish(worker_id: str, body: Annotated[dict, Body()], incarnation: str | None = None):
        prune()
        w = worker(worker_id, incarnation)
        rows = body.get('records')
        if not isinstance(rows, list) or len(rows) > 1024 or len(json.dumps(rows)) > 512 * 1024:
            raise HTTPException(413, 'live batch too large')
        for row in rows:
            a = store.get_agent(row.get('agent', '')) if isinstance(row, dict) else None
            if a is None or a['worker'] != worker_id or a['swarm'] != w['swarm']:
                raise HTTPException(403, 'worker does not own agent')
            if not isinstance(row.get('seq'), int) or not isinstance(row.get('epoch'), str):
                raise HTTPException(422, 'invalid live cursor')
        buffer = buffers.get(w['swarm'])
        if buffer is None or body.get('epoch') != buffer.epoch:
            return {'ok': False, 'reset': True}
        seen = sources.setdefault(w['swarm'], {})
        for row in rows:
            source = (worker_id, incarnation, row['agent'], row['epoch'])
            if row['seq'] <= seen.get(source, 0):
                continue
            seen[source] = row['seq']
            for old in list(seen):
                if old[2] == row['agent'] and old != source:
                    del seen[old]
                    buffer.append('reset', {'text': 'live source replaced'}, agent=row['agent'],
                                  worker=worker_id, incarnation=incarnation,
                                  trial=row.get('trial'), turn=row.get('turn'))
            buffer.append(row.get('kind', 'notice'), row.get('payload'),
                          agent=row['agent'], worker=worker_id, incarnation=incarnation,
                          trial=row.get('trial'), turn=row.get('turn'),
                          source_epoch=row['epoch'], source_seq=row['seq'],
                          emitted_at=row.get('time'))
        return {'ok': True}
