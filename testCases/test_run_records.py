"""Synthetic checks of snapshot-time recovery and record validation."""

import errno
import importlib.util
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from run_records import (RecordError, build_time_table, list_snapshots, parse_snapshot_header,
                         plot_output, require_fields, resolve_snapshot_times, times_equal)

FIELDS = ["coordinate_x", "coordinate_y", "velocity_x", "velocity_y", "c", "pressure",
          "proj_n_x", "proj_n_y", "normal_x", "normal_y", "CapillaryStress", "MarangoniStress"]


def header(time=None, fields=FIELDS):
    # pyoomph 0.2.2 writes "# <fields joined by tabs>\t@time=<t>"
    h = "# " + "\t".join(fields)
    if time is not None:
        h += "\t@time=" + repr(time)
    return h + "\n"


def write_snapshot(top, index, time, rows=None, name=None):
    rows = rows if rows is not None else [
        [0.0, 0.9, 0.0, -1e-3, 0.99, 0.0, 0.0, 1.0, 0.0, 1.0, float("nan"), -0.08],
        [0.1, 0.9, 3e-3, -1e-3, 0.5, 0.0, 0.0, 1.0, 0.0, 1.0, -1e-6, -0.08],
        [float("nan")] * len(FIELDS),
        [0.2, 0.9, 1e-3, -1e-3, 0.005, 0.0, 0.0, 1.0, 0.0, 1.0, -1e-6, -0.01],
    ]
    path = os.path.join(top, name or f"domain__top_{index:06d}.txt")
    with open(path, "w") as fh:
        fh.write(header(time))
        for r in rows:
            fh.write("\t".join(repr(v) for v in r) + "\n")
    return path


def write_pvd(path, entries):
    with open(path, "w") as fh:
        fh.write('<VTKFile type="Collection" version="0.1">\n\t<Collection>\n')
        for idx, t in entries:
            fh.write(f'\t\t<DataSet timestep="{t}" part="0" file="domain/domain_{idx:06d}.vtu">\n\t\t\t</DataSet>\n')
        fh.write("\t</Collection>\n</VTKFile>\n")


def synthetic_03_times(h0=1.0, n=8, rate=0.12, maxstep=2.0, dt_factor=2.0):
    """Mimic fullModel_03 stepping, dt = min(dt_factor*h_min, maxstep), with a made-up h(t)."""
    t, h, times = 0.0, h0, []
    for _ in range(n):
        t += min(dt_factor * h, maxstep)
        h *= math.exp(-rate * t)
        times.append(t)
    times.append(times[-1])  # extra output at the stopping time
    return times


class TempRun(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run = self._tmp.name
        self.top = os.path.join(self.run, "domain__top")
        os.mkdir(self.top)

    def tearDown(self):
        self._tmp.cleanup()


class HeaderTests(unittest.TestCase):
    def test_tab_terminated_time(self):
        fields, t = parse_snapshot_header("# a\tb\t@time=0.001\n")
        self.assertEqual(fields, ["a", "b"])
        self.assertEqual(t, 0.001)

    def test_missing_time_and_parameters(self):
        self.assertEqual(parse_snapshot_header("# a\tb\n"), (["a", "b"], None))
        self.assertEqual(parse_snapshot_header("# a\t@\tMa=0.2\n"), (["a"], None))
        self.assertEqual(parse_snapshot_header("# a\t@time=2.5\tMa=0.2\n"), (["a"], 2.5))

    def test_nonfinite_or_garbled_time_is_unavailable(self):
        self.assertIsNone(parse_snapshot_header("# a\t@time=nan\n")[1])
        self.assertIsNone(parse_snapshot_header("# a\t@time=abc\n")[1])

    def test_bad_header(self):
        with self.assertRaises(RecordError):
            parse_snapshot_header("a\tb\n")
        with self.assertRaises(RecordError):
            parse_snapshot_header("# a\ta\n")


class TimeTableTests(TempRun):
    def test_nonuniform_cadence_uses_recorded_time(self):
        times = synthetic_03_times()
        for i, t in enumerate(times):
            write_snapshot(self.top, i, t)
        table = build_time_table(self.top)
        self.assertEqual([r.time for r in table], times)
        steps = [b - a for a, b in zip(times, times[1:-1])]
        self.assertGreater(max(steps) - min(steps), 0.5)  # genuinely nonuniform
        self.assertTrue(any(not times_equal(r.time, 2.0 * r.index) for r in table))  # old 2*i label
        self.assertEqual(table[-1].status, ["duplicate_time"])
        self.assertTrue(all(r.status == [] for r in table[:-1]))

    def test_gap_is_reported_not_filled(self):
        write_snapshot(self.top, 0, 1.0)
        write_snapshot(self.top, 2, 3.0)
        table = build_time_table(self.top)
        self.assertEqual(len(table), 3)
        self.assertIsNone(table[1].time)
        self.assertEqual(table[1].status, ["missing_snapshot", "time_unavailable"])

    def test_pvd_fallback_and_mismatch(self):
        write_snapshot(self.top, 0, None)
        write_snapshot(self.top, 1, 0.5)
        write_snapshot(self.top, 2, 0.75)
        pvd = os.path.join(self.run, "domain.pvd")
        write_pvd(pvd, [(0, 0.25), (1, 0.5), (2, 0.8), (3, 1.0)])
        table = build_time_table(self.top, pvd)
        self.assertEqual(table[0].time, 0.25)
        self.assertIn("time_from_pvd", table[0].status)
        self.assertEqual(table[2].time, 0.75)
        self.assertIn("pvd_mismatch", table[2].status)
        self.assertEqual(table[3].status, ["missing_snapshot", "time_from_pvd"])
        self.assertEqual(table[3].time, 1.0)

    def test_pvd_missing_index_and_decreasing_time(self):
        write_snapshot(self.top, 0, 2.0)
        write_snapshot(self.top, 1, 1.0)
        pvd = os.path.join(self.run, "domain.pvd")
        write_pvd(pvd, [(0, 2.0)])
        table = build_time_table(self.top, pvd)
        self.assertIn("pvd_missing_index", table[1].status)
        self.assertIn("time_decreasing", table[1].status)

    def test_duplicate_index_files_refused(self):
        write_snapshot(self.top, 1, 1.0)
        write_snapshot(self.top, 1, 1.0, name="domain__top_1.txt")
        with self.assertRaises(RecordError):
            list_snapshots(self.top)

    def test_duplicate_pvd_index_refused(self):
        write_snapshot(self.top, 0, 1.0)
        pvd = os.path.join(self.run, "domain.pvd")
        write_pvd(pvd, [(0, 1.0), (0, 1.0)])
        with self.assertRaises(RecordError):
            build_time_table(self.top, pvd)

class ResolverTests(TempRun):
    def test_resolves_nonuniform_and_duplicate_final_time(self):
        times = synthetic_03_times(n=5)
        for i, t in enumerate(times):
            write_snapshot(self.top, i, t)
        got = resolve_snapshot_times(self.top)
        self.assertEqual([t for _, _, t in got], times)
        self.assertEqual([i for i, _, _ in got], list(range(len(times))))

    def test_gap_is_skipped_not_invented(self):
        write_snapshot(self.top, 0, 1.0)
        write_snapshot(self.top, 2, 3.0)
        self.assertEqual([(i, t) for i, _, t in resolve_snapshot_times(self.top)], [(0, 1.0), (2, 3.0)])

    def test_pvd_only_row_cannot_hide_backwards_time(self):
        write_snapshot(self.top, 0, 2.0)
        write_snapshot(self.top, 2, 1.5)
        pvd = os.path.join(self.run, "domain.pvd")
        write_pvd(pvd, [(0, 2.0), (1, 1.0), (2, 1.5)])
        self.assertIn("time_decreasing", build_time_table(self.top, pvd)[2].status)
        with self.assertRaisesRegex(RecordError, "index 2: time_decreasing"):
            resolve_snapshot_times(self.top, pvd)

    def test_publishes_complete_directory(self):
        target = os.path.join(self.top, "ur")
        with plot_output(target) as staging:
            (staging / "table.txt").write_text("complete")
            self.assertFalse(os.path.lexists(target))
        self.assertEqual(os.listdir(self.top), ["ur"])
        with open(os.path.join(target, "table.txt")) as fh:
            self.assertEqual(fh.read(), "complete")

    @unittest.skipUnless(os.name == "posix", "POSIX rename flags")
    def test_unsupported_exclusive_rename_stops_before_rendering(self):
        for system, code in (("linux", errno.EINVAL), ("darwin", errno.ENOTSUP),
                             ("linux", errno.ENOSYS)):
            with self.subTest(system=system, code=code), \
                    mock.patch("run_records.sys.platform", system), \
                    mock.patch("run_records.ctypes.CDLL") as libc, \
                    mock.patch("run_records.ctypes.get_errno", return_value=code):
                libc.return_value.renameat2.return_value = -1
                libc.return_value.renamex_np.return_value = -1
                with self.assertRaisesRegex(RecordError, "filesystem.*no-replace"):
                    with plot_output(os.path.join(self.top, "ur")):
                        self.fail("rendering must not start on an unsupported filesystem")
                self.assertEqual(os.listdir(self.top), [])

    def test_publication_preserves_racing_empty_directory(self):
        target = os.path.join(self.top, "ur")
        # Simulate an existence check made before the other writer's mkdir.
        with mock.patch("os.path.lexists", return_value=False):
            with self.assertRaisesRegex(RecordError, "refusing to overwrite"):
                with plot_output(target) as staging:
                    (staging / "table.txt").write_text("complete")
                    os.mkdir(target)
                    inode = os.stat(target).st_ino
        self.assertEqual(os.stat(target).st_ino, inode)
        self.assertEqual(os.listdir(target), [])
        self.assertEqual(os.listdir(self.top), ["ur"])

    def test_refuses_unavailable_contradictory_or_empty(self):
        write_snapshot(self.top, 0, 1.0)
        write_snapshot(self.top, 1, None)
        with self.assertRaisesRegex(RecordError, "index 1: time_unavailable"):
            resolve_snapshot_times(self.top)
        pvd = os.path.join(self.run, "domain.pvd")
        write_pvd(pvd, [(0, 1.5), (1, 2.0)])
        with self.assertRaisesRegex(RecordError, "index 0: pvd_mismatch"):
            resolve_snapshot_times(self.top, pvd)
        empty = os.path.join(self.run, "empty")
        os.mkdir(empty)
        with self.assertRaises(RecordError):
            resolve_snapshot_times(empty)

    def test_snapshot_outside_present_collection_is_refused(self):
        write_snapshot(self.top, 0, 1.0)
        write_snapshot(self.top, 20000000, 2.0)
        pvd = os.path.join(self.run, "domain.pvd")
        write_pvd(pvd, [(0, 1.0)])
        with self.assertRaisesRegex(RecordError, "pvd_missing_index"):
            resolve_snapshot_times(self.top, pvd)

    def test_corrupt_collection_or_header_is_refused(self):
        path = write_snapshot(self.top, 0, 1.0)
        pvd = os.path.join(self.run, "domain.pvd")
        with open(pvd, "w") as f:
            f.write("<VTKFile")
        with self.assertRaisesRegex(RecordError, "unreadable VTK collection"):
            resolve_snapshot_times(self.top, pvd)
        with open(path, "wb") as f:
            f.write(bytes([35, 255]))
        with self.assertRaisesRegex(RecordError, "invalid UTF-8"):
            resolve_snapshot_times(self.top)

    def test_require_fields(self):
        path = write_snapshot(self.top, 0, 1.0)
        require_fields([path], {0: "coordinate_x", 4: "c", 11: "MarangoniStress"})
        with self.assertRaisesRegex(RecordError, "column 4"):
            require_fields([path], {4: "velocity_x"})
        with self.assertRaisesRegex(RecordError, "column 40"):
            require_fields([path], {40: "c"})


SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "postProcessScripts")
LEGACY = {"conc-x_01.py": "conc", "ur-x_01.py": "ur", "stress-x_01.py": "stress"}


@unittest.skipUnless(importlib.util.find_spec("matplotlib") and importlib.util.find_spec("numpy"),
                     "legacy plotting scripts need numpy and matplotlib")
class LegacyScriptTests(TempRun):
    def run_script(self, name):
        env = dict(os.environ, MPLBACKEND="Agg", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, name)], cwd=self.run, env=env,
                              capture_output=True, text=True, timeout=300)

    def test_refusals_write_nothing(self):
        write_snapshot(self.top, 0, 1.0)
        write_snapshot(self.top, 1, None)
        for name, sub in LEGACY.items():
            r = self.run_script(name)
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn("time_unavailable", r.stderr, name)
            self.assertFalse(os.path.exists(os.path.join(self.top, sub)), name)

    @unittest.skipUnless(shutil.which("latex"), "plots require LaTeX")
    def test_partial_replay_can_be_retried(self):
        write_snapshot(self.top, 0, 1.0)
        write_snapshot(self.top, 1, 1.5, rows=[[0, 1, 0]])
        for name, sub in LEGACY.items():
            result = self.run_script(name)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("columns", result.stderr)
            self.assertFalse(os.path.lexists(os.path.join(self.top, sub)))
        write_snapshot(self.top, 1, 1.5)
        for name in LEGACY:
            result = self.run_script(name)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_output_left_untouched(self):
        write_snapshot(self.top, 0, 1.0)
        for name, sub in LEGACY.items():
            os.mkdir(os.path.join(self.top, sub))
            marker = os.path.join(self.top, sub, "keep.txt")
            with open(marker, "w") as fh:
                fh.write("earlier")
            r = self.run_script(name)
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn("refusing to overwrite", r.stderr, name)
            self.assertEqual(os.listdir(os.path.join(self.top, sub)), ["keep.txt"], name)

    @unittest.skipUnless(shutil.which("latex"), "plots use text.usetex and need LaTeX")
    def test_recorded_times_written(self):
        times = [2.0, 3.5, 4.25, 4.25]
        for i, t in enumerate(times):
            write_snapshot(self.top, i, t)
        for name in LEGACY:
            r = self.run_script(name)
            self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.top, "conc", "critical_x.txt")) as fh:
            rows = [line.split() for line in fh.read().splitlines()]
        self.assertEqual([float(r[0]) for r in rows], times)
        self.assertEqual({r[1] for r in rows}, {"0.2"})
        with open(os.path.join(self.top, "ur", "ur_uz_x0.txt")) as fh:
            rows = [line.split(", ") for line in fh.read().splitlines()]
        self.assertEqual([float(r[0]) for r in rows], times)
        self.assertEqual({(r[1], r[2]) for r in rows}, {("-0.001", "0.0")})
        self.assertEqual(len(os.listdir(os.path.join(self.top, "stress"))), len(times))
        r = self.run_script("conc-x_01.py")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
