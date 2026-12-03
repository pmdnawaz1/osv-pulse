# osv-pulse runner

This private repository runs dependency scans for the repositories covered by your osv-pulse GitHub App. The Cloudflare Worker receives GitHub webhooks and dispatches jobs here. The runner checks out the target repository, runs OSV-Scanner, and publishes the result back to the target commit.

Set up the service with `make bootstrap` from a local clone of the [osv-pulse source repository](https://github.com/pmdnawaz1/osv-pulse). Bootstrap creates or reuses this private repository, configures its Actions secrets, and checks that the App can access it. [Quickstart](https://github.com/pmdnawaz1/osv-pulse/blob/main/QUICKSTART.md)

## First scan across installed repos

Bootstrap offers to queue a first scan after setup. If you chose to run it later, use `make first-scan` from the osv-pulse source checkout. Open **Actions → osv-pulse first scan** in this private runner and select the run. Its log shows progress. Its finished summary and **osv-pulse-first-scan** artifact show one row per repo, with links to the individual reports inside the archive. The initial reports stay in this runner.

To retry one repo, run `make first-scan ARGS="--target OWNER/REPO"`. [First scan walkthrough](https://github.com/pmdnawaz1/osv-pulse/blob/main/QUICKSTART.md#first-scan-across-your-repos)

## Run a PR scan

1. Pick a **target repository** included in the App installation with a dependency file such as `package-lock.json`, `go.mod`, or `requirements.txt`.
2. Open a pull request there. A small README change is enough to trigger the PR scan.
3. In the target PR, open **Checks** and look for **osv-pulse**. The **Conversation** tab shows a summary if PR comments are enabled. The default PR policy compares the head and base scans and reports new findings.
4. In this runner repository, open **Actions → osv-pulse scan** and select the run for the target repository. Automatic runs include the target repository in their title. Under **Artifacts**, download **osv-pulse-results** and open `summary.md` first. It contains the same scan summary as the check and PR comment, including the repo, commit, result, reported dependency files, and warnings. The archive can also include `findings.csv`, `head.json`, `base.json`, and `head.sarif`. GitHub retains available reports for 14 days.

Set scan rules in an optional `.osv-pulse.yml` in the target repository. To enforce the check before merge, configure branch protection in that target repository. [Policy examples and branch protection](https://github.com/pmdnawaz1/osv-pulse/blob/main/QUICKSTART.md#branch-protection)

## Credentials and access

Under **Settings → Secrets and variables → Actions** in this runner, bootstrap sets:

| Secret | Value |
| --- | --- |
| `OSV_PULSE_APP_ID` | Numeric GitHub App ID |
| `OSV_PULSE_PRIVATE_KEY` | Contents of the GitHub App PEM private key |

The Worker’s webhook secret and Worker credentials live in Cloudflare. Bootstrap saves retry credentials on the computer that ran setup in `~/.config/osv-pulse/setup.json` with permissions `0600`. Keep this repository private because workflow logs and artifacts can contain dependency information from target repositories. Store credentials in the configured secret stores. [Secret storage and Git ignore rules](https://github.com/pmdnawaz1/osv-pulse/blob/main/QUICKSTART.md#where-bootstrap-stores-secrets)

The App installation must include this runner and every target repository. The workflow mints a short-lived token scoped to the target repository for checkout and publishing. The App needs **Checks: Read & write** for the check and **Issues: Read & write** for the PR summary comment.

## Troubleshoot a missing check

| What you see | What to check |
| --- | --- |
| No scan under **Actions** | Verify the App installation includes the runner and target, and that `.github/workflows/runner.yml` is on this repository’s default branch. Run `make doctor` from your local osv-pulse source checkout to check the Worker and installation. |
| **Create an installation token** fails | Check that both Actions secrets belong to the same App and that it is installed on the target repository. |
| Target or base checkout fails | Open the checkout step log and verify the App has access to the repository and the requested commit. |
| A check appears without a summary comment | Read the comment error in the run log. Check `on.pull_request.comment` in the target policy and run `make doctor` to verify the App installation's **Issues: Read and write** grant. |
| A PR check says the push was skipped | A branch push and PR event can publish checks with the same name on the same commit. Look for the PR scan in **Actions** and read that run's result. |
| The scan reports no dependency files | Check that the target commit contains a supported manifest or lockfile under the configured scan paths. |

## Update this runner

- `.github/workflows/runner.yml` handles the `repository_dispatch` event `osv-pulse-scan`, checks out the target and PR base when applicable, verifies the OSV-Scanner download, and runs the scanner orchestration.
- `.github/workflows/first-scan.yml` runs the baseline queue in this repository.
- `osv_pulse/` contains the Python code and `requirements.txt` used by that workflow.

Run `make update-runner` from the **osv-pulse source checkout**. Open the PR it prints, review the changes, and merge it **in this private runner**. Future scans use the merged version. Scan summaries show the runner version under **Scan details**. [Runner update instructions](https://github.com/pmdnawaz1/osv-pulse/blob/main/QUICKSTART.md#update-an-existing-runner)

The **Check for osv-pulse releases** workflow opens an issue here when a newer version is available. Run it manually from **Actions** to check immediately. [Release notifications](https://github.com/pmdnawaz1/osv-pulse/blob/main/QUICKSTART.md#versions-and-release-notifications)
