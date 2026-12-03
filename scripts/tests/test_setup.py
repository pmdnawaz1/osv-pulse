import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))

import bootstrap  # noqa: E402
from bootstrap import CallbackHandler, build_manifest, copy_runner_files, create_runner_repo, set_runner_secrets, wait_for_code  # noqa: E402
from first_scan import start_first_scan  # noqa: E402
from setup_common import REQUIRED_APP_EVENTS, REQUIRED_APP_PERMISSIONS, SetupError, hide_secrets  # noqa: E402


class SetupTests(unittest.TestCase):
    def test_declining_a_first_scan_leaves_it_unqueued(self):
        responses = [(0, {"private": True, "default_branch": "main"}), (0, {"workflow_runs": []})]
        with patch("first_scan.gh_api", side_effect=responses) as api, patch("builtins.input", return_value="n"):
            start_first_scan("acme/runner", installation_id="456", offer=True)
        self.assertEqual([call.args[0] for call in api.call_args_list], ["GET", "GET"])

    def test_first_scan_queues_selected_target_on_default_branch(self):
        responses = [
            (0, {"private": True, "default_branch": "trunk"}),
            (0, {"workflow_runs": []}),
            (0, {"html_url": "https://github.com/acme/runner/actions/runs/1"}),
        ]
        with patch("first_scan.gh_api", side_effect=responses) as api:
            start_first_scan("acme/runner", target="acme/shop")
        api.assert_called_with("POST", "/repos/acme/runner/actions/workflows/first-scan.yml/dispatches", {
            "ref": "trunk", "inputs": {"installation_id": "", "target": "acme/shop"},
        })

    def test_github_api_retries_connection_errors_for_reads_only(self):
        import setup_common

        with patch("setup_common.fetch_url", side_effect=[(0, "timeout"), (200, {})]) as fetch:
            with patch("setup_common.time.sleep"):
                self.assertEqual(setup_common.api_with_token("GET", "/app"), (200, {}))
            self.assertEqual(fetch.call_count, 2)
        with patch("setup_common.fetch_url", return_value=(0, "timeout")) as fetch:
            self.assertEqual(setup_common.api_with_token("POST", "/example"), (0, "timeout"))
            fetch.assert_called_once()
        self.assertIn("timeout", setup_common.api_failure(0, "timeout"))

    def test_bootstrap_opens_approval_for_missing_installed_comment_permission(self):
        app = {"slug": "osv-pulse", "id": 123, "pem": "key"}
        url = "https://github.com/settings/installations/456"
        permissions = dict(REQUIRED_APP_PERMISSIONS)
        responses = [
            (200, {"permissions": permissions}),
            (200, {"html_url": url, "permissions": {**permissions, "issues": "read"}}),
            (200, {"id": 456, "html_url": url, "permissions": permissions}),
        ]
        with patch("bootstrap.app_jwt", return_value="jwt"):
            with patch("bootstrap.api_with_token", side_effect=responses):
                with patch("bootstrap.open_browser_page") as browser, patch("builtins.input"):
                    bootstrap.configure_installation(app, "acme", "acme", "runner")
        browser.assert_called_once_with(url)

    def test_saved_app_credentials_are_verified_before_reuse(self):
        saved = {"app_id": "123", "private_key": "test-key", "webhook_secret": "test-secret"}
        app = {"id": 123, "slug": "scanner", "owner": {"login": "Acme"}}
        with patch.object(bootstrap, "SECRET_VALUES", []), patch.object(bootstrap, "app_jwt", return_value="jwt"):
            with patch.object(bootstrap, "api_with_token", return_value=(200, app)) as api:
                reused = bootstrap.use_existing_app("acme", "https://worker.example", saved)
                self.assertEqual(reused["id"], 123)
                self.assertEqual(reused["pem"], saved["private_key"])
                api.assert_called_once_with("GET", "/app", "jwt")
                with self.assertRaises(SetupError):
                    bootstrap.use_existing_app("other", "https://worker.example", saved)

    def test_existing_runner_is_reused_without_pushing(self):
        responses = [(0, {"private": True}), (0, [{"name": "main"}])] + [(0, {"type": "file"})] * 3
        with patch("bootstrap.gh_api", side_effect=responses), patch("bootstrap.run") as run:
            create_runner_repo("acme", "runner")
        run.assert_not_called()

    def test_existing_non_runner_history_is_preserved(self):
        responses = [(0, {"private": True}), (0, [{"name": "main"}]), (1, "Not Found")]
        with patch("bootstrap.gh_api", side_effect=responses), patch("bootstrap.run") as run:
            with self.assertRaisesRegex(SetupError, "already has history"):
                create_runner_repo("acme", "runner")
        run.assert_not_called()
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
            self.assertTrue((exported / ".github/workflows/check-release.yml").is_file())
            self.assertTrue((exported / ".github/workflows/first-scan.yml").is_file())
            for path in ("osv_pulse/requirements.txt", "osv_pulse/main.py"):
                self.assertTrue((exported / path).is_file(), path)
            self.assertIn("osv-pulse-scripts/osv_pulse/requirements.txt", workflow)
            self.assertIn("working-directory: osv-pulse-scripts", workflow)
            self.assertIn("python3 -m osv_pulse.main", workflow)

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
