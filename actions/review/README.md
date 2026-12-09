# Apiary review

A read-only Claude worker reviews a pull request and says what it found: findings by severity, what it checked, what it could not. Design, limits and risks: [PLAN.md section 10.7](../../PLAN.md). It **never approves or merges**: it posts one comment and a commit status `apiary/review` (`success` for a plain approve, `pending` for approve-with-changes, `failure` for request-changes), and a human decides (D1, D9).

Same two-job shape as [triage](../triage/) and [plan](../plan/): the `agent` job holds the Claude token and can only read; the `post` job writes the comment and status, holds no token and trusts nothing the worker said. The rules, not the worker, decide the verdict: a blocker finding means `request-changes`, a cut-off diff is never a plain `approve`.

**The pull request is never checked out (D26).** The workflow runs on `pull_request_target`, so the workflow file, `CLAUDE.md` and hooks come from the default branch. The diff reaches the worker through the API as fenced, untrusted data. Only open, non-draft pull requests from the same repository, opened by an approver or the factory (`.apiary/hive.json`), are reviewed.

## Install in a hive

Needs the triage install first (secret `CLAUDE_CODE_OAUTH_TOKEN`, `tiers` in `.apiary/hive.json`). Then `.github/workflows/apiary-review.yml`, with both actions pinned to a full commit SHA of this repository. Do **not** add a step that checks out the pull request.

```yaml
name: Apiary review
on:
  pull_request_target:
    types: [opened, reopened, ready_for_review, synchronize]
concurrency:
  group: apiary-review-${{ github.event.pull_request.number }}
  cancel-in-progress: false
permissions: {}
jobs:
  agent:
    if: >-
      github.event.pull_request.draft == false &&
      github.event.pull_request.head.repo.full_name == github.repository &&
      github.event.pull_request.base.ref == github.event.repository.default_branch
    runs-on: ubuntu-latest
    timeout-minutes: 15
    permissions:
      contents: read
      issues: read
      pull-requests: read
    outputs:
      model: ${{ steps.review.outputs.model }}
      run: ${{ steps.review.outputs.run }}
      result: ${{ steps.review.outputs.result }}
      started: ${{ steps.review.outputs.started }}
      ended: ${{ steps.review.outputs.ended }}
      head-sha: ${{ steps.review.outputs.head-sha }}
    steps:
      - uses: actions/checkout@<full-commit-sha>   # the default branch, because of pull_request_target
        with:
          persist-credentials: false
      - id: review
        uses: michaeldhart/apiary/actions/review/agent@<full-commit-sha>
        with:
          claude-token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
          switch: ${{ vars.APIARY_REVIEW }}
  post:
    needs: agent
    if: always() && needs.agent.result != 'skipped' && (needs.agent.outputs.run == 'true' || needs.agent.result != 'success')
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
      issues: write
      pull-requests: write   # commenting on a pull request needs this
      statuses: write
    steps:
      - uses: michaeldhart/apiary/actions/review/post@<full-commit-sha>
        with:
          result: ${{ needs.agent.outputs.result }}
          head-sha: ${{ needs.agent.outputs.head-sha }}
          started: ${{ needs.agent.outputs.started }}
          ended: ${{ needs.agent.outputs.ended }}
          model: ${{ needs.agent.outputs.model }}
```

Protect the workflow (risk `R3`). **Turn it off:** set the variable `APIARY_REVIEW` to `off`. Run records go on the pull request; the board is not written.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```
