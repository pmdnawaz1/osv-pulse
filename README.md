# osv-pulse

**Check your dependencies for known vulnerabilities on every pull request — without adding a workflow file to every repository.**

`osv-pulse` is one GitHub App plus one small Cloudflare Worker and one private GitHub Actions repository. Install the app on your organization and every repository gets dependency checks on pull requests. There is nothing to copy into each project, and no server to keep running.

The actual scanning is done by [Google's OSV-Scanner](https://github.com/google/osv-scanner).

---

## What you get

- **One install, every repository.** Install the GitHub App once. New repositories are covered automatically.
- **Checks and a PR comment where you already work.** Results appear as a GitHub check on the pull request, as a summary comment in the conversation, and as comments on the exact line of the lockfile when OSV-Scanner can provide one. The summary comment is updated on each push instead of creating a new one every time.
- **No noise about old problems.** By default a pull request only fails if it introduces a vulnerability that was not there before.
- **Rules per repository.** Add an optional `.osv-pulse.yml` to change triggers, set a severity level, or ignore a specific advisory for a limited time.
- **Nothing runs from your project.** Only dependency files are read. No install scripts, no build steps, no code from the repository is executed.
- **Very low running cost.** The Worker has no server to manage and the scan job only runs when something happens.

---

## How it works

```
  Pull request / push / merge
             |
             v
     +-------------------+
     | Cloudflare Worker |   Checks the webhook signature and
     |  (this repo,      |   forwards the important details to
     |   worker/)        |   one runner repository.
     +---------+---------+
               |
               |  repository_dispatch
               v
     +-------------------+
     | Private runner    |   Checks out the commit, reads
     | repository        |   .osv-pulse.yml, runs OSV-Scanner,
     | (runner/)         |   and publishes a check.
     +---------+---------+
               |
               |  GitHub Checks API
               v
     +-------------------+
     |   Pull request    |   Pass / fail check, summary table,
     |   check + lines   |   and inline annotations.
     +-------------------+
```

In more detail:

1. GitHub sends a webhook when a pull request is opened or updated, when it is merged, or when code is pushed.
2. The Worker checks the signature using your webhook secret. If it does not match, the request is rejected. It then sends a small JSON message to the runner repository.
3. The runner job creates a GitHub token that only works for that one repository, checks out the commit, and reads its `.osv-pulse.yml` if there is one.
4. For pull requests, the job also checks out the base commit and compares the two scans. Findings that already existed on the base commit are not counted.
5. The job publishes a check with a summary table and up to 50 line annotations.

---

## Set it up

Run `make bootstrap` from your local clone of **osv-pulse**. It deploys the Worker, configures the GitHub App, prepares the private runner, sets the secrets, and runs the health checks. Start with the [Quickstart](QUICKSTART.md) to prepare your computer and sign in to GitHub and Cloudflare.

```bash
git clone https://github.com/pmdnawaz1/osv-pulse.git
cd osv-pulse
make worker-deps
(cd worker && npx wrangler login)
make bootstrap
```

For a fresh setup, approve **Create GitHub App** in the browser, then install the App on the private runner and the repositories you want to scan. For an existing App, choose **Use an existing GitHub App?** in bootstrap. At the private-key prompt, enter the downloaded file path, for example `~/Downloads/osv-pulse.private-key.pem`. See [how to reuse an existing App](QUICKSTART.md#reuse-an-existing-github-app).

Bootstrap runs the same checks as `make doctor`. You can run `make doctor` again later to check the webhook signature, App installation, runner files, and secrets.

Run `make bootstrap ARGS="--verbose"` to see tool progress, timings, and exit codes.

Bootstrap saves App credentials in `~/.config/osv-pulse/setup.json` outside the checkout with permissions `0600`. It also configures Cloudflare Worker secrets and GitHub Actions secrets in the private runner. Git ignores local `*.pem` files and `worker/.dev.vars`. See [where bootstrap stores secrets](QUICKSTART.md#where-bootstrap-stores-secrets) for the full mapping.

The App needs these permissions: `Contents: Read & write`, `Checks: Read & write`, `Pull requests: Read-only`, and `Issues: Read & write`. It subscribes to `Pull request` and `Push`.

### Run your first scan

Open a pull request in a **repository you want to scan** that has a supported dependency file, such as `package-lock.json`, `go.mod`, or `requirements.txt`. A small README edit is enough to trigger the scan. Look for **osv-pulse** in the PR’s **Checks** tab and the summary in **Conversation** if comments are enabled. If the check is missing, look for the scan run under **Actions** in the private runner repository. [First-scan walkthrough](QUICKSTART.md#6-run-your-first-scan)

To try the scanner before setting anything up, run `make install-scanner` then `make local-scan ARGS="--repo /path/to/a/repo"`.

---

## Configuration

Configuration is optional. Without a config file the defaults are:

| Setting | Default |
| --- | --- |
| Pull requests (`opened`, `synchronize`, `reopened`) | On, new findings only |
| Merged pull requests | On, full repository scan |
| PR summary comment | On, one comment updated on each push |
| Direct pushes | Off |
| Severity that fails a check | `HIGH` and above |
| Block merging | Yes |

To change this, add `.osv-pulse.yml` to the root of a repository. Start by copying [`osv-pulse.example.yml`](osv-pulse.example.yml).

```yaml
version: 1

on:
  pull_request:
    enabled: true
    diff_only: true        # only count vulnerabilities added by this PR
    comment: true          # post/update a summary comment in the PR
  merge:
    enabled: true
  push:
    enabled: false
    branches: [main]       # empty list means every branch

policy:
  fail_on_severity: HIGH   # LOW | MEDIUM | HIGH | CRITICAL | NONE
  block_merge: true        # false = report but never fail the check
  ignore_cves:
    - id: GHSA-xxxx-xxxx-xxxx
      reason: "Not used by our runtime; upgrade planned for Q4"
      expires: "2026-12-31"
    - CVE-2024-12345       # short form

scan:
  paths: ["."]
  exclude_paths: ["test/**", "examples/**"]
```

### When is a pull request blocked?

Ready-to-copy presets are in [`templates/`](templates/README.md). A merge is blocked only
when **all** of these hold:

1. The `pull_request` trigger is enabled.
2. The finding is counted — with `diff_only: true`, pre-existing findings are excluded, and `ignore_cves` removes matching advisories.
3. Its severity is at or above `policy.fail_on_severity`. Advisories with no severity label count as blocking.
4. `policy.block_merge: true`.
5. Your branch protection rule requires the `osv-pulse` check to pass. Without that rule, the check can show as failed but GitHub still allows the merge.

`block_merge: false` publishes a `neutral` check instead of a failing one, so nothing is blocked.

### A few things worth knowing

- **New vs. all findings.** With `diff_only: true`, the runner scans the pull request commit and the base commit, then reports only findings that are not in the base scan. Set it to `false` if you want to see everything.
- **PR comment.** `on.pull_request.comment: false` turns off the conversation comment. The check and the inline annotations are unaffected. If the App has not been granted `Issues: Read & write`, the runner logs a warning and skips the comment; it does not fail the check. The comment links to the runner job where `findings.csv` is uploaded as an artifact; viewing it requires access to the private runner repository.
- **Severity levels.** A finding blocks the check when its severity is at or above `fail_on_severity`. Use `NONE` to report findings without ever blocking. If a vulnerability has no usable severity label, it is treated as blocking so it is not missed.
- **Warnings only.** `block_merge: false` publishes a `neutral` check instead of a failing one. The summary still lists everything that was found.
- **Ignored advisories.** `ignore_cves` matches the advisory ID and all of its aliases, so you can list a `CVE-...` even if OSV reports it as a `GHSA-...`. An `expires` date is a safety net: after that date the ignore stops working. Dates use `YYYY-MM-DD`.
- **Paths and excludes.** `scan.paths` accepts files or directories. Directories are searched recursively. `exclude_paths` entries are passed to OSV-Scanner as glob patterns; `test/**` also matches nested `test` directories.
- **Line annotations.** GitHub receives at most 50 annotations per check. The summary always lists every finding.

There is a [JSON Schema](osv-pulse.schema.json) for editors. Add this to the top of a local copy if you want autocomplete:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/YOUR-ORG/osv-pulse/main/osv-pulse.schema.json
```

---

## Run it locally

Everything can be run on your own machine without GitHub.

```bash
make setup              # .dev.vars, Python virtual environment, PyYAML
make install-scanner    # pinned osv-scanner binary in ./bin
make worker-deps        # npm packages for the Worker
make test               # all tests
```

### Scan a repository

```bash
make local-scan ARGS="--repo /path/to/a/repo"
```

Useful options:

```bash
# Report only what a pull request would add
make local-scan ARGS="--repo . --diff-against ../main-checkout"

# Machine-readable output for other tools
make local-scan ARGS="--repo . --format json --output report.json"

# Try a config file without scanning
make local-scan ARGS="--repo . --config ./my-rules.yml --check-config"

# Report but do not fail
make local-scan ARGS="--repo . --warn-only"
# or
make local-scan ARGS="--repo . --fail-on CRITICAL"
```

Exit codes: `0` = no blocking findings, `1` = blocking findings, `2` = the scan could not run.

The local command uses the repository's own `.osv-pulse.yml`. `--config` replaces it, and `--fail-on` / `--warn-only` change the policy for that run only.

### Run the Worker locally

Use `worker/.dev.vars.example` for local Worker development. Deployments use the secrets bootstrap configures in Cloudflare.

```bash
cp worker/.dev.vars.example worker/.dev.vars
openssl rand -hex 32
```

Paste the generated value into `GITHUB_WEBHOOK_SECRET` in `worker/.dev.vars`. For actual GitHub deliveries, use the same value in the GitHub App’s **Webhook secret** field. Bootstrap sets the deployed secret automatically.

```bash
make worker-dev
```

In a second terminal:

```bash
scripts/send-test-webhook.sh http://127.0.0.1:8787
```

The Worker only forwards valid signatures. If you see `invalid_signature`, check that the secret in `.dev.vars` matches the one used by `send-test-webhook.sh`.

### Send a webhook from GitHub during development

[smee.io](https://smee.io) gives you a public URL that forwards requests to your machine:

```bash
npx smee -u https://smee.io/YOUR-CHANNEL -t http://127.0.0.1:8787
```

Use the smee URL as the App's webhook URL while developing.

---

## Commands

Run `make help` to see this list in your terminal.

| Command | What it does |
| --- | --- |
| `make setup` | Create local config files and a Python environment |
| `make install-scanner` | Download and verify a pinned OSV-Scanner binary |
| `make worker-deps` | Install Worker npm packages |
| `make worker-dev` | Start the Worker locally |
| `make worker-test` | Run Worker tests |
| `make runner-test` | Run runner tests |
| `make test` | Run all tests |
| `make check` | Type-check and run all tests |
| `make local-scan ARGS="..."` | Run a scan on this machine |
| `make send-test-webhook` | Send a signed sample webhook |
| `make deploy` | Deploy the Worker with Wrangler |

---

## Example projects

`example-projects/` contains small fixtures with known vulnerable dependency versions, plus
generated reports:

- `findings.csv` — one row per finding
- `findings.json` — full scan data
- `findings/` — one document per advisory

The reports come from real OSV-Scanner runs against the fixtures. See
[`example-projects/README.md`](example-projects/README.md) for the details and regeneration command.

## Security notes

- The Worker checks every webhook signature before doing anything else.
- The token used by the runner is created for a single repository and expires when the job finishes.
- The runner never installs or builds code from the repository it scans. OSV-Scanner only reads lockfiles and manifests.
- The OSV-Scanner binary is downloaded from the official release and checked against the published SHA-256 checksum.
- Keep the runner repository private so scan summaries are not visible outside your organization.
- The Worker signs a short-lived JWT with the App private key and mints a token scoped to the runner repository only. There is no long-lived personal access token.
- The App has `Contents: Read & write` rather than read-only so the Worker can start the job and the runner can check out code. A stolen private key would allow writes, so it is kept in Worker secrets and a local `0600` file, never in git.

---

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| `invalid_signature` from the Worker | The webhook secret in the App and in `GITHUB_WEBHOOK_SECRET` differ. Re-sign with `scripts/send-test-webhook.sh` to confirm. |
| Webhook times out or never arrives | Check the App's Webhook URL and recent deliveries in GitHub App settings. |
| No check appears on the PR | Confirm the App is installed on that repository and that both `Pull request` and `Push` events are subscribed. Check the runner job in Actions. |
| Check says "Scan skipped by configuration" | That trigger is disabled in the repository's `.osv-pulse.yml` (or the default for pushes). |
| Runner fails at token creation | `OSV_PULSE_APP_ID` or `OSV_PULSE_PRIVATE_KEY` is missing or wrong in the runner repository. |
| No PR comment appears | Check `on.pull_request.comment` and make sure the App has `Issues: Read & write`. The runner log says which one is missing. |
| Runner says "missing or invalid headSha" | The webhook was not from GitHub, or it was edited. Re-install the App and let GitHub send a fresh event. |
| `app_not_installed_on_runner` in Worker logs | The App is not installed on the account that owns the runner repo, or the installation excludes that repo. Run `make doctor`. |
| "No dependency files were found" | The repo has no supported lockfile in the scanned paths, or `scan.paths` points somewhere else. |
| Findings show as `UNKNOWN` severity | The advisory has no severity label we can read. They block by default; set `fail_on_severity: NONE` to change that. |

`npx wrangler tail` shows Worker requests. The runner's Actions log prints the scan command output and the full summary.

---

## Project layout

```
worker/                  Cloudflare Worker (signature check + dispatch)
  src/                   Source files
  test/                  Unit tests
runner/                  Files pushed to the private runner repository
  .github/workflows/     The Actions workflow
  osv_pulse/             Config parsing, scanning, checks, local CLI
  tests/                 Unit tests
scripts/                 bootstrap, doctor, local scans, sample webhooks
examples/                Sample webhook payloads
example-projects/        Test fixtures and generated findings
templates/               Ready-to-copy policy files
QUICKSTART.md            One-command setup guide
osv-pulse.example.yml    Config file to copy into a repository
osv-pulse.schema.json    Editor autocomplete schema
```

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Bug reports and small pull requests are welcome.

## License

Apache-2.0. See [LICENSE](LICENSE).
