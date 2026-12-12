"""Read and validate the text records written by the pyoomph sheet drivers.

The drivers write one interface snapshot per call of ``Problem.output()``:
``domain__top/domain__top_<index>.txt``. In pyoomph 0.2.2 the first line of
each snapshot is a ``#`` header of tab-separated field names followed by a
``@time=<t>`` token, which is the physical (nondimensional) time of that
output. ``domain.pvd`` records the same index-to-time map for the bulk VTU
files. ``minimum.txt`` has no snapshot index column and is not read here.

Snapshot times are not uniform. ``fullModel_03.py`` steps by
``min(2*h_min, maxstep)`` and writes an extra output at the stopping time,
so two consecutive indices can carry the same time. ``fullModel.py`` and
``fullModel_02.py`` write an output after every adaptive step and again
after each target time. The plotting scripts therefore take times from
:func:`resolve_snapshot_times` rather than from the snapshot index.

Only the Python standard library is used, so the checks run without pyoomph.
"""

from __future__ import annotations

import ctypes
import errno
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

SNAPSHOT_RE = re.compile(r"^domain__top_(\d+)\.txt$")
PVD_FILE_RE = re.compile(r"(?:domain/)?domain_(\d+)\.vtu")
TIME_RTOL = 1e-12
TIME_ATOL = 1e-15


class RecordError(ValueError):
    """A record that cannot be read under the documented schema."""


def times_equal(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=TIME_RTOL, abs_tol=TIME_ATOL)


def parse_snapshot_header(line: str) -> tuple[list[str], float | None]:
    """Return (field names, recorded time or None) from a snapshot header line."""
    if not line.startswith("#"):
        raise RecordError("snapshot header must start with '#'")
    tokens = [t.strip() for t in line[1:].rstrip("\n").split("\t")]
    tokens = [t for t in tokens if t]
    fields: list[str] = []
    time: float | None = None
    seen_at = False
    seen_time = False
    for tok in tokens:
        if tok.startswith("@"):
            seen_at = True
            if tok.startswith("@time="):
                if seen_time:
                    raise RecordError("duplicate @time in snapshot header")
                seen_time = True
                time = _finite_or_none(tok[len("@time="):])
            continue
        if seen_at:
            continue  # parameter entries such as name=value after the @ marker
        fields.append(tok)
    if len(set(fields)) != len(fields):
        raise RecordError(f"duplicate field names in header: {fields}")
    return fields, time


def _finite_or_none(text: str) -> float | None:
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def read_header(path: str) -> tuple[list[str], float | None]:
    try:
        with open(path, "rb") as fh:
            return parse_snapshot_header(fh.readline().decode("utf-8"))
    except UnicodeError as exc:
        raise RecordError(f"{path}: invalid UTF-8 in snapshot header") from exc


def list_snapshots(directory: str) -> dict[int, str]:
    """Map snapshot index to path; refuse two files with the same index."""
    out: dict[int, str] = {}
    for name in sorted(os.listdir(directory)):
        m = SNAPSHOT_RE.match(name)
        if not m:
            continue
        idx = int(m.group(1))
        if idx in out:
            raise RecordError(f"duplicate snapshot index {idx}: {out[idx]} and {name}")
        out[idx] = os.path.join(directory, name)
    return out


def read_pvd_times(path: str) -> dict[int, float]:
    """Index-to-time map from a pyoomph ``domain.pvd`` collection."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, UnicodeError) as exc:
        raise RecordError(f"{path}: unreadable VTK collection: {exc}") from exc
    out: dict[int, float] = {}
    for ds in root.iter("DataSet"):
        fname = ds.get("file", "")
        m = PVD_FILE_RE.fullmatch(fname)
        if not m:
            raise RecordError(f"{path}: unexpected DataSet file '{fname}'")
        idx = int(m.group(1))
        t = _finite_or_none(ds.get("timestep", ""))
        if t is None:
            raise RecordError(f"{path}: non-numeric timestep for index {idx}")
        if idx in out:
            raise RecordError(f"{path}: duplicate DataSet index {idx}")
        out[idx] = t
    return out


@dataclass
class TimeRow:
    index: int
    path: str | None
    time: float | None
    pvd_time: float | None
    status: list[str] = field(default_factory=list)


def build_time_table(top_dir: str, pvd_path: str | None = None) -> list[TimeRow]:
    """One row per observed index, plus the first missing index of each gap.

    Status flags (several may apply):
    ``missing_snapshot`` the index has no snapshot file (an honest gap);
    ``time_unavailable`` neither the header nor the PVD gives a time;
    ``time_from_pvd`` the header has no time, the PVD time is used;
    ``pvd_mismatch`` header and PVD times disagree (the header time is kept);
    ``pvd_missing_index`` a PVD file was given but lacks this index;
    ``duplicate_time`` same time as the previous index;
    ``time_decreasing`` earlier than the previous available time or, for
    snapshots, earlier than the previous saved snapshot.
    """
    snaps = list_snapshots(top_dir)
    pvd = read_pvd_times(pvd_path) if pvd_path else {}
    indices = []
    expected = 0
    for index in sorted(snaps.keys() | pvd.keys()):
        if index > expected:
            indices.append(expected)
        indices.append(index)
        expected = index + 1
    rows: list[TimeRow] = []
    prev_t: float | None = None
    prev_snapshot_t: float | None = None
    for idx in indices:
        path = snaps.get(idx)
        header_t = None
        if path is not None:
            _, header_t = read_header(path)
        row = TimeRow(idx, path, header_t, pvd.get(idx))
        if path is None:
            row.status.append("missing_snapshot")
        if pvd_path and idx not in pvd:
            row.status.append("pvd_missing_index")
        if row.time is not None and row.pvd_time is not None and not times_equal(row.time, row.pvd_time):
            row.status.append("pvd_mismatch")
        if row.time is None and row.pvd_time is not None:
            row.time = row.pvd_time
            row.status.append("time_from_pvd")
        if row.time is None:
            row.status.append("time_unavailable")
        else:
            if prev_t is not None and times_equal(row.time, prev_t):
                row.status.append("duplicate_time")
            # A PVD-only row can mask a decrease between two saved snapshots.
            previous = (prev_t, prev_snapshot_t) if path is not None else (prev_t,)
            if any(t is not None and row.time < t and not times_equal(row.time, t) for t in previous):
                row.status.append("time_decreasing")
            prev_t = row.time
            if path is not None:
                prev_snapshot_t = row.time
        rows.append(row)
    return rows


CONTRADICTORY = ("time_unavailable", "pvd_mismatch", "pvd_missing_index", "time_decreasing")


def resolve_snapshot_times(top_dir: str, pvd_path: str | None = None) -> list[tuple[int, str, float]]:
    """Return (index, path, recorded time) for every snapshot file, in index order.

    Raise :class:`RecordError` if any snapshot file has no recoverable time,
    disagrees with ``domain.pvd`` or is earlier than its predecessor. Equal
    times at consecutive indices are accepted (the drivers write them).
    """
    table = build_time_table(top_dir, pvd_path)
    bad = [f"index {r.index}: {', '.join(s for s in r.status if s in CONTRADICTORY)}"
           for r in table if r.path is not None and any(s in CONTRADICTORY for s in r.status)]
    if bad:
        raise RecordError("snapshot times unavailable or contradictory: " + "; ".join(bad))
    out = [(r.index, r.path, r.time) for r in table if r.path is not None]
    if not out:
        raise RecordError(f"no domain__top snapshots in {top_dir}")
    return out


def require_fields(paths: list[str], expected: dict[int, str]) -> None:
    """Check that each snapshot header has the named field at each column position."""
    for path in paths:
        fields, _ = read_header(path)
        for col, name in expected.items():
            found = fields[col] if col < len(fields) else None
            if found != name:
                raise RecordError(f"{path}: column {col} is {found!r}, expected {name!r}")


def load_snapshot(path):
    """Read numeric rows and check the entire width against the file header."""
    import numpy as np

    fields, _ = read_header(path)
    data = np.loadtxt(path, ndmin=2)
    if not len(data) or data.shape[1] != len(fields):
        raise RecordError(f"{path}: expected nonempty rows with {len(fields)} columns")
    return data


def _publish_plots(staging: Path, target: Path) -> None:
    """Atomically publish a directory without replacing even an empty target."""
    if os.name == "nt":
        os.rename(staging, target)  # Windows refuses an existing destination.
        return
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(staging), os.fsencode(target)
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        rename = libc.renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        result = rename(src, dst, 0x04)  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        rename = libc.renameat2
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
                           ctypes.c_uint)
        at_fdcwd = -100
        result = rename(at_fdcwd, src, at_fdcwd, dst, 1)  # RENAME_NOREPLACE
    else:
        raise RecordError("atomic no-replace directory rename is unavailable")
    if result != 0:
        code = ctypes.get_errno()
        if code in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
            raise RecordError(f"{target.parent}: filesystem or kernel lacks atomic no-replace "
                              "rename support; copy the run to a supported filesystem")
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            raise FileExistsError(code, os.strerror(code), os.fspath(target))
        raise OSError(code, os.strerror(code), os.fspath(target))


@contextmanager
def plot_output(directory):
    """Expose a complete set of plots only after every snapshot renders."""
    target = Path(directory)
    if os.path.lexists(target):
        raise RecordError(f"{target} exists; refusing to overwrite earlier output")
    with TemporaryDirectory(dir=target.parent, prefix=f".{target.name}-") as tmp:
        # Probe the destination filesystem before rendering a potentially long run.
        probe = Path(tmp) / "probe"
        probe.mkdir()
        staging = Path(tmp) / "plots"
        _publish_plots(probe, staging)
        yield staging
        try:
            _publish_plots(staging, target)
        except FileExistsError as exc:
            raise RecordError(f"{target} exists; refusing to overwrite earlier output") from exc
