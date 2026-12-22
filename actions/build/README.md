# Apiary build

A Claude worker makes the change an approved plan describes, and a separate job checks it and opens a **draft** pull request. Design, limits and risks: [PLAN.md section 10.8](../../PLAN.md). It can also [rework](#rework-from-pull-request-feedback-planmd-109) that pull request from your feedback. It never merges or approves anything (D1, D9): CI and the [reviewer](../review/) check the draft, and **you** read it and merge it.

Same two-job shape as [triage](../triage/), [plan](../plan/) and [review](../review/), with the roles that matter here:

- the `agent` job holds the Claude token and **no git or GitHub write credential**. It edits a checkout of the default branch and hands over what changed as one patch (untrusted data);
- the `post` job holds the write token and **no Claude token**. It checks the patch with rules, applies it to a fresh checkout, and is the only thing that pushes (D27).

**It starts only from an approval that still holds** ([binding.py](../plan/binding.py), D25): the issue must be validly `apiary:plan-approved` (applied by an approver), have exactly one plan comment from the factory or an approver that was never edited, and neither the issue text nor the plan may have changed since. The post job checks all of it again after the worker finishes.

**What the rules refuse** ([build.py](build.py)): any file the plan did not name (a test file named in the plan's `tests_first` counts), anything under `.github/`, `.apiary/`, `.claude/`, any `CLAUDE.md`, `.gitattributes`, `.gitmodules`, anything with an `R3` floor in the hive's tiers, symlinks, submodules, binary files, renames, a credential-looking added line, more than 20 files, a patch over 150,000 bytes, and any path whose tier is above the approved plan's. A refused or unfinished build posts the reason, pushes nothing and sets `apiary:blocked`.

## Install in a hive

Needs the plan install first (secret `CLAUDE_CODE_OAUTH_TOKEN`, `tiers` in `.apiary/hive.json`, and `automation` listing `github-actions[bot]`). Two repository settings are yours to change and are **not** done by this action:

1. Settings, Actions, General: allow GitHub Actions to **create pull requests**. Without it, opening the draft fails with a 403. Pull requests the factory opens are never approvals.
2. Nothing to add to CI. The post job does not start it: on the factory's pull request GitHub holds the `pull_request` run until a person clicks **Approve workflows to run** (seen on a public hive). Read the diff before you click.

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
      # Restore caches but do not save them: the worker runs code it wrote, and jobs on main read what is saved.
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
          project-token: ${{ secrets.APIARY_PROJECT_TOKEN }}
```

Protect the workflow (risk `R3`). **Turn it off:** set the variable `APIARY_BUILD` to `off`. **Limits worth knowing:** approving the pull request's CI run executes the worker's code with whatever secrets that CI has, so read the diff first and keep CI free of deploy secrets; no commas inside a `commands` rule; the Claude token is visible to anything the worker runs through `Bash` (the accepted Phase 0 risk, D17), the worker's test run executes code it wrote, nothing yet checks that new tests fail first, and there is no retry or fix loop: a failed build goes to `apiary:blocked` and you decide.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```

## Rework from pull request feedback (PLAN.md 10.9)

An approver comments `/apiary rework [+path ...]` and the feedback on a factory pull request. Add this to the hive as
`.github/workflows/apiary-rework.yml`, with `<sha>` pinned and the same setup steps and `commands` as `apiary-build.yml`. It adds one
commit (never a force push) to the plan's files plus any `+path` files, returns the pull request to draft, and stops after 3
reworks. Approve the CI run and mark it ready again to have it reviewed. A refused or failed rework says why on the pull
request and changes nothing.

The comment is never written into a shell command: it is only compared in `if:`, and the factory reads it from the API.

```yaml
name: Apiary rework
on:
  issue_comment:
    types: [created]
permissions: {}
jobs:
  agent:
    concurrency:   # on the job: any other comment skips it, and so cannot displace a waiting rework
      group: apiary-rework-${{ github.event.issue.number }}
      cancel-in-progress: false
    if: >-
      github.event.issue.pull_request &&
      github.event.comment.author_association == 'OWNER' &&
      startsWith(github.event.comment.body, '/apiary rework')
    runs-on: ubuntu-latest
    timeout-minutes: 40
    permissions: { contents: read, issues: read, pull-requests: read }
    outputs:
      refusal: ${{ steps.check.outputs.refusal }}
      run: ${{ steps.build.outputs.run }}
      result: ${{ steps.build.outputs.result }}
      patch: ${{ steps.build.outputs.patch }}
      patch-bytes: ${{ steps.build.outputs.patch-bytes }}
      base-sha: ${{ steps.build.outputs.base-sha }}
      issue-sha: ${{ steps.build.outputs.issue-sha }}
      started: ${{ steps.build.outputs.started }}
      ended: ${{ steps.build.outputs.ended }}
      model: ${{ steps.build.outputs.model }}
    steps:
      - id: check   # first: nothing from the branch is on disk yet
        uses: michaeldhart/apiary/actions/build/rework-check@<sha>
        with: { switch: "${{ vars.APIARY_BUILD }}" }
      - if: steps.check.outputs.run == 'true'
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262
        with:
          ref: ${{ steps.check.outputs.head-sha }}
          persist-credentials: false
      # The hive's setup steps go here, each with `if: steps.check.outputs.run == 'true'`.
      - id: build
        if: steps.check.outputs.run == 'true'
        uses: michaeldhart/apiary/actions/build/agent@<sha>
        with:
          claude-token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
          comment-id: ${{ github.event.comment.id }}
          commands: |
            Bash(your test command)
  post:
    needs: agent
    if: always() && needs.agent.result != 'skipped' && (needs.agent.outputs.run == 'true' || needs.agent.outputs.refusal != '' || needs.agent.result != 'success')
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions: { contents: write, issues: write, pull-requests: write }
    steps:
      - if: needs.agent.outputs.base-sha != ''
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262
        with:
          ref: ${{ needs.agent.outputs.base-sha }}
          fetch-depth: 2
      - uses: michaeldhart/apiary/actions/build/post@<sha>
        with:
          comment-id: ${{ github.event.comment.id }}
          refusal: ${{ needs.agent.outputs.refusal }}
          result: ${{ needs.agent.outputs.result }}
          patch: ${{ needs.agent.outputs.patch }}
          patch-bytes: ${{ needs.agent.outputs.patch-bytes }}
          base-sha: ${{ needs.agent.outputs.base-sha }}
          issue-sha: ${{ needs.agent.outputs.issue-sha }}
          started: ${{ needs.agent.outputs.started }}
          ended: ${{ needs.agent.outputs.ended }}
          model: ${{ needs.agent.outputs.model }}
          project-token: ${{ secrets.APIARY_PROJECT_TOKEN }}
```

Limits worth knowing. `+path` files are allowed for that command only; name them again in the next one. The branch check
refuses dependency and configuration files by name, but cannot see that setup runs some other script from the branch: keep
setup to dependency installs, and only restore caches (this job runs code from the branch). Only people who can push to the repository, and the factory, can put files on the branch.
