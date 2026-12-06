# osv-pulse

**Dependency checks for multiple GitHub repositories from one GitHub App.**

[Read the documentation](https://pmdnawaz1.github.io/osv-pulse/)

Install the App on the repositories you want to scan. A Cloudflare Worker receives GitHub events, and one private GitHub Actions runner uses OSV-Scanner to scan dependency files. Each target repository can set its own policy without adding a workflow file. [OSV-Scanner](https://github.com/google/osv-scanner)

## Get started

1. From your local **osv-pulse** checkout, sign in to GitHub and Cloudflare and run `make bootstrap`. It prepares the Worker, GitHub App, and private runner. Follow the prompts in GitHub when asked. [Setup instructions](QUICKSTART.md#1-prepare-your-computer)
2. Open a PR in a **target repository** where the App is installed. A small README change is enough. Look under **Checks → osv-pulse** for the result and **Conversation** for the summary comment. [First-scan walkthrough](QUICKSTART.md#3-run-your-first-scan)
3. For logs or downloadable reports, open **Actions** in the **private runner repository**, usually `osv-pulse-runner`. [Runner guide](runner/README.md)

To scan all repos covered by the App once, choose **Yes** at bootstrap's final prompt. Choose **No** to defer it, then run `make first-scan` whenever you're ready. The command links to one private runner page for the queue and reports. [First scan across your repos](QUICKSTART.md#first-scan-across-your-repos)

Choose **All repositories** on the GitHub App installation to cover new repos in the same account automatically. With selected access, add new repos through the existing installation settings.

## Update an existing installation

| What you want to do | Command from the osv-pulse checkout |
| --- | --- |
| Diagnose setup or permissions | `make doctor` |
| Update the runner | `make update-runner`, then merge its PR in the private runner |
| Update the Cloudflare Worker | `make deploy` |
| Reconnect or repair an existing App | `make bootstrap` with the same setup |

The Worker and runner share a release number. After the release-check workflow is installed, the private runner checks daily and opens a GitHub issue when an update is available. [Versions and release notifications](QUICKSTART.md#versions-and-release-notifications)

## How it works

**Target repo event → Cloudflare Worker → private runner → target repo check.** The Worker validates the GitHub signature and sends a small request to the runner. The runner checks out the target commit, reads its policy, and scans its dependency files. For PRs, it compares against the base commit by default. It publishes a check, can add inline annotations, and posts or updates a summary comment when it has permission. [Worker guide](worker/README.md)

## Configuration

Configuration is optional. Without a config file the defaults are:

| Setting | Default |
| --- | --- |
| Pull requests (`opened`, `synchronize`, `reopened`) | On, new findings only |
| Merged pull requests | On, full repository scan |
| PR summary comment | On, one comment updated on each push |
| Direct pushes | Off |
| Severity that fails a check | `HIGH` and above |
| Policy fails the check on blocking findings | Yes. Require the check in GitHub to enforce it. |

To change this, add `.osv-pulse.yml` to the root of a repository. Copy [`osv-pulse.example.yml`](osv-pulse.example.yml) to check existing High and Critical findings on PRs, or use the example below to count only new findings.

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

GitHub blocks a merge when it requires the `osv-pulse` check and the policy causes that check to fail. Ready-to-copy presets are available. [Policy templates](templates/README.md)

For a PR vulnerability finding to fail the check:

1. The `pull_request` trigger is enabled.
2. The finding is counted — with `diff_only: true`, pre-existing findings are excluded, and `ignore_cves` removes matching advisories.
3. Its severity is at or above `policy.fail_on_severity`. Advisories with no severity label count as blocking.
4. `policy.block_merge: true`.

`block_merge: false` publishes a `neutral` check instead of a failing one, so nothing is blocked.

### A few things worth knowing

- **New vs. all findings.** With `diff_only: true`, the runner scans the pull request commit and the base commit, then reports only findings that are not in the base scan. Set it to `false` if you want to see everything.
- **PR comment.** `on.pull_request.comment: false` turns off the conversation comment. The check and the inline annotations are unaffected. If the installed App lacks **Issues: Read and write**, GitHub can reject the comment. The runner logs the error and keeps the check result. The comment links to the runner job where `findings.csv` is uploaded as an artifact; viewing it requires access to the private runner repository.
- **Severity levels.** A finding blocks the check when its severity is at or above `fail_on_severity`. Use `NONE` to report findings without ever blocking. If a vulnerability has no usable severity label, it is treated as blocking so it is not missed.
- **Warnings only.** `block_merge: false` publishes a `neutral` check instead of a failing one. The summary still lists everything that was found.
- **Ignored advisories.** `ignore_cves` matches the advisory ID and all of its aliases, so you can list a `CVE-...` even if OSV reports it as a `GHSA-...`. An `expires` date is a safety net: after that date the ignore stops working. Dates use `YYYY-MM-DD`.
- **Paths and excludes.** `scan.paths` accepts files or directories. Directories are searched recursively. Use `exclude_paths` for directories such as `test/**` or `apps/archive/**`. `test/**` also excludes nested directories named `test`.
- **Line annotations.** GitHub receives at most 50 annotations per check. The summary shows up to 25 findings. Download `findings.csv` from the runner artifact for the full reported set.

There is a [JSON Schema](osv-pulse.schema.json) for editors. Add this to the top of a local copy if you want autocomplete:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/pmdnawaz1/osv-pulse/main/osv-pulse.schema.json
```

---

## Run it locally

You can scan a checkout without setting up the GitHub App or Cloudflare Worker.

```bash
make setup
make install-scanner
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

Use `worker/.dev.vars.example` and `make worker-dev` for local Worker testing. Bootstrap configures the deployed Worker in Cloudflare. [Local Worker setup](worker/README.md#local-development)

## Commands

Run `make help` to see this list in your terminal.

| Command | What it does |
| --- | --- |
| `make bootstrap` | Set up or reconnect the GitHub App, Worker, and private runner |
| `make doctor` | Check the saved setup, permissions, and signed ping |
| `make first-scan` | Queue a baseline scan across the installed repos |
| `make update-runner` | Open a PR to update the private runner |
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
- The runner uses a short-lived token scoped to the target repository.
- The runner never installs or builds code from the repository it scans. OSV-Scanner only reads lockfiles and manifests.
- The OSV-Scanner binary is downloaded from the official release and checked against the published SHA-256 checksum.
- Keep the runner repository private so scan summaries are not visible outside your organization.
- The Worker signs a short-lived JWT with the App private key and mints a token scoped to the runner repository only. There is no long-lived personal access token.
- The App has **Contents: Read and write** so the Worker can start the job in the private runner. Protect the App key in Cloudflare, runner Actions secrets, and the local setup file. [Secret locations and Git ignore rules](QUICKSTART.md#where-bootstrap-stores-secrets)

---

## Troubleshooting

Start with `make doctor` in the local source checkout. If the PR has no check, open **Actions** in the private runner. If there is no run, find the PR event in **GitHub App settings → Advanced → Recent Deliveries** and read the response body. [Troubleshooting walkthrough](QUICKSTART.md#4-troubleshoot-a-scan)

## Project layout

```
worker/                  Cloudflare Worker (signature check + dispatch)
  src/                   Source files
  test/                  Unit tests
runner/                  Template files for the private runner repository
  .github/workflows/     Scan and release-check workflows
  osv_pulse/             Config parsing, scanning, checks, local CLI
  tests/                 Unit tests
scripts/                 Bootstrap, doctor, runner updates, and local scans
examples/                Sample webhook payloads
example-projects/        Test fixtures and generated findings
templates/               Ready-to-copy policy files
QUICKSTART.md            Setup and operations guide
osv-pulse.example.yml    Config file to copy into a repository
osv-pulse.schema.json    Editor autocomplete schema
```

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Bug reports and small pull requests are welcome.

## License

Apache-2.0. See [LICENSE](LICENSE).
