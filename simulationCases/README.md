# Simulation cases

`run_marangoniSheet.py` runs one of the drivers at the repository root from a
JSON case file and records the run. `marangoniSheet.json` is an example input
for checking the workflow.

## Case schema (`marangoni-sheet-case-v1`)

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | Must be `marangoni-sheet-case-v1`. |
| `case_id` | string | Non-empty identifier, copied into the run manifest. |
| `driver` | string | `fullModel.py`, `fullModel_02.py` or `fullModel_03.py`. |
| `parameters` | object | Exactly the driver's command-line parameters (below). |
| `note` | string | Optional free text. |

| Driver | Parameters, in command-line order |
|---|---|
| `fullModel.py` | `Ma`, `Pe` |
| `fullModel_02.py` | `Ma`, `rh` |
| `fullModel_03.py` | `Oh`, `Ma`, `Pe`, `rh` |

All parameters must be finite numbers; `Oh`, `Pe` and `rh` must be positive.
Other parameters (domain length, mesh, tolerances, stopping criteria and
output cadence) are fixed in the drivers and are not read from the case.

## Running

```bash
python simulationCases/run_marangoniSheet.py --case simulationCases/marangoniSheet.json \
    --run-dir <new-directory-outside-the-repository>
```

The run directory must not exist. Production mode writes `run-manifest.json` (case and
driver hashes, driver arguments, repository commit and dirty flag, Python and
package versions, thread settings), `run.log`, the pyoomph output folder named
after the driver, and `run-complete.json` (return code and times). Package
provenance is limited to the installed version and, for an install from a
version-control checkout, its commit.

A short check of `fullModel_03.py` runs in-process with only the end time and
the step cap changed; both values are recorded in the manifest:

```bash
OMP_NUM_THREADS=2 python simulationCases/run_marangoniSheet.py \
    --case simulationCases/marangoniSheet.json --run-dir <new-directory> \
    --smoke --smoke-t-max 0.004 --smoke-maxstep 0.001
```

Smoke mode writes the manifest and completion record, places solver output in
`<run-dir>/output/`, and prints its log to the terminal.
