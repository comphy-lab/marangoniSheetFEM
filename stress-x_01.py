import matplotlib.pyplot as plt
import numpy as np
import os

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


fig, ax = plt.subplots(figsize=(FigureWidth,FigureWidth), dpi=250)


import glob

# Directory containing the files
data_dir = "domain__top"
pattern = os.path.join(data_dir, "domain__top_*.txt")
file_list = sorted(glob.glob(pattern))

os.makedirs("domain__top/stress", exist_ok=True)

for filepath in file_list:
    data = np.loadtxt(filepath)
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
    ax.text(0.05, 0.95, f'$t={i*2}$', transform=ax.transAxes, verticalalignment='top')
    plt.savefig(f'domain__top/stress/stress_x_{i}.png')
    plt.close(fig)