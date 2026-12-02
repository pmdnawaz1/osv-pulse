# Quickstart

Run `make bootstrap` from a local clone of **osv-pulse**. After you sign in to GitHub and Cloudflare, bootstrap deploys the Worker, configures or reuses the App and private runner, sets the secrets, and checks the result. You approve the App registration and installation in your browser when prompted.

## 1. Choose where the GitHub App will live

In GitHub, choose your personal account or an organization where you can register and install GitHub Apps and create a private repository. Pick one target repository for your first scan. Sign in to the same GitHub account in the browser and the CLI. Organization owners may need to approve installation.

Bootstrap opens the GitHub App registration form after it has the Cloudflare Worker URL to use as the webhook. You approve **Create GitHub App** and **Install** in your browser during that step.

## 2. Prepare your computer

Install Git, Make, Python 3.10+, Node.js 24 LTS, OpenSSL, and the GitHub CLI. Sign in to Cloudflare in your browser so you can authorize Wrangler.

```sh
gh auth login
git clone https://github.com/pmdnawaz1/osv-pulse.git
cd osv-pulse
make worker-deps
(cd worker && npx wrangler login)
```

`make worker-deps` installs the Worker tooling using the lockfile. The optional local-development command `make setup` creates a Python virtual environment and is only needed for local scanner development.

## 3. See the plan (optional)

```bash
make bootstrap ARGS="--dry-run"
```

The dry run prints the planned operations and exits before making changes.

## 4. Create and install the GitHub App

```bash
make bootstrap
```

It asks for confirmation, then walks through seven steps.

Bootstrap shows progress while tools run in an interactive terminal. For command timing and exit codes, run `make bootstrap ARGS="--verbose"`. Verbose mode shows tool names and subcommands while keeping secret values out of the progress log.

### What it does

1. **Deploys the Worker.** It reads the `workers.dev` URL from Wrangler's output.
2. **Configures the GitHub App.** For a fresh App, bootstrap opens a pre-filled GitHub form. You review it and click **Create GitHub App**. GitHub redirects back to the local server, and bootstrap saves the App credentials to `~/.config/osv-pulse/setup.json` (mode `0600`) before preparing the runner. Retries for the same target reuse those credentials.
3. **Prepares the runner repository.** Bootstrap initializes an empty private runner repository or reuses an existing private runner with the required files on its default branch.
4. **Sets the deployed Worker secrets in Cloudflare.** The webhook secret, App ID, App private key, runner owner, and runner repo name are stored on the deployed Worker. GitHub PR scans use that deployment. Configure `worker/.dev.vars` separately if you run the Worker locally with Wrangler.
5. **Sets the Actions secrets.** `OSV_PULSE_APP_ID` and `OSV_PULSE_PRIVATE_KEY` in the runner repo.
6. **Checks App permissions and opens GitHub when approval is needed.** Fresh installs request **Issues: Read and write** for PR comments. Choose your account and install on all repositories, or select both `osv-pulse-runner` and each repository you want to scan. For an existing App, bootstrap opens the relevant GitHub page if permissions need to be updated or approved. Press Enter after finishing in GitHub. Bootstrap verifies the granted permissions before reporting success.
7. **Runs the doctor checks.**

### Reuse an existing GitHub App

Run `make bootstrap` and answer **yes** to **Use an existing GitHub App?**. In the existing App’s settings, confirm that its webhook points to the Worker URL shown in the terminal. Generate and download an additional GitHub App private key. If you no longer have the webhook secret, generate one with `openssl rand -hex 32` and save it as the App’s **Webhook secret**. Enter the App ID, downloaded PEM path, and matching webhook secret when prompted. Bootstrap verifies the key and App ownership before uploading the secrets and reuses a populated runner if it has the required files.

At the private-key prompt, type the path as plain text. For example, enter `~/Downloads/osv-pulse.private-key.pem` for a file in Downloads, or `../keys/osv-pulse.private-key.pem` for a file in a sibling `keys` directory. Relative paths start from the directory where you ran `make bootstrap`. Enter the path without surrounding quotes, even if it contains spaces.

### Options

```bash
make bootstrap ARGS="--owner my-org"
make bootstrap ARGS="--owner my-org --runner-repo sec-scans"
make bootstrap ARGS="--app-name osv-pulse-staging --yes"
make bootstrap ARGS="--worker-url https://osv-pulse.example.workers.dev"
```

`--worker-url` skips deployment and uses the supplied URL for the webhook. Bootstrap uploads secrets to the Worker configured in `worker/wrangler.toml`, so that configuration must point to the Worker at the supplied URL. `--yes` skips the confirmation prompt.

If the browser callback fails, paste the full redirect URL into the terminal when prompted. The whole App manifest handshake must finish within one hour.

## 5. Check the setup

Bootstrap runs these checks automatically. To repeat them later, run:

```bash
make doctor
```

A healthy setup looks like this:

```
PASS  Local tools: gh, npx, git and openssl found
PASS  GitHub login: gh is authenticated
PASS  Worker health: endpoint responds
PASS  Webhook signature: the Worker accepts a correctly signed payload
PASS  App permissions: permissions and events are correct
PASS  App installation: installed on my-org
PASS  Installed App permissions: the installation grants the required repository permissions
PASS  Runner repo access: the App can reach the runner repo
PASS  Runner repository: my-org/osv-pulse-runner exists and is private
PASS  Runner files: workflow and scanner code are present
PASS  Runner secrets: both Actions secrets are set
PASS  Worker secrets: all five Worker secrets are set
```

Use the check results to diagnose setup. To retry with saved credentials, run `make bootstrap` with the same account, runner, and Worker URL. To check an existing setup after a manual correction, run `make doctor` again.

## 6. Run your first scan

1. Open a **target repository** where you installed the App. Pick one with a supported dependency file such as `package-lock.json`, `go.mod`, or `requirements.txt`.
2. Make a small change on a branch and open a pull request against the default branch. A README edit is enough to trigger a scan.
3. Open the PR’s **Checks** tab and select **osv-pulse**. Look for the scan summary in **Conversation** if comments are enabled. The default policy compares the PR to its base, so existing findings on the base branch can still yield a passing PR check.

If the check is missing, open **Actions** in the private runner repository, usually `osv-pulse-runner`. If a scan run appears, open it and inspect the first failing step. If no run appears, confirm that the App installation includes both the target and runner repositories, then run `make doctor` from your local clone.

After the first scan, **All repositories** covers newly created repositories in the same account automatically. If you chose **Only select repositories**, add each new target to the same App installation. Target repositories use the shared runner and can optionally set a policy in `.osv-pulse.yml`. To enforce a passing check before merge, see [Branch protection](#branch-protection).

To check that the Worker is reachable without opening a PR:

```bash
GITHUB_WEBHOOK_SECRET=<your-secret> \
  scripts/send-test-webhook.sh https://osv-pulse.<subdomain>.workers.dev
```

The secret is in `~/.config/osv-pulse/setup.json` if you need it again.

For manual setup, run `openssl rand -hex 32` and use the same generated value in the GitHub App’s **Webhook secret** field and the Worker’s `GITHUB_WEBHOOK_SECRET` secret. Bootstrap configures this automatically. For an existing deployment, sign test deliveries with its current secret.

If you want to see the scanner working before any of this, skip to [Local scans](README.md#run-it-locally).

## Branch protection

The check fails when blocking findings exist, but GitHub still allows the merge unless you require the check. In the repository settings go to **Branches → Branch protection rules → Require status checks to pass** and select `osv-pulse`.

Which findings block is controlled by `.osv-pulse.yml`. See [the policy templates](templates/README.md).

## Security note

### Where bootstrap stores secrets

| Location | What is stored there |
| --- | --- |
| Your computer, `~/.config/osv-pulse/setup.json` | App ID, original private key in PEM format, webhook secret, and setup metadata. The file lives outside the checkout and is written with permissions `0600`. |
| Cloudflare, **Worker → Settings → Variables and Secrets** | `GITHUB_WEBHOOK_SECRET`, `GITHUB_APP_ID`, `GITHUB_PRIVATE_KEY` (converted to PKCS#8), `RUNNER_OWNER`, and `RUNNER_REPO`. |
| GitHub, **private runner → Settings → Secrets and variables → Actions** | `OSV_PULSE_APP_ID` and `OSV_PULSE_PRIVATE_KEY`. |
| GitHub App settings | The matching webhook URL and webhook secret. Downloaded PEM files stay wherever your browser saved them. |

Bootstrap saves the PEM contents in the setup file and leaves the downloaded PEM at its original path. The repository's [Git ignore rules](.gitignore) exclude `*.pem` anywhere in the checkout and `worker/.dev.vars`. Git ignore rules do not protect files already tracked. The tracked [`.dev.vars.example`](worker/.dev.vars.example) contains placeholders for local Worker development.

The App needs `Contents: Read & write` for dispatch to the runner. The runner uses the App to check out target repositories. Installation tokens are short-lived and scoped to a single repository.

## Troubleshooting

### Bootstrap stopped while setting Actions secrets

If bootstrap reports that the Worker secrets were set before stopping, you can finish using the existing App and runner repository. In the App's GitHub settings, generate and download an additional private key. Keep the original key active because the Worker uses it. From your terminal, set the two runner secrets using the existing App ID and the path to the downloaded key:

```bash
printf '%s' 'YOUR_APP_ID' | gh secret set OSV_PULSE_APP_ID -R OWNER/RUNNER_REPO
gh secret set OSV_PULSE_PRIVATE_KEY -R OWNER/RUNNER_REPO < /path/to/downloaded-key.pem
```

In GitHub, install the App on the runner and your target repository, then open a test PR. The interrupted run may have stopped before saving the local setup file that `make doctor` requires.

| Problem | Fix |
| --- | --- |
| `gh: not authenticated` | Run `gh auth login` with `repo` and `read:org`. |
| `wrangler: not authenticated` | Run `npx wrangler login` from `worker/`. |
| Name already taken | Re-run with `--app-name osv-pulse-<something>`. |
| Callback never arrives | Paste the full redirect URL from the browser address bar when asked. |
| `App is not installed on <owner>` | Install from the URL the script printed, then press Enter again. |
| `app_not_installed_on_runner` in Worker logs | The App installation must include the runner repo. Reinstall with that repo selected. |
| Webhook signature check fails | Check Worker reachability and confirm that the Worker, App, and local setup state use the same webhook secret. |
| Webhook signature check reports HTTP 403 | Check Cloudflare access rules for the webhook URL. |
| No check appears on the PR | Confirm the App is installed on that repository. Check the runner's Actions tab for the scan. |
| No PR comment appears | Fresh bootstrap requests **Issues: Read & write** in the App registration. For an existing App, check that permission and approve any pending permission change on its installation. Run `make doctor` to check the grant. The target policy must also enable `on.pull_request.comment`. |
