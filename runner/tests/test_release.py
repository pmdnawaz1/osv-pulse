import os
import unittest
from unittest.mock import patch

from osv_pulse import check_release
from osv_pulse.version import stable_version


class ReleaseTests(unittest.TestCase):
    def test_stable_versions_compare_numerically(self):
        self.assertGreater(stable_version("v1.10.0"), stable_version("1.9.9"))
        with self.assertRaises(ValueError):
            stable_version("v1.10.0-rc.1")

    def test_current_runner_still_notifies_for_outdated_worker(self):
        release = {"tag_name": "v1.1.0", "html_url": "https://example.test/releases/v1.1.0"}
        env = {
            "GITHUB_REPOSITORY": "acme/runner",
            "OSV_PULSE_WORKER_URL": "https://worker.example.test",
            "OSV_PULSE_UPDATE_ASSIGNEES": "maintainer",
        }
        with patch.dict(os.environ, env):
            with patch.object(check_release, "VERSION", "1.1.0"):
                with patch.object(check_release, "latest_release", return_value=release):
                    with patch.object(check_release, "deployed_worker_version", return_value="1.0.0"):
                        with patch.object(check_release, "gh", side_effect=["[]", "issue URL"]) as gh:
                            check_release.main()
        args = gh.call_args.args
        self.assertEqual(args[:4], ("issue", "create", "-R", "acme/runner"))
        self.assertIn("make deploy", args[args.index("--body") + 1])
        self.assertNotIn("make update-runner", args[args.index("--body") + 1])
        self.assertEqual(args[-2:], ("--assignee", "maintainer"))

    def test_existing_issue_prevents_duplicate_release_notification(self):
        release = {"tag_name": "v99.0.0", "html_url": "https://example.test/releases/v99.0.0"}
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "acme/runner", "OSV_PULSE_WORKER_URL": ""}):
            with patch.object(check_release, "latest_release", return_value=release):
                with patch.object(check_release, "gh", return_value='[{"title":"osv-pulse v99.0.0 is available"}]') as gh:
                    check_release.main()
        self.assertEqual(gh.call_count, 1)
        self.assertEqual(gh.call_args.args[:2], ("issue", "list"))
