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

os.makedirs("domain__top/ur", exist_ok=True)

out_txt = "domain__top/ur/ur_uz_x0.txt"
if os.path.exists(out_txt):
        os.remove(out_txt)

for filepath in file_list:
        data = np.loadtxt(filepath)
        x = data[:, 0]
        ur = data[:, 2]
        uz = data[:, 3]
        fig, ax = plt.subplots(figsize=(FigureWidth, FigureWidth), dpi=250)
        ax.plot(x, ur, label=r'$u_r$')
        ax.plot(x, uz, color='orange', label=r'$u_z$')
        ax.set_ylabel(r'$u_r$')
        ax.set_xlabel(r'$x$')
        plt.tight_layout()
        ax.set_xlim(0,15)
        ax.set_ylim(-0.01,0.014)
        # Extract i from filename
        base = os.path.basename(filepath)
        i = base.split('_')[-1].split('.')[0]
        t = int(i) * 2
        ax.text(0.35, 0.95, f'$t={int(i)*2}$', transform=ax.transAxes, verticalalignment='top')
        ax.legend(loc='upper right', frameon=False)
        plt.savefig(f'domain__top/ur/ur_x_{i}.png')
        plt.close(fig)
        idx = np.where(x < 1e-4)[0]
        if idx.size > 0:
                idx0 = idx[0]
                base = os.path.basename(filepath)
                with open(out_txt, 'a') as f:
                        f.write(f"{t}, {uz[idx0]}, {ur[idx0]}\n")
                        # print(f"Saved: {t}, {uz[idx0]}, {ur[idx0]} from {filepath}")