"""Optional plot: py -m pip install matplotlib; py plot_results.py."""
import csv
from pathlib import Path


def main():
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        raise SystemExit('Optional chart dependency missing. Run: py -m pip install matplotlib')
    root = Path(__file__).resolve().parent / 'results'
    with (root / 'benchmark_results.csv').open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    fig, ax = plt.subplots(figsize=(8, 5))
    for operation in ['linear_isbn_last_hit', 'indexed_isbn_hit', 'linear_isbn_miss', 'indexed_isbn_miss']:
        series = [r for r in rows if r['operation'] == operation]
        ax.plot([int(r['n']) for r in series], [float(r['median_ns']) / 1000 for r in series], marker='o', label={"linear_isbn_last_hit":"Scan · last book", "indexed_isbn_hit":"Index · book found", "linear_isbn_miss":"Scan · missing book", "indexed_isbn_miss":"Index · missing book"}[operation])
    ax.set(xscale='log', yscale='log', xlabel='Number of books (log scale)',
           ylabel='Median time per lookup, microseconds (log scale)', title='ISBN search: linear scan and dictionary index')
    ax.grid(True, alpha=0.2); ax.legend(); fig.tight_layout()
    fig.savefig(root / 'search_performance.png', dpi=180)
    plt.close(fig)


if __name__ == '__main__':
    main()
