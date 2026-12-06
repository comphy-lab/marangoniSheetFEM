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

os.makedirs("domain__top/conc", exist_ok=True)

def find_critical_x(data):
    data_sorted = sorted(data, key=lambda pair: pair[0])
    for x, c in data_sorted:
        if c < 0.01:
            return x
    return None 

for filepath in file_list:
    data = np.loadtxt(filepath)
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
    ax.text(0.35, 0.95, f'$t={int(i)*2}$', transform=ax.transAxes, verticalalignment='top')

    output_path = os.path.join(data_dir, 'conc', f'critical_x.txt')
    with open(output_path, 'a') as f:
        f.write(f"{int(i)*2} {x0}\n")
    
    plt.savefig(f'domain__top/conc/conc_x_{i}.png')
    plt.close(fig)