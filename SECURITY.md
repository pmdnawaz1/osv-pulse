# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Email the maintainers privately with:

- what you found and what an attacker could do,
- the version or commit you tested,
- steps to reproduce, if you can share them.

You should get a reply within a few days.

## What is in scope

- Signature checking in the Cloudflare Worker
- Token handling in the runner repository
- Any path where code from a scanned repository could be executed
- The checksum check when downloading OSV-Scanner

## What is out of scope

- Vulnerabilities in dependencies reported by OSV-Scanner (report those to the package maintainers)
- GitHub or Cloudflare service issues
- Self-hosted runner configuration outside this project

## Design notes

The Worker only accepts requests with a valid GitHub HMAC signature. It signs a short-lived JWT with the GitHub App private key and mints a token scoped to the runner repository. The runner creates a token for one repository per job and never checks out the runner repository with credentials from the target. Repository code is only read as files; no install or build scripts are run.

The App requests **Contents: Read and write** for dispatch, **Checks: Read and write** to publish results, **Pull requests: Read-only** for PR events, and **Issues: Read and write** to post PR summary comments. `make doctor` checks the App registration, the installation's granted permissions, and whether the Worker accepts a signed ping.

The App private key is stored in Cloudflare Worker secrets, private runner Actions secrets, and `~/.config/osv-pulse/setup.json` with permissions `0600`. Git ignores local PEM files and `worker/.dev.vars`. Protect the private runner because its logs and artifacts may contain dependency details from target repositories. Release notices use the private runner's own GitHub Actions token. [Secret storage](QUICKSTART.md#where-bootstrap-stores-secrets)
