# Quickstart

Run setup from your **local osv-pulse checkout**. Bootstrap sets up a Cloudflare Worker, a GitHub App, and a private GitHub Actions runner. The repositories you want to scan are called **target repositories**.

| Where | What happens there |
| --- | --- |
| Your terminal | Install the tools, sign in, and run `make bootstrap`. |
| GitHub in your browser | Confirm the App registration and approve the installation when prompted. |
| Cloudflare | The deployed Worker receives GitHub events and asks the runner to scan. |
| Private GitHub runner, usually `osv-pulse-runner` | GitHub Actions runs the scan and stores reports. |
| Target repository | Open a pull request here. Look here for the check and summary comment. |

## 1. Prepare your computer

Choose a personal GitHub account or organization where you can register and install Apps and create a private repository. Pick one target repository that has a dependency file such as `package-lock.json`, `go.mod`, or `requirements.txt`.

Install Git, Make, Python 3.10+, Node.js 24 LTS, OpenSSL, and GitHub CLI. Sign in with the same GitHub account in the browser and CLI, and have your Cloudflare account ready.

```sh
gh auth login
git clone https://github.com/pmdnawaz1/osv-pulse.git
cd osv-pulse
make worker-deps
(cd worker && npx wrangler login)
```

## 2. Run bootstrap

From the **osv-pulse** directory:

```sh
make bootstrap
```

1. Bootstrap deploys the Worker and prints its URL. It opens a GitHub page for you to approve **Create GitHub App** if you chose to create an App.
2. It creates or reuses the private runner, configures the Worker and runner secrets, and saves setup credentials locally for retries.
3. When GitHub opens the installation page, choose **All repositories** or select both the private runner and the target repositories. The fresh installation requests **Issues: Read and write** so it can post PR summary comments. Approve the installation in GitHub, then press Enter in the terminal.
4. Bootstrap checks the setup. If a check fails, follow the message for that row. You can repeat the checks anytime with `make doctor`.
5. When bootstrap asks **Start the first scan now?**, choose **Yes** to queue it or **No** to run it later. Setup is complete either way, so PR scans can start immediately. [First scan across your repos](#first-scan-across-your-repos)

To preview setup, use `make bootstrap ARGS="--dry-run"`. To see tool names, timings, and exit codes, use `make bootstrap ARGS="--verbose"`.

### Reuse an existing GitHub App

If bootstrap finds credentials for the same account, runner, and Worker URL, it reuses them. Otherwise answer **yes** to **Use an existing GitHub App?** and do the following:

1. In the existing App's settings, confirm the **Webhook URL** matches the URL printed by bootstrap. Generate and download an additional App private key if you need one.
2. Enter the App ID and the path to the downloaded `.pem` file. For a file in Downloads, enter `~/Downloads/osv-pulse.private-key.pem`. For a sibling directory, enter `../keys/osv-pulse.private-key.pem`. Relative paths start in the checkout where you ran bootstrap. Paste the path without surrounding quotes.
3. Enter the App's existing webhook secret at the hidden prompt. If you lost it, generate a replacement with `openssl rand -hex 32`, save it under **Webhook secret** in that App, and enter the same value at the prompt.
4. If permissions are missing, bootstrap opens the App settings or installation page. Save the requested changes and approve them on the installation when GitHub prompts you. Bootstrap verifies what the installation actually granted.

Retries reuse a populated runner. To update its files, use [Update an existing runner](#update-an-existing-runner).

### Bootstrap options

| Command | When to use it |
| --- | --- |
| `make bootstrap ARGS="--owner my-org"` | Put the App and runner in an organization. |
| `make bootstrap ARGS="--owner my-org --runner-repo sec-scans"` | Use a different runner repository name. |
| `make bootstrap ARGS="--app-name osv-pulse-staging"` | Choose a name for a new App. |
| `make bootstrap ARGS="--worker-url https://osv-pulse.example.workers.dev"` | Skip deployment. Wrangler still uploads secrets to the Worker named in `worker/wrangler.toml`, which must match that URL. |

`--app-owner` selects a different account for the App registration. `--yes` skips the initial confirmation and leaves the first scan for later. If the browser callback fails, paste the full redirect URL when prompted within one hour of starting the registration.

## First scan across your repos

If you chose **No** during bootstrap, run this from your local **osv-pulse** checkout whenever you're ready:

```sh
make first-scan
```

The command prints a link to **First scan** in the private runner's **Actions** tab. It returns after queuing the run, so you can close the terminal. The run reads the App's repository list, skips the runner itself, and scans up to three default branches at a time. Archived, disabled, and empty repositories appear as skipped.

Open the run to see progress in its log. When it finishes, the run summary shows the result for each repo. Download **osv-pulse-first-scan**, open `summary.md`, and follow the links to individual reports. The ZIP also includes `results.csv` for the full table. These baseline reports stay in the private runner. They do not post checks or comments on target repos.

To retry just one repository, or use a different runner:

```sh
make first-scan ARGS="--target my-org/my-repo"
make first-scan ARGS="--repo my-org/sec-scans"
```

This is one GitHub Actions job and uses your runner account's Actions time. For a large installation, check progress in the run log. Retry individual repos if the job reaches its time limit. If your runner predates the first-scan feature, run `make update-runner` and merge its PR before queuing.

## 3. Run your first scan

1. Open a **target repo** in GitHub. Make a small change, such as editing its README, and open a pull request. On an already-open PR, push a new commit to its branch. The App does not backfill old PRs when installed.
2. On the PR, open **Checks → osv-pulse**. With default policy, the scan compares the PR to its base and only counts new findings. A passing check can still show that it excluded existing findings.
3. In **Conversation**, look for the osv-pulse summary comment. The comment needs PR comments enabled and **Issues: Read and write** granted on the installation.
4. For logs or reports, go to the **private runner** on GitHub. Open **Actions → osv-pulse scan** and select the run for your target repo. Download **osv-pulse-results** and open `summary.md` for the same summary shown in the check and PR comment. For detailed data, use `findings.csv`, scanner JSON, or SARIF when present.

For email updates, subscribe to the target PR and enable email in your GitHub notification settings. GitHub Actions completion emails apply to runs you trigger. Automatic scans dispatched by the App may not send you a workflow email. [GitHub Actions notifications](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs)

If you picked **All repositories**, newly created repos in the same account are covered by that installation. If you selected specific repos, add each new target through the App installation settings. Each target can optionally set its own [scan policy](README.md#configuration).

## 4. Troubleshoot a scan

| What you see | Where to look |
| --- | --- |
| No PR check and no run in the private runner | In **GitHub App settings → Advanced → Recent Deliveries**, find the PR event. Look for `pull_request.opened`, `pull_request.synchronize` after a new commit, or `pull_request.reopened`. A `check_suite` delivery is ignored. Verify that the App covers the target and subscribes to **Pull request**. |
| A failed delivery | Click its **Response** tab and read the JSON **Body** below the headers. A Worker `401` indicates a rejected signature. A `502` with `dispatch_failed` means GitHub rejected the request to start the runner. A `422` mentioning the maximum of 10 properties means the Worker needs the dispatch payload fix. Run `make deploy` from an updated source checkout, then **Redeliver** the same PR event. |
| A run started but there is no check | Open the run in the private runner and inspect the first failing step. If Python reports an error about a relative import, update the runner workflow with `make update-runner` and merge the update PR. |
| A check appears but there is no comment | Look for the comment error in the scan log. A `403` can mean the installed App lacks the permission even if the registration requests it. Run `make doctor` to compare them. If the grant passes but the error remains, capture the exact error from the run. Also confirm the target policy enables `on.pull_request.comment`. |
| A skipped push obscures the PR check | The push and PR can publish checks under the same name on the same commit. Open the scan run for the PR and read its result. |
| No dependency files found | Check the target commit for a supported manifest or lockfile and check `scan.paths`. The default scan can pass with a warning when there are no files to check. |
| Doctor reports `HTTP 403` for the signed ping | Update your checkout to get the doctor client with its own user agent. If it still fails, check Cloudflare access rules. The signed ping checks the webhook entry point without starting a scan. |
| Bootstrap stopped midway | Rerun it with the same settings to reuse saved credentials. If an older run stopped before saving them, follow [Reuse an existing GitHub App](#reuse-an-existing-github-app). |
| Bootstrap cannot connect to GitHub | Bootstrap retries read requests after temporary connection errors. If it still fails, check the connection error in the terminal and retry with the same settings. |

After a fix, redeliver the relevant PR event to retry the same commit. For a PR update, use the `pull_request.synchronize` delivery that carries its current head commit.

## Update an existing runner

Use this table to choose what to update.

| What changed | Run from the osv-pulse source checkout |
| --- | --- |
| Runner workflow, scan logic, dependencies, or runner README | `make update-runner`. Review and merge the PR it opens in the private runner. |
| Worker code | `make deploy`. Check the deployed Worker at `/health`. |
| GitHub App permissions or installation | `make bootstrap` with the same setup. Approve any permission change in GitHub when prompted. |

`make update-runner` compares the tracked runner files in your checkout with the private runner's default branch. It opens or reuses an update PR when there are changes. It uses the runner saved by bootstrap, or defaults to `osv-pulse-runner` under the signed-in GitHub account.

```sh
make update-runner ARGS="--dry-run"
make update-runner ARGS="--repo my-org/sec-scans"
```

## Versions and release notifications

Open `https://YOUR-WORKER/health` for the deployed Worker version. Find the runner version under **Scan details** in a completed scan's summary.

Once the runner has the update that adds **Check for osv-pulse releases**, it checks the [latest stable release](https://github.com/pmdnawaz1/osv-pulse/releases) daily. It opens one issue per newer release when the runner or Worker needs updating. You can also run the check from **Actions**. GitHub delivers issue notifications according to each user's settings.

Bootstrap sets the runner's `OSV_PULSE_WORKER_URL` Actions variable. On an existing runner, rerun bootstrap with the same setup to populate it. Without that variable, the scheduled check covers the runner version only. The workflow assigns issues to the runner owner when GitHub allows it. To choose maintainers, set the optional `OSV_PULSE_UPDATE_ASSIGNEES` Actions variable to their space-separated GitHub usernames.

When you get an update issue, fetch and check out the named tag in the source checkout. Follow the instructions in the issue to update the runner, Worker, or both. Close the issue once those versions are current.

## Branch protection

In the **target repository**, set GitHub branch protection or a ruleset to require the `osv-pulse` status check for the branch you want to protect. Bootstrap creates checks. GitHub enforces the merge rule you set. [Policy examples](templates/README.md)

## Where bootstrap stores secrets

| Location | What it stores |
| --- | --- |
| Your computer, `~/.config/osv-pulse/setup.json` | App ID, original PEM contents, webhook secret, and setup details. It lives outside the checkout with permissions `0600`. |
| Cloudflare Worker settings, **Variables and Secrets** | `GITHUB_WEBHOOK_SECRET`, `GITHUB_APP_ID`, `GITHUB_PRIVATE_KEY` (PKCS#8), `RUNNER_OWNER`, and `RUNNER_REPO`. |
| Private runner settings, **Secrets and variables → Actions** | `OSV_PULSE_APP_ID` and `OSV_PULSE_PRIVATE_KEY` are secrets. `OSV_PULSE_WORKER_URL` is a variable for release checks. |
| GitHub App settings | The matching webhook URL and webhook secret. The downloaded PEM stays where your browser saved it. |

The repository ignores `*.pem` and `worker/.dev.vars` unless they were already tracked. The tracked [`.dev.vars.example`](worker/.dev.vars.example) is for running the Worker locally. Bootstrap uploads secrets to Cloudflare for GitHub PR scanning. [Local Worker setup](worker/README.md#local-development)
