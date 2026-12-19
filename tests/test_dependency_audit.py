"""Verify published optional installations are audited independently."""

from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts import check_dependencies


class DependencyAuditTest(TestCase):
    def test_isolated_installs_and_advisory_failure(self):
        work = Path("synthetic-audit")
        wheel = work / "sqlcountercase-test-py3-none-any.whl"
        installs = defaultdict(list)
        audits = {}

        def pip(python, *args):
            if args[0] == "install" and "--upgrade" not in args:
                installs[python.parent.name].append(args[1])

        def audit(python, inventory, project_name):
            self.assertEqual(project_name, "sqlcountercase")
            audits[inventory.stem] = python.parent.name
            return int(inventory.stem == "postgres")

        with (
            patch.object(check_dependencies.subprocess, "run"),
            patch.object(check_dependencies.tempfile, "TemporaryDirectory", return_value=nullcontext(work)),
            patch.object(check_dependencies, "_create_environment", side_effect=lambda path: path / "python"),
            patch.object(check_dependencies, "_pip", side_effect=pip),
            patch.object(check_dependencies, "_audit", side_effect=audit),
            patch.object(Path, "glob", return_value=[wheel]),
        ):
            self.assertEqual(check_dependencies.main(), 1)

        self.assertEqual(dict(installs), {
            "development": [f"{wheel}[test]"],
            "runtime": [wheel],
            "postgres": [f"{wheel}[postgres]"],
            "notebook": [f"{wheel}[notebook]"],
        })
        self.assertEqual(audits, {
            "build-test": "development", "runtime": "runtime",
            "postgres": "postgres", "notebook": "notebook",
        })
