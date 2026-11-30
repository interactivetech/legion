"""Additional experiment evidence beyond a Harbor verifier's numeric reward."""
import json
from pathlib import Path


def interrupted_turns(bundle):
    """Controller turn timeouts can leave a normal Trial result and reward zero."""
    path = Path(bundle) / 'events.jsonl'
    if not path.exists():
        return []
    interrupted = []
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if event.get('type') == 'turn_interrupted':
            data = event.get('data', {})
            reason = data.get('data', data).get('reason', 'unknown')
            interrupted.append({'agent': event.get('agent'), 'reason': reason})
    return interrupted


def completed(record):
    """Apply evidence checks to old receipts too, without rewriting their history."""
    return (record.get('outcome') == 'completed' and record.get('bundle')
            and not interrupted_turns(record['bundle']))
