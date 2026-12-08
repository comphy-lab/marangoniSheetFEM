"""Case validation, run-directory safety and manifests; pyoomph is not needed."""

import ast
import copy
import json
import os
import re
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


if __name__ == "__main__":
    unittest.main()
