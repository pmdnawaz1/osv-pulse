import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from osv_pulse import first_scan


class FirstScanTests(unittest.TestCase):
    def test_queue_excludes_runner_and_keeps_other_results_after_a_failure(self):
        repositories = [
            {"id": 1, "full_name": "acme/runner"},
            {"id": 2, "full_name": "acme/no-manifest"},
            {"id": 3, "full_name": "acme/unavailable"},
        ]

        def scan(repo, auth, installation, output, scanner):
            self.assertNotIn("OSV_PULSE_PRIVATE_KEY", os.environ)
            self.assertEqual(installation, 42)
            failed = repo["id"] == 3
            return {
                "repository": repo["full_name"], "branch": "main", "commit": "",
                "status": "failed" if failed else "no dependency files",
                "findings": None if failed else 0, "note": "",
            }

        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            environment = {
                "OSV_PULSE_APP_ID": "123", "OSV_PULSE_PRIVATE_KEY": "fake-key",
                "OSV_PULSE_INSTALLATION_ID": "", "OSV_PULSE_FIRST_SCAN_TARGET": "",
                "OSV_PULSE_WORKDIR": str(output), "GITHUB_REPOSITORY": "acme/runner",
                "GITHUB_STEP_SUMMARY": str(output / "job.md"),
            }
            with patch.dict(os.environ, environment), patch.object(first_scan, "app_jwt", return_value="jwt"):
                with patch.object(first_scan, "github_request", return_value={"id": 42}):
                    with patch.object(first_scan, "installed_repositories", return_value=repositories):
                        with patch.object(first_scan, "scan_repository", side_effect=scan):
                            self.assertEqual(first_scan.main(), 1)

            with (output / "results.csv").open(newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["repository"] for row in rows], ["acme/no-manifest", "acme/unavailable"])
            self.assertEqual([row["status"] for row in rows], ["no dependency files", "failed"])
            self.assertIn("Processed **2 of 2**", (output / "job.md").read_text())

    def test_archived_repository_skips_checkout(self):
        with patch.object(first_scan, "installation_token") as mint:
            row = first_scan.scan_repository(
                {"id": 1, "full_name": "acme/archive", "archived": True},
                None, 42, Path("."), "osv-scanner",
            )
        self.assertEqual(row["status"], "skipped")
        mint.assert_not_called()
