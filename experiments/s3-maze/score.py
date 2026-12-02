"""Read-only scoring of saved native maze evidence; writes tables and optional figures."""
import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

from maze_analysis import analyze, finished, timestamp

from legion import results


def comparison(selected, trees, baseline, candidate):
    pairs = [(selected[t, *baseline], selected[t, *candidate]) for t in trees]
    both = [(a, b) for a, b in pairs if a['score'] == b['score'] == 1
            and a.get('exit_seconds') is not None and b.get('exit_seconds') is not None]
    return {
        'baseline': {'mode': baseline[0], 'agents': baseline[1]},
        'candidate': {'mode': candidate[0], 'agents': candidate[1]},
        'paired_trees': len(pairs),
        'candidate_only_wins': sum(b['score'] > a['score'] for a, b in pairs),
        'baseline_only_wins': sum(a['score'] > b['score'] for a, b in pairs),
        'both_win': sum(a['score'] == b['score'] == 1 for a, b in pairs),
        'joint_success_timing_pairs': len(both),
        'both_lose': sum(a['score'] == b['score'] == 0 for a, b in pairs),
        'success_delta': (sum(b['score'] - a['score'] for a, b in pairs) / len(pairs)
                          if pairs else None),
        # Timing comparisons use only jointly successful trees; never invent loss times.
        'mean_baseline_exit_seconds_both_win': (
            sum(a['exit_seconds'] for a, _ in both) / len(both) if both else None),
        'mean_candidate_exit_seconds_both_win': (
            sum(b['exit_seconds'] for _, b in both) / len(both) if both else None),
    }


def wilson(wins, count):
    if not count:
        return None
    z = 1.959963984540054
    p = wins / count
    center = (p + z * z / (2 * count)) / (1 + z * z / count)
    radius = z * math.sqrt(p * (1 - p) / count + z * z / (4 * count * count)) / (1 + z * z / count)
    return [max(0, center - radius), min(1, center + radius)]


def rates(selected, trees, conditions):
    values = []
    for mode, n in conditions:
        scores = [selected[t, mode, n]['score'] for t in trees if (t, mode, n) in selected]
        wins, count = sum(scores), len(scores)
        values.append({'mode': mode, 'agents': n, 'wins': wins, 'n': count,
                       'expected_n': len(trees), 'partial': count != len(trees),
                       'success_rate': wins / count if count else None,
                       'wilson_95': wilson(wins, count)})
    return values


def study_summary(definition, selected, rows, protocol):
    conditions = definition['conditions']
    tasks = definition['trees']
    matched = [t for t in tasks if all((t, m, n) in selected for m, n in conditions)]
    extension_conditions = [*conditions, *definition['extension']['conditions']]
    extension_tasks = definition['extension']['trees']
    extension_matched = [t for t in extension_tasks
                         if all((t, m, n) in selected for m, n in extension_conditions)]
    complete = len(matched) == len(tasks)
    primary_tasks = [t for t in tasks if (t, 'solo', 1) in selected and (t, 'cooperative', 4) in selected]
    primary = comparison(selected, primary_tasks, ('solo', 1), ('cooperative', 4))
    discordant = primary['candidate_only_wins'] + primary['baseline_only_wins']
    small = min(primary['candidate_only_wins'], primary['baseline_only_wins'])
    primary['exact_mcnemar_two_sided_p'] = (min(1, 2 * sum(math.comb(discordant, k)
        for k in range(small + 1)) / 2 ** discordant) if discordant else 1.0) if complete else None
    primary['confirmatory_eligible'] = complete
    reliability = defaultdict(int)
    for row in rows:
        reliability[row.get('execution_reliability', 'unavailable')] += 1
    comparisons = []
    for n in (2, 4):
        paired = [t for t in tasks if all((t, m, n) in selected for m in ('independent', 'cooperative'))]
        comparisons.append(comparison(selected, paired, ('independent', n), ('cooperative', n)))
    metrics = []
    for mode, n in [*conditions, *definition['extension']['conditions']]:
        attempts = [r for r in rows if r['mode'] == mode and r['agents'] == n]
        fields = ('total_moves', 'board_posts', 'tokens_input', 'tokens_output', 'tokens_cacheRead')
        metrics.append({'mode': mode, 'agents': n, 'attempts': len(attempts),
                        'scored_runs': sum(r.get('score') is not None for r in attempts),
                        'recorded_totals': {k: sum(r.get(k, 0) or 0 for r in attempts) for k in fields},
                        'runs_with_recorded_metric': {k: sum(r.get(k) is not None for r in attempts) for k in fields}})
    return {'protocol': protocol, 'study': definition, 'primary_complete': complete,
            'primary_expected_runs': len(tasks) * len(conditions),
            'primary_valid_runs': sum((t, m, n) in selected for t in tasks for m, n in conditions),
            'primary_comparison': primary, 'conditions': rates(selected, tasks, conditions),
            'paired_trees': matched, 'matched_conditions': rates(selected, matched, conditions),
            'cooperation_comparisons': comparisons,
            'scaling_comparisons': [comparison(selected,
                [t for t in tasks if (t, 'solo', 1) in selected and (t, m, n) in selected],
                ('solo', 1), (m, n)) for m, n in conditions if n > 1],
            'extension': {'expected_trees': extension_tasks, 'paired_trees': extension_matched,
                          'partial': len(extension_matched) != len(extension_tasks),
                          'conditions': rates(selected, extension_matched, extension_conditions),
                          'cooperation_comparison': comparison(selected, extension_matched,
                                                               ('independent', 8), ('cooperative', 8))},
            'recorded_metrics': metrics, 'execution_reliability': dict(reliability),
            'infrastructure_failure_attempts': sum(r['outcome'] == 'infrastructure_failure' for r in rows),
            'interrupted_attempts': sum(bool(r.get('operator_interrupt_at')) for r in rows),
            'running_attempts': sum(r['outcome'] == 'running' for r in rows),
            'interpretation': ('Primary matrix complete; exact paired test is for cooperative four versus solo only. '
                               if complete else 'INCOMPLETE primary matrix: no confirmatory primary claim. ') +
                              'Other comparisons are descriptive. Missing runs are not losses. '
                              'Extension curves use only matched extension tasks at every size. '
                              'More agents receive more moves and inference; server queuing is included. '
                              'Flat or negative scaling is a valid outcome; historical pilot excluded.'}


def plot_study(root, definition, selected, summary):
    # Optional analysis dependency; no plotting package is needed by the runner.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    for suffix, trees, sizes, expected in (
        ('', summary['paired_trees'], (1, 2, 4), len(definition['trees'])),
        ('-eight-agent', summary['extension']['paired_trees'], (1, 2, 4, 8),
         len(definition['extension']['trees'])),
    ):
        fig, ax = plt.subplots(figsize=(7, 4))
        if not trees and suffix:
            plt.close(fig)
            # Remove stale derived graphs if receipts were corrected after an earlier scoring.
            for ext in ('png', 'svg'):
                (root / f'success{suffix}.{ext}').unlink(missing_ok=True)
            continue
        for mode in ('independent', 'cooperative'):
            if not trees:
                continue
            values = [sum(selected[t, 'solo' if n == 1 else mode, n]['score'] for t in trees)
                      for n in sizes]
            means = [v / len(trees) * 100 for v in values]
            bounds = [wilson(v, len(trees)) for v in values]
            ax.errorbar(sizes, means,
                        yerr=[[max(0, mean - lo * 100) for mean, (lo, hi) in zip(means, bounds)],
                              [max(0, hi * 100 - mean) for mean, (lo, hi) in zip(means, bounds)]],
                        fmt='o-', capsize=3, label=mode)
        cohort = 'exploratory eight-agent' if suffix else 'primary'
        status = 'partial' if len(trees) != expected else 'complete'
        ax.set(xticks=list(sizes), ylim=(-3, 103), xlabel='Search agents', ylabel='Verified success (%)',
               title=f's3-maze {cohort}: {status}, n={len(trees)}/{expected} matched mazes')
        if trees:
            ax.legend()
        else:
            ax.text(.5, .5, 'No complete matched maze yet; missing conditions are not losses',
                    ha='center', va='center', transform=ax.transAxes, wrap=True, fontsize=9)
        ax.grid(alpha=.25)
        fig.tight_layout()
        for ext in ('png', 'svg'):
            fig.savefig(root / f'success{suffix}.{ext}', dpi=180)
        plt.close(fig)


def main(root):
    rows, selected = [], {}
    protocol_path = root / 'protocol.json'
    protocol = json.loads(protocol_path.read_text()) if protocol_path.exists() else None
    study_path = root / 'study.json'
    definition = json.loads(study_path.read_text())['definition'] if study_path.exists() else None
    allowed = set()
    if definition:
        allowed = {(t, m, n) for t in definition['trees'] for m, n in definition['conditions']}
        allowed |= {(t, m, n) for t in definition['extension']['trees']
                    for m, n in definition['extension']['conditions']}
    windows = set()
    for path in sorted(root.glob('*/attempt.json')):
        row = json.loads(path.read_text())
        if row['tree'] == 'maze-t32':
            continue
        if definition and (row['tree'], row['mode'], row['agents']) not in allowed:
            raise ValueError(f'Attempt outside frozen study: {path}')
        window = row.get('search_seconds', 360)
        windows.add(window)
        if len(windows) > 1 or (protocol and window != protocol['search_seconds']):
            raise ValueError('Mixed search windows: score each frozen protocol root separately')
        row['score'] = int(row['outcome'] == 'win') if finished(row) else None
        if definition and not row.get('bundle'):
            row['score'] = None
        if row.get('bundle'):
            evidence = analyze(row['bundle'], row.get('search_started_at'), window,
                               row.get('lifecycle'))
            row['execution_reliability'] = evidence['execution_reliability']
            if row['score'] == 1 and not evidence['winners']:
                raise ValueError(f'Win receipt has no verified in-window winner: {path}')
            if definition and (len(evidence['agents']) != row['agents'] or evidence['early_moves']
                               or not all(a['evidence'] for a in evidence['agents'])):
                row['score'] = None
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
        row['board_posts'] = (len(board.read_text().splitlines()) if board.exists() else
                              None if definition and row['mode'] == 'cooperative' else 0)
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
    if definition:
        summary = study_summary(definition, selected, rows, protocol)
    (root / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    fields = sorted(set().union(*(r.keys() for r in rows))) if rows else ['tree', 'outcome']
    with (root / 'scores.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, indent=2))
    if definition:
        plot_study(root, definition, selected, summary)
        return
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
