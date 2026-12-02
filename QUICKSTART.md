# Quickstart

Run setup from a local clone of **osv-pulse**. The GitHub App and private runner repository live in your GitHub account or organization. The webhook Worker lives in your Cloudflare account.

## 1. Choose where the GitHub App will live

In GitHub, choose your personal account or an organization where you can register and install GitHub Apps and create a private repository. Pick one target repository for your first scan. Sign in to the same GitHub account in the browser and the CLI. Organization owners may need to approve installation.

Bootstrap opens the GitHub App registration form after it has the Cloudflare Worker URL to use as the webhook. You approve **Create GitHub App** and **Install** in your browser during that step.

## 2. Prepare your computer

Install Git, Make, Python 3.10+, Node.js 20 or newer, OpenSSL, and the GitHub CLI. Sign in to Cloudflare in your browser so you can authorize Wrangler.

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

Nothing is changed. It prints exactly what will happen:

```
  - deploy the Worker in .../worker
  - register a private GitHub App named osv-pulse on <your-org>
  - create the private repo <your-org>/osv-pulse-runner and push the runner files
  - set the Worker secrets: GITHUB_APP_ID, GITHUB_PRIVATE_KEY, GITHUB_WEBHOOK_SECRET, RUNNER_OWNER, RUNNER_REPO
  - set the runner Actions secrets: OSV_PULSE_APP_ID, OSV_PULSE_PRIVATE_KEY
  - open the App install page and verify the installation
  - write ~/.config/osv-pulse/setup.json and run make doctor
```

## 4. Create and install the GitHub App

```bash
make bootstrap
```

It asks for confirmation, then walks through seven steps.

### What it does

1. **Deploys the Worker.** It reads the `workers.dev` URL from Wrangler's output.
2. **Configures the GitHub App.** For a fresh App, bootstrap opens a pre-filled GitHub form. You review it and click **Create GitHub App**. GitHub redirects back to the local server, and bootstrap saves the App credentials to `~/.config/osv-pulse/setup.json` (mode `0600`) before preparing the runner. Retries for the same target reuse those credentials.
3. **Prepares the runner repository.** Bootstrap initializes an empty private runner repository or reuses an existing private runner with the required files on its default branch.
4. **Sets the Worker secrets.** Webhook secret, App ID, App private key, runner owner, and runner repo name.
5. **Sets the Actions secrets.** `OSV_PULSE_APP_ID` and `OSV_PULSE_PRIVATE_KEY` in the runner repo.
6. **Opens the install page.** Choose your organization and install it on all repositories, or select both `osv-pulse-runner` and each repository you want to scan. Press Enter in the terminal when done.
7. **Runs the doctor checks.**

### Reuse an existing GitHub App

Run `make bootstrap` and answer **yes** to **Use an existing GitHub App?**. In the existing App’s settings, confirm that its webhook points to the Worker URL shown in the terminal. Generate and download an additional GitHub App private key. If you no longer have the webhook secret, generate one with `openssl rand -hex 32` and save it as the App’s **Webhook secret**. Enter the App ID, downloaded PEM path, and matching webhook secret when prompted. Bootstrap verifies the key and App ownership before uploading the secrets and reuses a populated runner if it has the required files.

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
PASS  Runner repo access: the App can reach the runner repo
PASS  Runner repository: my-org/osv-pulse-runner exists and is private
PASS  Runner files: workflow and scanner code are present
PASS  Runner secrets: both Actions secrets are set
PASS  Worker secrets: all five Worker secrets are set
```

Use the check results to diagnose setup. To retry with saved credentials, run `make bootstrap` with the same account, runner, and Worker URL. To check an existing setup after a manual correction, run `make doctor` again.

## 6. Try it

Open a pull request in a repository where the App is installed. The same runner serves repositories with different languages, as long as OSV-Scanner recognizes their dependency manifests or lockfiles. Each repository can optionally set its own policy in `.osv-pulse.yml`. Within a minute or two you should see:

- an `osv-pulse` check on the pull request
- one summary comment in the conversation, updated on each push
- inline annotations on lockfile lines where OSV-Scanner provides them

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

The App has `Contents: Read & write` instead of read-only. The Worker needs write access to the runner repository to create the scan job, and the runner uses the same App to check out the target repository. Tokens are short-lived and scoped to one repository per run. Keep the private key out of source control; the bootstrap stores it only in the `0600` state file and in the two secret stores.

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
| No check appears on the PR | Confirm the App is installed on that repository. Check the runner's Actions tab for the scan. |
| No PR comment appears | The App needs `Issues: Read & write`, and `on.pull_request.comment` must be `true`. |
