# Worker

A small [Cloudflare Worker](https://developers.cloudflare.com/workers/) that receives GitHub webhooks and starts a scan job in one runner repository.

It does three things:

1. Checks the `x-hub-signature-256` header against the raw request body.
2. Decides whether the event needs a scan (new/updated/merged pull request, or push).
3. Sends a `repository_dispatch` event to the runner repository with the repository name, commit SHA, and trigger type.

The private runner reads the target repository and publishes the result. The Worker only routes the event. [Runner guide](../runner/README.md)

## Files

| File | Purpose |
| --- | --- |
| `src/index.ts` | Request handling |
| `src/lib/signature.ts` | HMAC verification |
| `src/lib/events.ts` | Turns a webhook into a scan request |
| `src/lib/dispatch.ts` | Calls the GitHub API |
| `wrangler.toml` | Cloudflare settings |
| `.dev.vars.example` | Template for local secrets |

## Configuration

Bootstrap uploads these values to Cloudflare:

| Name | Meaning |
| --- | --- |
| `GITHUB_WEBHOOK_SECRET` | The secret configured on the GitHub App |
| `GITHUB_APP_ID` | GitHub App ID |
| `GITHUB_PRIVATE_KEY` | GitHub App private key in PKCS#8 PEM form. Bootstrap converts the GitHub-provided key before uploading it. |
| `RUNNER_OWNER` | Organization or user that owns the runner repository |
| `RUNNER_REPO` | Runner repository name |

`make bootstrap` sets all five. The Worker signs a JWT with the App key, finds the installation for the runner repository, and mints a token scoped to that repository before sending the dispatch.

The deployed Worker and runner use `osv-pulse-scan` as the event name. If you change `DISPATCH_EVENT_TYPE` in `wrangler.toml`, update the event name in the runner workflow to match.

## Update or check the deployed Worker

From the source checkout, run `make deploy`. Open `https://YOUR-WORKER/health` to confirm the Worker responds and view its release version. For a signed probe that starts no scan, run `make doctor` from the checkout that ran bootstrap. To update the runner files separately, run `make update-runner` and merge the resulting PR.

## Local development

Run these commands from `worker/`. The template is for Wrangler's local runtime. Bootstrap provisions the deployed Worker directly and saves its retry state outside the checkout. See [where bootstrap stores secrets](../QUICKSTART.md#where-bootstrap-stores-secrets).

```bash
npm ci
test -f .dev.vars || (umask 077 && cat .dev.vars.example > .dev.vars)
openssl rand -hex 32
```

Paste the generated value into `GITHUB_WEBHOOK_SECRET` in `.dev.vars`. For a signed local ping, the other template values can stay as placeholders. For a full dispatch test, fill in the test App ID, its PKCS#8 PEM private key, and an installed test runner. If GitHub sends webhooks directly to your test setup, its webhook secret must match the value in `.dev.vars`.

```bash
npm run dev
```

From the repository root in a second terminal, send a signed ping:

```bash
scripts/send-test-webhook.sh http://127.0.0.1:8787 examples/pr-opened.json ping
```

The ping returns `{"ok":true,"ignored":"ping"}`. The script's default event is `pull_request`, which tries to dispatch a scan. `GET /health` reports service status and release version.

## Checks and tests

```bash
npm run typecheck
npm test
```
