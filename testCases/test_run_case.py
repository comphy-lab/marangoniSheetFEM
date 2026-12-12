"""Case validation, run-directory safety and manifests; pyoomph is not needed."""

import ast
import copy
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import run_marangoniSheet as runner

EXAMPLE = os.path.join(runner.REPO, "simulationCases", "marangoniSheet.json")


class CaseTests(unittest.TestCase):
    def setUp(self):
        with open(EXAMPLE) as fh:
            self.case = json.load(fh)

    def test_example_is_valid(self):
        runner.validate_case(self.case)
        self.assertEqual(runner.driver_argv(self.case), ["0.1", "0.2", "10000.0", "0.5"])

    def test_argv_round_trips_exactly(self):
        c = copy.deepcopy(self.case)
        c["parameters"]["Ma"] = 0.1 + 0.2
        self.assertEqual(float(runner.driver_argv(c)[1]), 0.1 + 0.2)

    def test_refusals(self):
        bad = []
        for mutate in (
            lambda c: c.update(schema="other"),
            lambda c: c.update(driver="sheetBreakup_v1.py"),
            lambda c: c.update(extra=1),
            lambda c: c.update(case_id=""),
            lambda c: c["parameters"].pop("rh"),
            lambda c: c["parameters"].update(L0=75),
            lambda c: c["parameters"].update(Ma=True),
            lambda c: c["parameters"].update(Ma="0.2"),
            lambda c: c["parameters"].update(Ma=float("inf")),
            lambda c: c["parameters"].update(Pe=0),
            lambda c: c["parameters"].update(rh=-0.5),
            lambda c: c["parameters"].update(Oh=0),
        ):
            c = copy.deepcopy(self.case)
            mutate(c)
            with self.assertRaises(runner.CaseError):
                runner.validate_case(c)
                bad.append(c)
        self.assertEqual(bad, [])

    def test_parameter_sets_per_driver(self):
        runner.validate_case({"schema": runner.CASE_SCHEMA, "case_id": "a", "driver": "fullModel.py",
                              "parameters": {"Ma": 0.5, "Pe": 100}})
        runner.validate_case({"schema": runner.CASE_SCHEMA, "case_id": "b", "driver": "fullModel_02.py",
                              "parameters": {"Ma": 0.5, "rh": 1}})


class DriverSourceTests(unittest.TestCase):
    """The parameter order and smoke settings must match the unmodified drivers."""

    def read(self, name):
        with open(os.path.join(runner.REPO, name)) as fh:
            return fh.read()

    def test_positional_parameter_order(self):
        for driver, names in runner.DRIVERS.items():
            src = self.read(driver)
            found = re.findall(r"self\.(\w+)\s*=\s*float\(sys\.argv\[(\d)\]\)", src)
            self.assertEqual([n for n, _ in sorted(found, key=lambda p: int(p[1]))], list(names), driver)

    def test_smoke_repeats_main_except_cap(self):
        tree = ast.parse(self.read(runner.SMOKE_DRIVER))
        main = [n for n in tree.body if isinstance(n, ast.If)
                and ast.unparse(n.test) == "__name__ == '__main__'"]
        self.assertEqual(len(main), 1)
        assigns, calls = {}, {}
        for node in ast.walk(main[0]):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Attribute):
                assigns[node.targets[0].attr] = ast.literal_eval(node.value)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                calls[node.func.attr] = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
        self.assertEqual(assigns, {"DTSF_max_increase_factor": runner.DTSF_MAX_INCREASE,
                                   "DTSF_min_decrease_factor": runner.DTSF_MIN_DECREASE})
        self.assertEqual(calls["thickness_dependent_run"],
                         {"epsilon": runner.EPSILON, "dt_factor": runner.DT_FACTOR,
                          "maxstep": runner.PRODUCTION_MAXSTEP, "t_max": runner.PRODUCTION_T_MAX})
        self.assertEqual(set(calls), {"initialise", "thickness_dependent_run"})
        self.assertIn('problem += MeshFileOutput() @ "domain"', ast.get_source_segment(
            self.read(runner.SMOKE_DRIVER), main[0]))


FAKE_DRIVER = """import sys, os
os.makedirs("fullModel_03", exist_ok=True)
with open(os.path.join("fullModel_03", "argv.txt"), "w") as fh:
    fh.write(" ".join(sys.argv[1:]))
print("fake driver ran")
"""


class PackageInfoTests(unittest.TestCase):
    def fake_dist(self, direct):
        dist = mock.Mock(version="0.2.2")
        dist.read_text.return_value = direct
        return dist

    def test_only_version_and_commit_recorded(self):
        commit = "a" * 40
        direct = json.dumps({"url": "https://user:secret@example.invalid/pyoomph.git",
                             "vcs_info": {"vcs": "git", "commit_id": commit}})
        with mock.patch("importlib.metadata.distribution", return_value=self.fake_dist(direct)):
            info = runner.package_info("pyoomph")
        self.assertEqual(info, {"version": "0.2.2", "source_commit": commit})
        self.assertNotIn("secret", json.dumps(info))

    def test_malformed_or_absent_direct_url(self):
        for direct in (None, "", "not json", json.dumps({"url": "file:///x", "dir_info": {}}),
                       json.dumps({"vcs_info": {"commit_id": "main"}}), json.dumps([1])):
            with mock.patch("importlib.metadata.distribution", return_value=self.fake_dist(direct)):
                self.assertEqual(runner.package_info("pyoomph"),
                                 {"version": "0.2.2", "source_commit": None}, direct)


class RunDirTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = os.path.realpath(self._tmp.name)
        self.fake_repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.fake_repo)
        with open(os.path.join(self.fake_repo, "fullModel_03.py"), "w") as fh:
            fh.write(FAKE_DRIVER)
        self.case_path = os.path.join(self.tmp, "case.json")
        with open(EXAMPLE) as src, open(self.case_path, "w") as dst:
            dst.write(src.read())

    def tearDown(self):
        self._tmp.cleanup()

    def test_refuses_existing_and_in_repo(self):
        existing = os.path.join(self.tmp, "exists")
        os.mkdir(existing)
        with self.assertRaises(runner.CaseError):
            runner.prepare_run_dir(existing)
        with self.assertRaises(runner.CaseError):
            runner.prepare_run_dir(os.path.join(runner.REPO, "runs-inside"))
        self.assertFalse(os.path.exists(os.path.join(runner.REPO, "runs-inside")))
        with self.assertRaises(runner.CaseError):
            runner.prepare_run_dir(os.path.join(self.tmp, "no-parent", "run"))

    def test_refuses_symlink_alias_into_repo(self):
        link = os.path.join(self.tmp, "alias")
        os.symlink(runner.REPO, link)
        with self.assertRaises(runner.CaseError):
            runner.prepare_run_dir(os.path.join(link, "run"))

    def run_main(self, *extra):
        run_dir = os.path.join(self.tmp, "run")
        argv = ["--case", self.case_path, "--run-dir", run_dir, *extra]
        with mock.patch.object(runner, "REPO", self.fake_repo), \
                mock.patch.object(sys, "argv", ["run_marangoniSheet.py", *argv]):
            rc = runner.main(argv)
        return rc, run_dir

    def test_production_writes_manifest_log_and_completion(self):
        rc, run_dir = self.run_main()
        self.assertEqual(rc, 0)
        with open(os.path.join(run_dir, "run-manifest.json")) as fh:
            m = json.load(fh)
        self.assertEqual(m["schema"], runner.MANIFEST_SCHEMA)
        self.assertEqual(m["driver"]["argv"], ["0.1", "0.2", "10000.0", "0.5"])
        self.assertEqual(m["mode"]["name"], "production")
        self.assertEqual(len(m["case"]["sha256"]), 64)
        with open(os.path.join(run_dir, "fullModel_03", "argv.txt")) as fh:
            self.assertEqual(fh.read(), "0.1 0.2 10000.0 0.5")
        with open(os.path.join(run_dir, "run.log")) as fh:
            self.assertIn("fake driver ran", fh.read())
        with open(os.path.join(run_dir, "run-complete.json")) as fh:
            done = json.load(fh)
        self.assertEqual(done["returncode"], 0)
        rc2, _ = self.run_main()
        self.assertEqual(rc2, 2)

    def test_option_refusals_create_nothing(self):
        for extra in (["--smoke"], ["--smoke", "--smoke-t-max", "1"],
                      ["--smoke-t-max", "1"], ["--smoke", "--smoke-t-max", "1", "--smoke-maxstep", "0"]):
            rc, run_dir = self.run_main(*extra)
            self.assertEqual(rc, 2, extra)
            self.assertFalse(os.path.exists(run_dir), extra)

    def test_manifest_hashes_the_validated_case_bytes(self):
        with open(self.case_path, "rb") as fh:
            original = fh.read()
        prepare = runner.prepare_run_dir

        def replace_case(path):
            with open(self.case_path, "wb") as fh:
                fh.write(b"{}")
            return prepare(path)

        with mock.patch.object(runner, "prepare_run_dir", side_effect=replace_case):
            rc, run_dir = self.run_main()
        self.assertEqual(rc, 0)
        with open(os.path.join(run_dir, "run-manifest.json")) as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["case"]["content"], json.loads(original))
        self.assertEqual(manifest["case"]["sha256"], hashlib.sha256(original).hexdigest())

    def check_failed_run(self, error, *args):
        with self.assertRaises(type(error)) as raised:
            self.run_main(*args)
        self.assertIs(raised.exception, error)
        with open(os.path.join(self.tmp, "run", "run-complete.json")) as fh:
            done = json.load(fh)
        self.assertEqual(done["exception"], repr(error))
        self.assertIsNone(done["returncode"])
        self.assertIn("started_utc", done)
        self.assertIn("finished_utc", done)

    def test_interrupted_smoke_is_recorded_and_reraised(self):
        error = KeyboardInterrupt()
        with mock.patch.object(runner, "run_smoke", side_effect=error):
            self.check_failed_run(error, "--smoke", "--smoke-t-max", "0.002",
                                  "--smoke-maxstep", "0.001")

    @unittest.skipUnless(os.name == "posix", "POSIX termination signals")
    def test_termination_during_driver_records_signal_and_restores_handler(self):
        # Isolate the signal so a missing handler cannot stop the test suite.
        script = """
import signal, sys
sys.path.insert(0, sys.argv[1])
import run_marangoniSheet as runner
runner.REPO = sys.argv[2]
sig = int(sys.argv[3])
signal.signal(sig, signal.SIG_DFL)
runner.run_production = lambda *args: signal.raise_signal(sig)
try:
    runner.main(sys.argv[4:])
finally:
    assert signal.getsignal(sig) == signal.SIG_DFL
"""
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig):
                run_dir = os.path.join(self.tmp, sig.name)
                proc = subprocess.run([sys.executable, "-c", script, os.path.dirname(runner.__file__),
                                       self.fake_repo, str(int(sig)), "--case", self.case_path,
                                       "--run-dir", run_dir], capture_output=True, text=True, timeout=30)
                self.assertEqual(proc.returncode, 128 + sig, proc.stderr)
                with open(os.path.join(run_dir, "run-complete.json")) as fh:
                    done = json.load(fh)
                self.assertEqual(done["signal"], sig.name)
                self.assertIsNone(done["returncode"])

    def test_failure_to_write_completion_preserves_original_error(self):
        error = KeyboardInterrupt()
        write = runner.write_exclusive_json

        def fail_completion(path, data):
            if path.endswith("run-complete.json"):
                raise OSError("disk full")
            write(path, data)

        with mock.patch.object(runner, "run_production", side_effect=error), \
                mock.patch.object(runner, "write_exclusive_json", side_effect=fail_completion), \
                self.assertRaises(KeyboardInterrupt) as raised:
            self.run_main()
        self.assertIs(raised.exception, error)
        self.assertIn("disk full", error.__notes__[0])

    def test_partial_record_is_removed_but_an_existing_record_survives(self):
        path = os.path.join(self.tmp, "record.json")
        with open(path, "x") as fh:
            writer = mock.MagicMock(wraps=fh)
            writer.__enter__.return_value = writer
            writer.write.side_effect = OSError("disk full")
            with mock.patch.object(runner, "open", return_value=writer), \
                    self.assertRaisesRegex(OSError, "disk full"):
                runner.write_exclusive_json(path, {})
        self.assertFalse(os.path.lexists(path))
        runner.write_exclusive_json(path, {"first": True})
        with self.assertRaises(FileExistsError):
            runner.write_exclusive_json(path, {"first": False})
        with open(path) as fh:
            self.assertEqual(json.load(fh), {"first": True})

    def test_production_launch_failure_is_recorded_and_reraised(self):
        error = OSError("launch failed")
        with mock.patch.object(runner, "repo_commit", return_value={}), \
                mock.patch.object(runner.subprocess, "run", side_effect=error):
            self.check_failed_run(error)

    def test_production_nonzero_exit_keeps_the_return_code(self):
        with open(os.path.join(self.fake_repo, "fullModel_03.py"), "w") as fh:
            fh.write("raise SystemExit(7)\n")
        rc, run_dir = self.run_main()
        self.assertEqual(rc, 1)
        with open(os.path.join(run_dir, "run-complete.json")) as fh:
            done = json.load(fh)
        self.assertEqual(done["returncode"], 7)
        self.assertNotIn("exception", done)


if __name__ == "__main__":
    unittest.main()
