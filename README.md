# Hive Commons Infra

Shared CI workflows, Prow configuration, and org automation for the **Hive Commons**
(`hivecommons`) GitHub org — the umbrella org for the hive project. The hive codebase
itself lives in [`hivecommons/hive`](https://github.com/hivecommons/hive); this repo
bootstraps the org-level infrastructure that `hivecommons` repos share.

The contents are seeded from [`kubestellar/infra`](https://github.com/kubestellar/infra)
(Apache-2.0) and adapted for this org. Each workflow file carries an attribution header
noting its origin and any changes made.

## Layout

| Path | Contents |
|---|---|
| `.github/workflows/` | Reusable (`workflow_call`) workflows for repos in this org |
| `prow/` | Prow topology documentation and the prepared config patches for onboarding `hivecommons` onto the existing Prow instance |
| `LICENSE` | Apache-2.0 (matches kubestellar) |

## Reusable workflows

Call them from any repo in the org, e.g.:

```yaml
jobs:
  stale:
    uses: hivecommons/infra/.github/workflows/reusable-stale.yml@main
```

| Workflow | What it does | Adapted? |
|---|---|---|
| `reusable-copilot-dco.yml` | Sets the `dco` commit status to success and swaps `dco-signoff` labels on Copilot-authored PRs (Prow's `dco` plugin cannot trust apps) | Yes — DCO link now points at the calling repo's `CONTRIBUTING.md` |
| `reusable-close-linked-issues.yml` | Closes same-repo issues referenced by merged PRs that target non-default branches, with dry-run support | Yes — Hive Commons-specific release-branch issue hygiene |
| `reusable-copilot-automation.yml` | Full Copilot PR processing: DCO override, `copilot` label, removes blocking labels | Yes, `actions/github-script` pinned to a commit SHA |
| `reusable-ai-fix.yml` | Assigns the Copilot coding agent to issues labeled `ai-fix-requested` + `triage/accepted`; links resulting PRs back to the issue | Yes, `actions/github-script` pinned to a commit SHA in both jobs |
| `reusable-stale.yml` | Marks issues stale after N days (default 90) and closes after N more; PRs exempt | No (verbatim) |
| `reusable-scorecard.yml` | OpenSSF Scorecard analysis, SARIF upload to code scanning | No (verbatim) |
| `reusable-spellcheck.yml` | Markdown spellcheck (`rojopolis/spellcheck-github-actions`), configurable config path | No (verbatim) |
| `reusable-image-scanning.yml` | Builds the repo's Dockerfile and scans it with Trivy, SARIF upload | No (verbatim) |
| `reusable-add-help-wanted.yml` | Adds `help wanted` to unassigned issues that lack help labels | No (verbatim) |
| `reusable-label-helper.yml` | Validates `/kind` and `/area` comment commands; handles `/help-wanted`, `/good-first-issue` | Yes — default `valid_areas` list replaced with Hive-oriented areas; the comment author must be an admin or write collaborator |
| `reusable-assignment-helper.yml` | Replies to natural-language "assign me" comments with the `/assign` slash-command hint | Yes — KubeStellar resource links removed |
| `reusable-greetings.yml` | Welcomes first-time issue/PR authors (message overridable via inputs) | Yes — default messages rewritten for Hive Commons |
| `reusable-feedback.yml` | Thank-you comment on merged PRs with a feedback link | Yes — defaults to the org discussions page |
| `reusable-pr-verifier.yml` | Runs the PR verifier image (title/description conventions) on pull requests; dependabot PRs skipped | Yes — verifier image re-homed to `ghcr.io/hivecommons` |
| `reusable-ci-rerun-request.yml` | Re-runs the failed jobs of an open pull request's red CI run when the hive asks, so the hive's App needs no Actions write | Yes, written for hivecommons/hive |
| `reusable-ai-credit-check.yml` | Fails a pull request when a commit message credits an AI tool, and prints the commands that remove the line | Yes, uses the matcher of hivecommons/hive |


### Close linked issues on release branches

Add this thin caller workflow to a repository that merges fixes into release branches:

```yaml
name: Close linked issues

on:
  pull_request:
    types: [closed]

permissions:
  contents: read
  issues: write
  pull-requests: read

jobs:
  close-linked-issue:
    uses: hivecommons/infra/.github/workflows/reusable-close-linked-issues.yml@main
```

Set `with: { dry_run: true }` to log the same-repo issues that would be closed without updating them.

### CI re-runs the hive asks for

Every repository the hive works on carries this caller as
`.github/workflows/ci-rerun-request.yml`. The hive looks for that file name; where
it is missing, a person has to re-run flaky or cut-off CI.

```yaml
name: CI rerun request

# The hive asks for a re-run of failed CI jobs with a repository_dispatch event.
# All checks are in the reusable workflow. To bump it, set the sha to a newer
# commit of hivecommons/infra main; nothing else here changes.
on:
  repository_dispatch:
    types: [hive.ci-rerun.v1]

permissions: {}

jobs:
  rerun:
    permissions:
      actions: write
      pull-requests: read
    uses: hivecommons/infra/.github/workflows/reusable-ci-rerun-request.yml@<commit sha> # main
    with:
      pr: ${{ github.event.client_payload.pr }}
      head_sha: ${{ github.event.client_payload.head_sha }}
      run_id: ${{ github.event.client_payload.run_id }}
```

A run that failed or timed out gets only its failed jobs re-run. A run that was
cancelled or went stale has no failed job, so all of it is re-run.

Pin a full commit sha, not `@main`: this job may re-run workflows, so a change here
should reach a repository only through a pull request there.

### AI credit lines in commit messages

This project does not land credit lines for AI tools, such as a `Co-Authored-By`
naming one or "Generated with ...". A squash merge copies them onto the default
branch. Every repository that takes pull requests carries this caller as
`.github/workflows/ai-credit-check.yml`:

```yaml
name: AI credit check

# Fails when a commit message credits an AI tool. The rules are in the reusable
# workflow. To bump it, set the sha to a newer commit of hivecommons/infra main.
on:
  pull_request:
    # edited: a new base branch changes which commits are read.
    types: [opened, synchronize, reopened, edited]

permissions: {}

jobs:
  ai-credit:
    permissions:
      contents: read
    uses: hivecommons/infra/.github/workflows/reusable-ai-credit-check.yml@<commit sha> # main
```

The check appears as `ai-credit / No AI credit lines in commits`.

There is one list of what counts as a credit line: `bin/lib/ai-trailers.sh` in
hivecommons/hive. The reusable workflow runs that file at a pinned commit. When the
list changes there, move the pin here, then the pins of the callers.

## Not yet migrated

Still living in their kubestellar counterparts; migrate when needed:

- **Workflow distribution** — `kubestellar/infra` has a `sync-workflows.yml` +
  `caller-workflows/` mechanism that pushes thin caller stubs to every repo in the org
  (requires a `WORKFLOW_SYNC_TOKEN` org secret). Not migrated yet; hivecommons repos
  should call the reusable workflows here directly until the org is big enough to warrant
  it.
- **Org workflow templates** — `kubestellar/.github` `workflow-templates/` (starter
  CI/CD, release automation, security scan templates). The
  [`hivecommons/.github`](https://github.com/hivecommons/.github) repo exists (profile
  README, code of conduct, security policy, governance) but does not carry
  `workflow-templates/` yet.
- **Prow cluster manifests and images** — `kubestellar/infra` `clusters/`, `images/`,
  `iac/`. The Prow instance itself remains operated from `kubestellar/infra`; this repo
  only documents onboarding (see [`prow/`](prow/)).
- **Prow config source of truth** — remains `kubestellar/infra` `prow/`
  (`config-updater` is bound to that repo). The patches in [`prow/`](prow/) are applied
  *there*, not here.

## Not applicable (kubestellar-specific, intentionally left out)

- `docs-link-checker.yml`, `broken-links-crawler` — kubestellar website/docs link checks.
- `docs-gen-and-push.yml`, `check-docs-pr-preview.yml` — kubestellar docs pipeline.
- `goreleaser.yml`, `golangci-lint.yml`, e2e/integration test workflows in
  `kubestellar/kubestellar` — repo-local, not reusable (`workflow_call`) workflows.
- `create-our-meeting-bi-weekly.yml`, `ocp-self-runner.yml`,
  `test-demo-env-creation-script.yml` — kubestellar community/infra specifics.

## License

Apache-2.0. Portions copyright the KubeStellar Authors.

<!-- prow e2e check 2026-09-01 -->
