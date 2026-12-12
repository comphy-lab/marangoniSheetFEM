import matplotlib.pyplot as plt
import numpy as np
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
out_dir = "domain__top/ur"

# Resolve every recorded time and check the columns before writing anything.
try:
    snapshots = resolve_snapshot_times(data_dir, pvd_path if os.path.isfile(pvd_path) else None)
    require_fields([p for _, p, _ in snapshots], {0: "coordinate_x", 2: "velocity_x", 3: "velocity_y"})
except (RecordError, OSError) as exc:
    sys.exit(f"error: {exc}")

try:
    with plot_output(out_dir) as staging:
        for _index, filepath, t in snapshots:
            data = load_snapshot(filepath)
            x = data[:, 0]
            ur = data[:, 2]
            uz = data[:, 3]
            fig, ax = plt.subplots(figsize=(FigureWidth, FigureWidth), dpi=250)
            ax.plot(x, ur, label=r'$u_r$')
            ax.plot(x, uz, color='orange', label=r'$u_z$')
            ax.set_ylabel(r'$u_r$')
            ax.set_xlabel(r'$x$')
            ax.set_xlim(0,15)
            ax.set_ylim(-0.01,0.014)
            # Extract i from filename
            base = os.path.basename(filepath)
            i = base.split('_')[-1].split('.')[0]
            ax.set_title(f'$t={t:.6g}$', loc='left', fontsize=9)
            fig.tight_layout()
            ax.legend(loc='upper right', frameon=False)
            fig.savefig(staging / f'ur_x_{i}.png')
            plt.close(fig)
            idx = np.where(x < 1e-4)[0]
            if idx.size > 0:
                    idx0 = idx[0]
                    with (staging / 'ur_uz_x0.txt').open('a') as f:
                            f.write(f"{t!r}, {uz[idx0]}, {ur[idx0]}\n")

except (OSError, ValueError, RuntimeError, IndexError) as exc:
    sys.exit(f"error: {exc}")
