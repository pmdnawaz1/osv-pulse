import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))

from bootstrap import CallbackHandler, build_manifest, copy_runner_files, set_runner_secrets, wait_for_code  # noqa: E402
from setup_common import REQUIRED_APP_EVENTS, REQUIRED_APP_PERMISSIONS, SetupError, hide_secrets  # noqa: E402


class SetupTests(unittest.TestCase):
    def test_runner_secrets_are_passed_to_gh_on_stdin(self):
        key = "-----BEGIN RSA PRIVATE KEY-----\nexample\n-----END RSA PRIVATE KEY-----\n"
        with patch("bootstrap.run") as run:
            set_runner_secrets("acme", "runner", "123", key)
        self.assertEqual(run.call_count, 2)
        run.assert_any_call(["gh", "secret", "set", "OSV_PULSE_APP_ID", "-R", "acme/runner"], input_text="123")
        run.assert_any_call(["gh", "secret", "set", "OSV_PULSE_PRIVATE_KEY", "-R", "acme/runner"], input_text=key)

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
        )
        self.assertEqual(manifest["name"], "osv-pulse")
        self.assertEqual(manifest["hook_attributes"]["url"], "https://osv-pulse.example.workers.dev")
        self.assertEqual(manifest["redirect_url"], "http://127.0.0.1:1234/callback")
        self.assertEqual(manifest["default_permissions"], REQUIRED_APP_PERMISSIONS)
        self.assertEqual(set(manifest["default_events"]), REQUIRED_APP_EVENTS)
        self.assertFalse(manifest["public"])
        self.assertNotIn("state", manifest)

    def test_callback_requires_matching_state(self):
        with patch.object(CallbackHandler, "code", "temporary-code"):
            for state in (None, "other-state", "expected-state"):
                with self.subTest(state=state), patch.object(CallbackHandler, "state", state):
                    if state == "expected-state":
                        self.assertEqual(wait_for_code("expected-state"), "temporary-code")
                    else:
                        with self.assertRaises(SetupError):
                            wait_for_code("expected-state")

    def test_manual_fallback_accepts_full_redirect_with_matching_state(self):
        with patch("builtins.input", return_value="http://127.0.0.1/callback?code=test&state=expected"):
            self.assertEqual(wait_for_code("expected", timeout=0), "test")

    def test_secrets_are_hidden_in_error_messages(self):
        import setup_common

        setup_common.SECRET_VALUES.append("super-secret")
        try:
            self.assertEqual(hide_secrets("key=super-secret"), "key=***")
        finally:
            setup_common.SECRET_VALUES.remove("super-secret")


if __name__ == "__main__":
    unittest.main()
