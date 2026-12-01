"""Read-only scoring of saved native maze evidence; writes tables and optional figures."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from maze_analysis import analyze, finished, timestamp

from legion import results


def comparison(selected, trees, baseline, candidate):
    pairs = [(selected[t, *baseline], selected[t, *candidate]) for t in trees]
    both = [(a, b) for a, b in pairs if a['score'] == b['score'] == 1]
    return {
        'baseline': {'mode': baseline[0], 'agents': baseline[1]},
        'candidate': {'mode': candidate[0], 'agents': candidate[1]},
        'paired_trees': len(pairs),
        'candidate_only_wins': sum(b['score'] > a['score'] for a, b in pairs),
        'baseline_only_wins': sum(a['score'] > b['score'] for a, b in pairs),
        'both_win': len(both),
        'both_lose': sum(a['score'] == b['score'] == 0 for a, b in pairs),
        'success_delta': (sum(b['score'] - a['score'] for a, b in pairs) / len(pairs)
                          if pairs else None),
        # Timing comparisons use only jointly successful trees; never invent loss times.
        'mean_baseline_exit_seconds_both_win': (
            sum(a['exit_seconds'] for a, _ in both) / len(both) if both else None),
        'mean_candidate_exit_seconds_both_win': (
            sum(b['exit_seconds'] for _, b in both) / len(both) if both else None),
    }


def main(root):
    rows, selected = [], {}
    protocol_path = root / 'protocol.json'
    protocol = json.loads(protocol_path.read_text()) if protocol_path.exists() else None
    windows = set()
    for path in sorted(root.glob('*/attempt.json')):
        row = json.loads(path.read_text())
        if row['tree'] == 'maze-t32':
            continue
        window = row.get('search_seconds', 360)
        windows.add(window)
        if len(windows) > 1 or (protocol and window != protocol['search_seconds']):
            raise ValueError('Mixed search windows: score each frozen protocol root separately')
        row['score'] = int(row['outcome'] == 'win') if finished(row) else None
        if row.get('bundle'):
            evidence = analyze(row['bundle'], row.get('search_started_at'), window,
                               row.get('lifecycle'))
            row['execution_reliability'] = evidence['execution_reliability']
            if row['score'] == 1 and not evidence['winners']:
                raise ValueError(f'Win receipt has no verified in-window winner: {path}')
            rooms, total_unique, moves, reached = set(), 0, 0, []
            for agent in evidence['agents']:
                if not agent['evidence']:
                    continue
                start = agent['final']['start']
                in_window = [m for m in agent['moves']
                             if timestamp(m['time']) <= row['search_started_at'] + row.get('search_seconds', 360)]
                visited = {m['to'] for m in in_window if m.get('ok')} - {start}
                moves += sum(bool(m.get('ok')) for m in in_window)
                total_unique += len(visited)
                rooms |= visited
                if agent['agent'] in evidence['winners']:
                    reached.append(timestamp(agent['final']['reached_at']) - row['search_started_at'])
            row.update(total_moves=moves, unique_rooms=len(rooms),
                       overlapping_rooms=total_unique - len(rooms),
                       exit_seconds=min(reached) if reached else None)
            # Public event usage; count each assistant message once, including cached input.
            run = results.load(row['bundle'])
            events = run.root / 'events.jsonl'
            tokens, seen = defaultdict(int), set()
            if events.exists():
                for line in events.read_text().splitlines():
                    event = json.loads(line)
                    data = event.get('data', {})
                    message = data.get('message', {})
                    key = (event.get('agent'), data.get('id'))
                    if event.get('type') != 'message' or message.get('role') != 'assistant' or key in seen:
                        continue
                    seen.add(key)
                    for name in ('input', 'output', 'cacheRead'):
                        tokens[name] += message.get('usage', {}).get(name, 0) or 0
            row.update({f'tokens_{k}': v for k, v in tokens.items()})
        board = path.parent / 'board/export/board.jsonl'
        row['board_posts'] = len(board.read_text().splitlines()) if board.exists() else 0
        rows.append(row)
        if row['score'] is not None:
            selected.setdefault((row['tree'], row['mode'], row['agents']), row)
    conditions = [('solo', 1), ('independent', 2), ('independent', 4),
                  ('cooperative', 2), ('cooperative', 4)]
    trees = sorted({t for t, _, _ in selected if all((t, m, n) in selected for m, n in conditions)})
    summary = {'protocol': protocol, 'paired_trees': trees, 'conditions': [],
               'infrastructure_failure_attempts': sum(r['outcome'] == 'infrastructure_failure'
                                                       for r in rows),
               'running_attempts': sum(r['outcome'] == 'running' for r in rows),
               'interpretation': 'Exploratory paired pilot on three trees, not a significance test. '
                                 'Larger teams receive more moves and inference; compare cooperation '
                                 'against independent teams of the same size.'}
    for mode, n in conditions:
        values = [selected[t, mode, n]['score'] for t in trees]
        summary['conditions'].append({'mode': mode, 'agents': n,
                                      'valid': sum(m == mode and a == n for _, m, a in selected),
                                      'paired_success': sum(values) / len(values) if values else None})
    summary['scaling_comparisons'] = [comparison(selected, trees, ('solo', 1), (mode, n))
                                      for mode, n in conditions if n > 1]
    summary['cooperation_comparisons'] = [comparison(selected, trees, ('independent', n),
                                                    ('cooperative', n)) for n in (2, 4)]
    (root / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    fields = sorted(set().union(*(r.keys() for r in rows))) if rows else ['tree', 'outcome']
    with (root / 'scores.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, indent=2))
    if not trees:
        print('No complete matched trees; tables written, no accuracy curve fabricated.')
        return
    # Plotting stays optional and outside Legion runtime dependencies.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 4))
    for mode in ('independent', 'cooperative'):
        means = [sum(selected[t, 'solo' if n == 1 else mode, n]['score'] for t in trees)
                 / len(trees) * 100 for n in (1, 2, 4)]
        ax.plot([1, 2, 4], means, 'o-', label=mode)
    ax.set(xticks=[1, 2, 4], ylim=(-3, 103), xlabel='Search agents',
           ylabel='Team success (%)', title=f's3-maze pilot: {len(trees)} matched trees, '
           f'{(protocol["search_seconds"] if protocol else next(iter(windows))) / 60:g} min search')
    ax.legend()
    ax.grid(alpha=.25)
    fig.tight_layout()
    for ext in ('png', 'svg'):
        fig.savefig(root / f'success.{ext}', dpi=180)
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    main(parser.parse_args().root.resolve())
