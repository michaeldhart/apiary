# Apiary build

A Claude worker makes the change an approved plan describes, and a separate job checks it and opens a **draft** pull request. Design, limits and risks: [PLAN.md section 10.8](../../PLAN.md). It never merges or approves anything (D1, D9): CI and the [reviewer](../review/) check the draft, and **you** read it and merge it.

Same two-job shape as [triage](../triage/), [plan](../plan/) and [review](../review/), with the roles that matter here:

- the `agent` job holds the Claude token and **no git or GitHub write credential**. It edits a checkout of the default branch and hands over what changed as one patch (untrusted data);
- the `post` job holds the write token and **no Claude token**. It checks the patch with rules, applies it to a fresh checkout, and is the only thing that pushes (D27).

**It starts only from an approval that still holds** ([binding.py](../plan/binding.py), D25): the issue must be validly `apiary:plan-approved` (applied by an approver), have exactly one plan comment from the factory or an approver that was never edited, and neither the issue text nor the plan may have changed since. The post job checks all of it again after the worker finishes.

**What the rules refuse** ([build.py](build.py)): any file the plan did not name (so the plan must name its test files), anything under `.github/`, `.apiary/`, `.claude/`, any `CLAUDE.md`, `.gitattributes`, `.gitmodules`, anything with an `R3` floor in the hive's tiers, symlinks, submodules, binary files, renames, a credential-looking added line, more than 20 files, a patch over 150,000 bytes, and any path whose tier is above the approved plan's. A refused or unfinished build posts the reason, pushes nothing and sets `apiary:blocked`.

## Install in a hive

Needs the plan install first (secret `CLAUDE_CODE_OAUTH_TOKEN`, `tiers` in `.apiary/hive.json`, and `automation` listing `github-actions[bot]`). Two repository settings are yours to change and are **not** done by this action:

1. Settings, Actions, General: allow GitHub Actions to **create pull requests**. Without it, opening the draft fails with a 403. Pull requests the factory opens are never approvals.
2. The hive's CI workflow needs a `workflow_dispatch:` trigger. A push made with the workflow's token starts no run, so the post job dispatches the CI by file name (`ci-workflow`, default `ci.yml`). Without it the pull request says CI was not started.

Then `.github/workflows/apiary-build.yml`, with both actions pinned to a full commit SHA of this repository. Put the hive's own setup (for example installing dependencies) before the `build` step; the worker's `Bash` is limited to the rules in `commands`.

```yaml
name: Apiary build
on:
  issues:
    types: [labeled]
permissions: {}
jobs:
  agent:
    if: github.event.label.name == 'apiary:plan-approved'
    concurrency:   # on the job, so an unrelated label event (which skips this job) cannot displace a waiting build
      group: apiary-build-${{ github.event.issue.number }}
      cancel-in-progress: false
    runs-on: ubuntu-latest
    timeout-minutes: 40
    permissions:
      contents: read
      issues: read
    outputs:
      model: ${{ steps.build.outputs.model }}
      run: ${{ steps.build.outputs.run }}
      result: ${{ steps.build.outputs.result }}
      patch: ${{ steps.build.outputs.patch }}
      patch-bytes: ${{ steps.build.outputs.patch-bytes }}
      started: ${{ steps.build.outputs.started }}
      ended: ${{ steps.build.outputs.ended }}
      issue-sha: ${{ steps.build.outputs.issue-sha }}
      base-sha: ${{ steps.build.outputs.base-sha }}
    steps:
      - uses: actions/checkout@<full-commit-sha>
        with:
          persist-credentials: false
      # The hive's own setup goes here (install dependencies, and so on). It must leave the checkout clean.
      - id: build
        uses: michaeldhart/apiary/actions/build/agent@<full-commit-sha>
        with:
          claude-token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
          switch: ${{ vars.APIARY_BUILD }}
          commands: |
            Bash(npm test)
  post:
    needs: agent
    if: always() && needs.agent.result != 'skipped' && (needs.agent.outputs.run == 'true' || needs.agent.result != 'success')
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      contents: write
      issues: write
      pull-requests: write
      actions: write
    steps:
      - uses: actions/checkout@<full-commit-sha>
        with:
          ref: ${{ needs.agent.outputs.base-sha }}   # the commit the worker started from
      - uses: michaeldhart/apiary/actions/build/post@<full-commit-sha>
        with:
          result: ${{ needs.agent.outputs.result }}
          patch: ${{ needs.agent.outputs.patch }}
          patch-bytes: ${{ needs.agent.outputs.patch-bytes }}
          base-sha: ${{ needs.agent.outputs.base-sha }}
          issue-sha: ${{ needs.agent.outputs.issue-sha }}
          started: ${{ needs.agent.outputs.started }}
          ended: ${{ needs.agent.outputs.ended }}
          model: ${{ needs.agent.outputs.model }}
          ci-workflow: ci.yml
          project-token: ${{ secrets.APIARY_PROJECT_TOKEN }}
```

Protect the workflow (risk `R3`). **Turn it off:** set the variable `APIARY_BUILD` to `off`. **Limits worth knowing:** the hive's CI runs the worker's code before anyone reads it, with whatever secrets that CI has, so keep it free of deploy secrets on branch runs; no commas inside a `commands` rule; the Claude token is visible to anything the worker runs through `Bash` (the accepted Phase 0 risk, D17), the worker's test run executes code it wrote, nothing yet checks that new tests fail first, and there is no retry or fix loop: a failed build goes to `apiary:blocked` and you decide.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```
