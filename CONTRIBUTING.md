# Contributing

Thanks for helping out. This document covers the practical details.

## Getting set up

```bash
git clone https://github.com/pmdnawaz1/osv-pulse.git
cd osv-pulse
make setup
source .venv/bin/activate
make worker-deps
make install-scanner
make check
```

For a real installation, `make bootstrap` sets everything up and `make doctor` checks it. See [QUICKSTART.md](QUICKSTART.md).

You need Python 3.10+, Node.js 24 LTS, and `curl`. `make setup` creates a `.venv`, installs PyYAML, and copies the local Worker env template if needed.

## Before opening a pull request

```bash
make check
```

That runs the Worker type checker and tests for the Worker, runner, and setup scripts. Tests live in `worker/test/`, `runner/tests/`, and `scripts/tests/`.

## Style

- Plain names and short comments. Avoid internal slang in code and docs.
- TypeScript in `worker/src/`, Python in `runner/osv_pulse/`.
- Python code targets 3.10+ and uses the standard library where practical. PyYAML is the only runtime dependency.
- Keep the Worker stateless. It should never read a target repository or keep state between requests.
- Keep the runner's inputs in environment variables so the CLI and the Actions job share the same code path.

## Trying a change end to end

Generate a local webhook secret with `openssl rand -hex 32` and paste it into `GITHUB_WEBHOOK_SECRET` in `worker/.dev.vars`. The test script reads it from that file.

```bash
make worker-dev
```

In another terminal:

```bash
scripts/send-test-webhook.sh http://127.0.0.1:8787 examples/pr-opened.json ping
```

The signed ping verifies the local Worker accepts the request. To exercise the live path, use a test App and runner, open a PR in a test target, and confirm the runner job, the target's check, and its Conversation comment. Also verify a direct push with the push trigger enabled. [First-scan walkthrough](QUICKSTART.md#3-run-your-first-scan)

For scanner-only testing, use the local CLI against a test repository:

```bash
make local-scan ARGS="--repo /path/to/test-repo --format json"
```

## Reporting a problem

Include the trigger (pull request, merge, or push), the Worker response if you have it, and the runner job log with secrets removed. A sample `.osv-pulse.yml` helps too.

## Edit the documentation site

Edit the pages in `docs/` and add new pages to `docs/docs.json`. Use standard Markdown in the MDX files so both Mintlify and the GitHub Pages build can render them. Link to documentation pages with their root-relative slug, such as `/first-scan`. The Pages builder rewrites those links for the project subdirectory.

For a Mintlify preview, run `cd docs && npx mint dev`. To test the static build locally:

```bash
python -m pip install -r docs/requirements-pages.txt
python scripts/build_docs.py --out /tmp/osv-pulse-docs
```

Changes to the docs on `main` deploy through the **Deploy documentation to GitHub Pages** workflow. GitHub Pages uses Zensical to render the shared Mintlify-compatible source. [Published documentation](https://pmdnawaz1.github.io/osv-pulse/)

## Publishing a release

Update `runner/osv_pulse/release.json` with the next `MAJOR.MINOR.PATCH` version. The Worker and runner both read this file. Merge the version change and wait for the checks to pass on that commit. Tag that exact commit with the same version and push the tag. For version `1.1.0`, replace `TESTED_COMMIT_SHA` with that commit's SHA:

```bash
git tag v1.1.0 TESTED_COMMIT_SHA
git push origin v1.1.0
```

The source repo's **Publish osv-pulse release** workflow checks that the tag matches the version and publishes generated release notes. To roll out the release, deploy the Worker and merge a runner update PR from the tagged checkout. [Release notifications and rollout](QUICKSTART.md#versions-and-release-notifications)
