"""Score operator answers via legion.results; render an honest paired comparison."""
import argparse
import csv
import json
import random
from pathlib import Path

from evidence import completed

from legion import results


def main(root):
    rows = []
    selected = {}
    for path in sorted(root.glob('*/attempt.json')):
        row = json.loads(path.read_text())
        if row.get('bundle'):
            run = results.load(row['bundle'])
            operator = next((a for a in run.agents if a.name == 'agent-001'), None)
            row['score'] = (operator.reward if run.outcome.completed and operator and completed(row) else None)
        else:
            row['score'] = None
        rows.append(row)
        if row['score'] is not None:
            selected[(row['problem'], row['agents'])] = row
    with (root / 'scores.csv').open('w', newline='') as stream:
        fields = ['problem', 'agents', 'workers', 'attempt', 'outcome', 'score', 'duration_s',
                  'bundle']
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    paired = sorted({p for p, _ in selected if all((p, n) in selected for n in (1, 2, 4))})
    summary = {'paired_problems': paired, 'attempts': len(rows), 'sizes': {}}
    rng = random.Random(113026)
    samples = [rng.choices(paired, k=len(paired)) for _ in range(10000)] if paired else []
    for n in (1, 2, 4):
        values = [selected[p, n]['score'] for p in paired]
        boot = sorted(sum(selected[p, n]['score'] for p in sample) / len(sample)
                      for sample in samples)
        summary['sizes'][n] = {
            'completed': sum(size == n for _, size in selected),
            'paired_mean': sum(values) / len(values) if values else None,
            'bootstrap_95': [boot[249], boot[9749]] if boot else None,
        }
    (root / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    if not paired:
        print('No complete paired problems; wrote scores.csv and summary.json; no curve.')
        return
    # Plotting is an optional experiment dependency, not a Legion runtime dependency.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 4))
    means = [summary['sizes'][n]['paired_mean'] * 100 for n in (1, 2, 4)]
    low = [summary['sizes'][n]['bootstrap_95'][0] * 100 for n in (1, 2, 4)]
    high = [summary['sizes'][n]['bootstrap_95'][1] * 100 for n in (1, 2, 4)]
    ax.plot([1, 2, 4], means, 'o-', label='Operator final answer')
    # Draw intervals directly: bootstrap intervals need not bracket the observed estimate.
    ax.vlines([1, 2, 4], low, high, alpha=.5)
    ax.set(xticks=[1, 2, 4], xticklabels=['1\n0 workers', '2\n1 worker', '4\n3 workers'],
           ylim=(-2, 102), xlabel='Total agents (one fixed operator)',
           ylabel='Exact-answer accuracy (%)',
           title=f'SmallMath local pilot: {len(paired)} paired problems')
    ax.grid(axis='y', alpha=.25)
    fig.text(.5, .01, 'More agents receive more compute; small sample, bootstrap intervals.',
             ha='center', fontsize=8)
    fig.tight_layout(rect=(0, .05, 1, 1))
    for extension in ('png', 'svg'):
        fig.savefig(root / f'accuracy.{extension}', dpi=180)
    plt.close(fig)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    main(parser.parse_args().root.resolve())
