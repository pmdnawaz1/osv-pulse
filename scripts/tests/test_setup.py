import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))

from bootstrap import build_manifest, copy_runner_files  # noqa: E402
from setup_common import REQUIRED_APP_EVENTS, REQUIRED_APP_PERMISSIONS, hide_secrets  # noqa: E402


class SetupTests(unittest.TestCase):
    def test_exported_runner_contains_workflow_dependencies_and_entry_point(self):
        with tempfile.TemporaryDirectory() as directory:
            exported = Path(directory)
            copy_runner_files(exported)
            workflow = (exported / ".github/workflows/runner.yml").read_text()
            for path in ("osv_pulse/requirements.txt", "osv_pulse/main.py"):
                self.assertTrue((exported / path).is_file(), path)
                self.assertIn(f"osv-pulse-scripts/{path}", workflow)

    def test_manifest_has_the_right_permissions_and_events(self):
        manifest = build_manifest(
            "osv-pulse",
            "https://osv-pulse.example.workers.dev",
            "https://github.com/acme/osv-pulse-runner",
            "http://127.0.0.1:1234/callback",
            "state-value",
        )
        self.assertEqual(manifest["name"], "osv-pulse")
        self.assertEqual(manifest["hook_attributes"]["url"], "https://osv-pulse.example.workers.dev")
        self.assertEqual(manifest["redirect_url"], "http://127.0.0.1:1234/callback")
        self.assertEqual(manifest["default_permissions"], REQUIRED_APP_PERMISSIONS)
        self.assertEqual(set(manifest["default_events"]), REQUIRED_APP_EVENTS)
        self.assertFalse(manifest["public"])

    def test_secrets_are_hidden_in_error_messages(self):
        import setup_common

        setup_common.SECRET_VALUES.append("super-secret")
        try:
            self.assertEqual(hide_secrets("key=super-secret"), "key=***")
        finally:
            setup_common.SECRET_VALUES.remove("super-secret")


if __name__ == "__main__":
    unittest.main()
