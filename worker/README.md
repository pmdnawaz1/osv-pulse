# Worker

A small [Cloudflare Worker](https://developers.cloudflare.com/workers/) that receives GitHub webhooks and starts a scan job in one runner repository.

It does three things:

1. Checks the `x-hub-signature-256` header against the raw request body.
2. Decides whether the event needs a scan (new/updated/merged pull request, or push).
3. Sends a `repository_dispatch` event to the runner repository with the repository name, commit SHA, and trigger type.

It does not read the target repository and does not store anything.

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

Secrets (set with `wrangler secret put NAME`):

| Name | Meaning |
| --- | --- |
| `GITHUB_WEBHOOK_SECRET` | The secret configured on the GitHub App |
| `GITHUB_APP_ID` | GitHub App ID |
| `GITHUB_PRIVATE_KEY` | GitHub App private key in PKCS#8 PEM form. Bootstrap converts the GitHub-provided key before uploading it. |
| `RUNNER_OWNER` | Organization or user that owns the runner repository |
| `RUNNER_REPO` | Runner repository name |

`make bootstrap` sets all five. The Worker signs a JWT with the App key, finds the installation for the runner repository, and mints a token scoped to that repository before sending the dispatch.

One non-secret variable lives in `wrangler.toml`: `DISPATCH_EVENT_TYPE` (default `osv-pulse-scan`). The runner workflow listens for this value.

## Local development

Run these commands from `worker/`. The template is for Wrangler's local runtime. Bootstrap provisions the deployed Worker directly and saves its retry state outside the checkout. See [where bootstrap stores secrets](../QUICKSTART.md#where-bootstrap-stores-secrets).

```bash
npm ci
cp .dev.vars.example .dev.vars
openssl rand -hex 32
```

Paste the generated value into `GITHUB_WEBHOOK_SECRET` in `.dev.vars`. If the Worker receives real GitHub deliveries, use the same value in the App’s **Webhook secret** field. Get the private key from the GitHub App and convert it to PKCS#8 before adding it to `.dev.vars`.

```bash
npm run dev
```

Then, from the repository root:

```bash
scripts/send-test-webhook.sh http://127.0.0.1:8787
```

`GET /health` returns a small JSON response. Any other GET returns `405`.

## Checks and tests

```bash
npm run typecheck
npm test
```
