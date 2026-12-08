# The Marangoni route to liquid sheet rupture — Code repository

Finite-element models for a freely suspended liquid sheet with a localised
surface-tension deficit.

## Problem

A free liquid sheet of initial half-thickness 1 and length $L_0 = 75$ is
symmetric about its midplane. A concentration field $c$ in the liquid lowers
the surface tension,

$$\sigma = \max(1 - \beta c,\ 0.001),$$

so a localized patch drives a Marangoni flow that thins the sheet. All
quantities are dimensionless. The liquid obeys the incompressible
Navier–Stokes equations with unit density and viscosity $Oh$. The
concentration is advected by the flow and diffuses with diffusivity $1/Pe$.
Initially the sheet is flat and at rest, and

$$c(x, 0) = \exp\!\left(-\frac{x^2}{2 r_h^2}\right).$$

The parameters are $\beta$ (`Ma` in the code), $Pe$, $Oh$ and $r_h$ (`rh`).
The midplane is a symmetry plane and the top boundary is a free surface with
surface tension $\sigma$. At $x = 0$ the horizontal velocity vanishes
(symmetry, or the axis in the axisymmetric driver), and at $x = L_0$ the
horizontal velocity and horizontal mesh displacement vanish.

## Layout

| Path | Content |
|---|---|
| `fullModel.py` | Planar sheet. Command line: `Ma Pe`; $Oh = 0.1$, $r_h = 0.5$. Accepts variable $\beta$ and $Pe$. |
| `fullModel_02.py` | Same model as `fullModel.py` with $r_h$ as input and $Pe = 10^4$. Command line: `Ma rh`. Accepts variable $\beta$ and $r_h$. Stops at a larger thickness (below). |
| `fullModel_03.py` | Axisymmetric sheet ($x$ is the radius) with Gmsh remeshing refined towards the thin region. Command line: `Oh Ma Pe rh`. |
| `simulationCases/` | `run_marangoniSheet.py`, which runs a driver from a JSON case into a new run directory with a manifest; an example case; a README with the case schema. |
| `postProcessScripts/` | Plotting scripts `conc-x_01.py`, `ur-x_01.py` and `stress-x_01.py`, and `run_records.py`, which reads the recorded output times. |
| `testCases/` | Tests for case and record handling; plot integration tests use Matplotlib and LaTeX. |

## Method

The drivers use the finite-element framework pyoomph on a moving
(arbitrary Lagrangian–Eulerian) mesh with remeshing.

- `fullModel.py` and `fullModel_02.py` start from a 1200 × 16 rectangular
  mesh with Laplace mesh smoothing. Time steps are adaptive (temporal error
  0.05, maximum step 2). The runs advance through 40 logarithmically spaced
  target times between $10^{-4}$ and 200, writing an output after every step
  and again at each target. They stop when the minimum half-thickness
  $h_{\min}$ falls below $10^{-5}$ (`fullModel.py`) or $10^{-2}$
  (`fullModel_02.py`).
- `fullModel_03.py` uses hyperelastic mesh smoothing, and the mesh is
  regenerated with element size proportional to the local thickness near the
  interface. Each output interval is capped at $\min(2 h_{\min},2)$ and at the remaining
  time. The solver can take smaller internal time steps. The run stops when $h_{\min} < 10^{-5}$ or $t \ge 500$, and the
  stopping state is written a second time.

Each output appends $t$ and $h_{\min}$ (and the position of the minimum for
`fullModel_03.py`) to `minimum.txt`. It also writes the interface fields to
`domain__top/domain__top_<index>.txt` and the bulk fields to `domain/` with
`domain.pvd`. The first line of each interface file names its columns and
ends with `@time=<t>`, the time of that output.

Output times are not evenly spaced, and two consecutive indices can carry
the same time. The plotting scripts therefore take each snapshot's time from
its header, or from `domain.pvd` when the header has none. Earlier versions
of these scripts labelled snapshot `i` with $t = 2i$, which is not the
recorded time in general.

## Running

### Environment

Install the locked Python 3.12 environment with uv and activate it from the repository root.
The lock specifies the environment for these scripts; the dependency revision of
archived simulation runs must be obtained from their run records.

```bash
uv sync --frozen --python 3.12
source .venv/bin/activate
```

The plotting scripts set `text.usetex`, so they also need a LaTeX
installation.

### Simulations

Each driver can be run directly; it writes to a folder named after itself in
the current directory:

```bash
python fullModel_03.py <Oh> <Ma> <Pe> <rh>
```

To record the run, use the case runner instead. It refuses an existing run
directory or one inside this repository, and it writes `run-manifest.json`
before the driver starts:

```bash
python simulationCases/run_marangoniSheet.py --case simulationCases/marangoniSheet.json \
    --run-dir <new-directory>
```

See `simulationCases/README.md` for the case schema and the short smoke mode.

### Post-processing

Run a plotting script from inside a run's output folder:

```bash
cd <run-dir>/fullModel_03
python <repository>/postProcessScripts/conc-x_01.py
```

`conc-x_01.py`, `ur-x_01.py` and `stress-x_01.py` write to
`domain__top/conc/`, `domain__top/ur/` and `domain__top/stress/`. Each
script stops without writing if its folder already exists, if a snapshot has
no recorded time, if an existing `domain.pvd` omits a snapshot or disagrees
with its header time, if times
decrease, or if the expected columns are not where the script reads them. A complete diagnostic directory appears after all
snapshots have rendered successfully.
`critical_x.txt` and `ur_uz_x0.txt` start each row with the recorded time.

### Tests

```bash
python -m unittest discover -s testCases -t .
```
