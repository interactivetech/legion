"""Bounded transient output, separate from sessions and usage accounting."""

import json
import time
import uuid
from collections import deque


class LiveBuffer:
    def __init__(self, limit=4 * 1024 * 1024, ttl=60):
        self.limit, self.ttl = limit, ttl
        self.epoch = uuid.uuid4().hex
        self.sequence = 0
        self.rows = deque()
        self.bytes = 0

    def trim(self):
        cutoff = time.time() - self.ttl
        while self.rows and (self.bytes > self.limit or self.rows[0][0]['time'] < cutoff):
            _, size = self.rows.popleft()
            self.bytes -= size

    def append(self, kind, payload=None, **identity):
        self.sequence += 1
        row = {**identity, 'epoch': self.epoch, 'seq': self.sequence, 'time': time.time(),
               'kind': kind, 'payload': payload or {}}
        size = len(json.dumps(row).encode())
        self.rows.append((row, size))
        self.bytes += size
        self.trim()

    def read(self, after=0, epoch=None, agents=None, limit=256 * 1024):
        self.trim()
        reset = epoch is not None and epoch != self.epoch
        if reset:
            after = 0
        first = self.rows[0][0]['seq'] if self.rows else self.sequence + 1
        gap = after < first - 1
        output, size, cursor = [], 0, max(after, first - 1)
        for row, count in self.rows:
            if row['seq'] <= cursor:
                continue
            if agents is None or row.get('agent') in agents:
                if output and size + count > limit:
                    break
                output.append(row)
                size += count
            cursor = row['seq']
        return {'epoch': self.epoch, 'next': cursor, 'gap': gap, 'reset': reset,
                'records': output}
