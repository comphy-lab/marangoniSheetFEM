#!/usr/bin/env python3
"""Run one of the sheet drivers from a case file into a fresh run directory.

Usage::

    python simulationCases/run_marangoniSheet.py --case simulationCases/marangoniSheet.json \
        --run-dir <new-dir>
    python simulationCases/run_marangoniSheet.py --case ... --run-dir <new-dir> \
        --smoke --smoke-t-max 0.004 --smoke-maxstep 0.001

The case is validated and ``<run-dir>`` is created (it must not exist and must
lie outside this repository) before anything else. ``run-manifest.json`` is
then created exclusively; ``run-complete.json`` is created when the driver
returns.

Production mode runs the unmodified driver as a subprocess with ``<run-dir>``
as working directory, so pyoomph writes to ``<run-dir>/<driver-stem>/``
exactly as the driver's own ``__main__`` would. Standard output and error go
to ``<run-dir>/run.log``.

Smoke mode (``fullModel_03.py`` only) imports the driver and repeats its
``__main__`` block with two changes, both recorded in the manifest: the end
time ``t_max`` and the step cap ``maxstep``. Output goes to
``<run-dir>/output/``.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import signal
import subprocess
import sys
from contextlib import ExitStack

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASE_SCHEMA = "marangoni-sheet-case-v1"
MANIFEST_SCHEMA = "marangoni-sheet-run-manifest-v1"

# Positional command-line parameters of each driver, in order.
DRIVERS = {
    "fullModel.py": ("Ma", "Pe"),
    "fullModel_02.py": ("Ma", "rh"),
    "fullModel_03.py": ("Oh", "Ma", "Pe", "rh"),
}
# Parameters that the drivers divide by or use as a viscosity or width.
POSITIVE = {"Oh", "Pe", "rh"}

# fullModel_03.py __main__ settings repeated by smoke mode (checked by tests).
SMOKE_DRIVER = "fullModel_03.py"
DTSF_MAX_INCREASE = 1.25
DTSF_MIN_DECREASE = 0.75
EPSILON = 1e-5
DT_FACTOR = 2.0
PRODUCTION_MAXSTEP = 2.0
PRODUCTION_T_MAX = 500


class CaseError(ValueError):
    pass


class RunTerminated(SystemExit):
    def __init__(self, signum):
        super().__init__(128 + signum)
        self.signal_name = signal.Signals(signum).name


def terminate_run(signum, frame):
    # Unwind subprocess.run so it stops and reaps the driver before we record the exit.
    raise RunTerminated(signum)


def load_case(path: str) -> tuple[dict, str]:
    """Validate and hash a single read of the case file."""
    with open(path, "rb") as fh:
        raw = fh.read()
    case = json.loads(raw.decode("utf-8"))
    validate_case(case)
    return case, hashlib.sha256(raw).hexdigest()


def validate_case(case: dict) -> None:
    if not isinstance(case, dict):
        raise CaseError("case must be a JSON object")
    allowed = {"schema", "case_id", "driver", "parameters", "note"}
    unknown = set(case) - allowed
    if unknown:
        raise CaseError(f"unknown case fields: {sorted(unknown)}")
    if case.get("schema") != CASE_SCHEMA:
        raise CaseError(f"schema must be '{CASE_SCHEMA}'")
    if not isinstance(case.get("case_id"), str) or not case["case_id"]:
        raise CaseError("case_id must be a non-empty string")
    driver = case.get("driver")
    if not isinstance(driver, str) or driver not in DRIVERS:
        raise CaseError(f"driver must be one of {sorted(DRIVERS)}")
    params = case.get("parameters")
    if not isinstance(params, dict):
        raise CaseError("parameters must be an object")
    expected = set(DRIVERS[driver])
    if set(params) != expected:
        raise CaseError(f"{driver} takes exactly {list(DRIVERS[driver])}; got {sorted(params)}")
    for name, value in params.items():
        try:
            finite = isinstance(value, (int, float)) and math.isfinite(value)
        except OverflowError:
            finite = False
        if isinstance(value, bool) or not finite:
            raise CaseError(f"parameter {name} must be a finite number")
        if name in POSITIVE and value <= 0:
            raise CaseError(f"parameter {name} must be positive")


def driver_argv(case: dict) -> list[str]:
    return [repr(float(case["parameters"][n])) for n in DRIVERS[case["driver"]]]


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def repo_commit() -> dict:
    try:
        head = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain"],
                               capture_output=True, text=True, check=True).stdout.strip() != ""
        return {"commit": head, "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def package_info(name: str) -> dict:
    """Installed version and, for a VCS install, the source commit only.

    The rest of ``direct_url.json`` (URLs, which may carry credentials, and
    local paths) is deliberately not recorded.
    """
    from importlib import metadata
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return {"version": None, "source_commit": None}
    commit = None
    try:
        direct = json.loads(dist.read_text("direct_url.json") or "{}")
        candidate = direct.get("vcs_info", {}).get("commit_id")
        if isinstance(candidate, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", candidate):
            commit = candidate
    except (ValueError, AttributeError):
        pass
    return {"version": dist.version, "source_commit": commit}


def prepare_run_dir(run_dir: str) -> str:
    run_dir = os.path.abspath(run_dir)
    real_parent = os.path.realpath(os.path.dirname(run_dir))
    target = os.path.join(real_parent, os.path.basename(run_dir))
    repo = os.path.realpath(REPO)
    if os.path.commonpath([target, repo]) == repo:
        raise CaseError(f"run directory must be outside the repository: {target}")
    if not os.path.isdir(real_parent):
        raise CaseError(f"parent directory does not exist: {real_parent}")
    try:
        os.mkdir(target)
    except FileExistsError:
        raise CaseError(f"refusing existing run directory: {target}") from None
    return target


def write_exclusive_json(path: str, data: dict) -> None:
    payload = json.dumps(data, indent=2) + "\n"
    created = None
    try:
        with open(path, "x", encoding="utf-8") as fh:
            created = os.fstat(fh.fileno())
            fh.write(payload)
    except BaseException as exc:
        try:
            if created is not None and os.path.samestat(created, os.lstat(path)):
                os.unlink(path)
        except OSError as cleanup:
            exc.add_note(f"Could not remove incomplete {path}: {cleanup}")
        raise


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def build_manifest(case_path: str, case: dict, case_sha256: str, mode: dict, argv: list[str]) -> dict:
    driver_path = os.path.join(REPO, case["driver"])
    return {
        "schema": MANIFEST_SCHEMA,
        "created_utc": now(),
        "case": {"path": os.path.abspath(case_path), "sha256": case_sha256, "content": case},
        "driver": {"path": case["driver"], "sha256": sha256(driver_path), "argv": argv},
        "runner": {"path": os.path.relpath(os.path.abspath(__file__), REPO),
                   "sha256": sha256(os.path.abspath(__file__))},
        "mode": mode,
        "repository": repo_commit(),
        "python": {"version": platform.python_version(), "implementation": platform.python_implementation()},
        "platform": platform.platform(),
        "packages": {n: package_info(n) for n in ("pyoomph", "gmsh", "numpy", "matplotlib")},
        "thread_env": {k: os.environ.get(k) for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                                                       "VECLIB_MAXIMUM_THREADS")},
        "wrapper_argv": sys.argv,
    }


def run_production(run_dir: str, case: dict) -> dict:
    cmd = [sys.executable, os.path.join(REPO, case["driver"]), *driver_argv(case)]
    with open(os.path.join(run_dir, "run.log"), "x", encoding="utf-8") as log:
        rc = subprocess.run(cmd, cwd=run_dir, stdout=log, stderr=subprocess.STDOUT).returncode
    return {"returncode": rc}


def run_smoke(run_dir: str, case: dict, t_max: float, maxstep: float) -> dict:
    driver_path = os.path.join(REPO, case["driver"])
    sys.argv = [driver_path, *driver_argv(case)]
    spec = importlib.util.spec_from_file_location("marangoni_sheet_driver", driver_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with mod.SheetBreakingProblem() as problem:
        problem.set_output_directory(os.path.join(run_dir, "output"))
        problem.DTSF_max_increase_factor = DTSF_MAX_INCREASE
        problem.DTSF_min_decrease_factor = DTSF_MIN_DECREASE
        problem += mod.MeshFileOutput() @ "domain"
        problem.initialise()
        problem.thickness_dependent_run(epsilon=EPSILON, dt_factor=DT_FACTOR,
                                        maxstep=maxstep, t_max=t_max)
    return {"returncode": 0}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--case", required=True)
    ap.add_argument("--run-dir", required=True, help="new directory outside the repository")
    ap.add_argument("--smoke", action="store_true", help=f"capped in-process run ({SMOKE_DRIVER} only)")
    ap.add_argument("--smoke-t-max", type=float)
    ap.add_argument("--smoke-maxstep", type=float)
    args = ap.parse_args(argv)

    try:
        case, case_sha256 = load_case(args.case)
        if args.smoke:
            if case["driver"] != SMOKE_DRIVER:
                raise CaseError(f"--smoke supports {SMOKE_DRIVER} only")
            for name in ("smoke_t_max", "smoke_maxstep"):
                v = getattr(args, name)
                if v is None or not math.isfinite(v) or v <= 0:
                    raise CaseError(f"--{name.replace('_', '-')} must be a positive number with --smoke")
            mode = {"name": "smoke", "t_max": args.smoke_t_max, "maxstep": args.smoke_maxstep,
                    "unchanged_from_driver_main": {"DTSF_max_increase_factor": DTSF_MAX_INCREASE,
                                                   "DTSF_min_decrease_factor": DTSF_MIN_DECREASE,
                                                   "epsilon": EPSILON, "dt_factor": DT_FACTOR},
                    "driver_main_values": {"t_max": PRODUCTION_T_MAX, "maxstep": PRODUCTION_MAXSTEP},
                    "output_dir": "output"}
        else:
            if args.smoke_t_max is not None or args.smoke_maxstep is not None:
                raise CaseError("--smoke-t-max/--smoke-maxstep require --smoke")
            mode = {"name": "production", "output_dir": os.path.splitext(case["driver"])[0]}
        run_dir = prepare_run_dir(args.run_dir)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    write_exclusive_json(os.path.join(run_dir, "run-manifest.json"),
                         build_manifest(args.case, case, case_sha256, mode, driver_argv(case)))
    started = now()
    completion = os.path.join(run_dir, "run-complete.json")
    try:
        with ExitStack() as restore:
            for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
                if sig is not None and signal.getsignal(sig) == signal.SIG_DFL:
                    previous = signal.signal(sig, terminate_run)
                    restore.callback(signal.signal, sig, previous)
            if args.smoke:
                result = run_smoke(run_dir, case, args.smoke_t_max, args.smoke_maxstep)
            else:
                result = run_production(run_dir, case)
    except BaseException as exc:
        failure = {"started_utc": started, "finished_utc": now(),
                   "returncode": None, "exception": repr(exc)}
        if isinstance(exc, RunTerminated):
            failure["signal"] = exc.signal_name
        try:
            write_exclusive_json(completion, failure)
        except BaseException as write_error:
            exc.add_note(f"Could not write {completion}: {write_error!r}")
        raise
    write_exclusive_json(completion, {"started_utc": started, "finished_utc": now(), **result})
    print(f"run directory: {run_dir}")
    return 0 if result["returncode"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
