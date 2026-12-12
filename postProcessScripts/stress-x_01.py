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
out_dir = "domain__top/stress"

# Resolve every recorded time and check the columns before writing anything.
try:
    snapshots = resolve_snapshot_times(data_dir, pvd_path if os.path.isfile(pvd_path) else None)
    require_fields([p for _, p, _ in snapshots], {0: "coordinate_x", 10: "CapillaryStress", 11: "MarangoniStress"})
except (RecordError, OSError) as exc:
    sys.exit(f"error: {exc}")

try:
    with plot_output(out_dir) as staging:
        for _index, filepath, t in snapshots:
            data = load_snapshot(filepath)
            x = data[:, 0]
            cap = data[:, 10]
            marangoni = data[:, 11]
            fig, ax = plt.subplots(figsize=(FigureWidth, FigureWidth), dpi=250)
            ax.plot(x, cap, label="Capillary")
            ax.plot(x, marangoni, label="Marangoni")
            ax.set_ylabel(r'Stress')
            ax.set_xlabel(r'$x$')
            ax.legend(loc='lower right', frameon=False)
            plt.tight_layout()
            ax.set_xlim(0,15)
            # Extract i from filename
            base = os.path.basename(filepath)
            i = base.split('_')[-1].split('.')[0]
            ax.text(0.05, 0.95, f'$t={t:.6g}$', transform=ax.transAxes, verticalalignment='top')
            fig.savefig(staging / f'stress_x_{i}.png')
            plt.close(fig)
except (OSError, ValueError, RuntimeError, IndexError) as exc:
    sys.exit(f"error: {exc}")
