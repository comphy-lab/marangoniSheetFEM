import matplotlib.pyplot as plt
import os
import sys

from run_records import RecordError, load_snapshot, plot_output, require_fields, resolve_snapshot_times

FigureWidth = 2.35
Factor = 1.0
# Set global parameters
params = {
        'lines.linewidth': 1.5*Factor,
        'axes.labelsize': int(9*Factor),
        'legend.fontsize': int(9*Factor),
        'xtick.labelsize': int(9*Factor),
        'ytick.labelsize': int(9*Factor),
        'text.usetex': True,
        'font.family': 'serif'}
plt.rcParams.update(params)
plt.rcParams['text.latex.preamble'] = r"\usepackage{amsmath}"


# Directory containing the files
data_dir = "domain__top"
pvd_path = "domain.pvd"
out_dir = "domain__top/conc"
def find_critical_x(data):
    data_sorted = sorted(data, key=lambda pair: pair[0])
    for x, c in data_sorted:
        if c < 0.01:
            return x
    return None

# Resolve every recorded time and check the columns before writing anything.
try:
    snapshots = resolve_snapshot_times(data_dir, pvd_path if os.path.isfile(pvd_path) else None)
    require_fields([p for _, p, _ in snapshots], {0: "coordinate_x", 4: "c"})
except (RecordError, OSError) as exc:
    sys.exit(f"error: {exc}")

try:
    with plot_output(out_dir) as staging:
        with (staging / 'critical_x.txt').open('x') as fcrit:
            for _index, filepath, t in snapshots:
                data = load_snapshot(filepath)
                x = data[:, 0]
                c = data[:, 4]
                fig, ax = plt.subplots(figsize=(FigureWidth, FigureWidth), dpi=250)
                ax.plot(x, c)
                ax.set_ylabel(r'c')
                ax.set_xlabel(r'$x$')
                plt.tight_layout()
                ax.set_xlim(0,15)
                ax.set_ylim(0,1)

                x0 = find_critical_x(zip(x, c))
                if x0 is not None:
                    ax.plot(x0, 0, color='red', marker='o', markersize=2)

                # Extract i from filename
                base = os.path.basename(filepath)
                i = base.split('_')[-1].split('.')[0]
                ax.text(0.35, 0.95, f'$t={t:.6g}$', transform=ax.transAxes, verticalalignment='top')

                fcrit.write(f"{t!r} {x0}\n")

                fig.savefig(staging / f'conc_x_{i}.png')
                plt.close(fig)
except (OSError, ValueError, RuntimeError, IndexError) as exc:
    sys.exit(f"error: {exc}")
