# Apiary plan

A read-only Claude worker writes a plan for an issue you have marked `apiary:ready`: approach, files, the tests to write first, acceptance checks, rollback and a build budget. Design, limits and risks: [PLAN.md section 10.6](../../PLAN.md). It plans only: **you** apply `apiary:plan-approved` (D7).

Same two-job shape as [triage](../triage/): the `agent` job holds the Claude token and can only read; the `post` job can write to the issue, holds no token and trusts nothing the worker said.

**Approvals are bound to what was approved** ([binding.py](binding.py)): the worker is only started if the issue is validly `ready` and its title and body have not been edited since you applied that label. If you edit the issue, remove `apiary:ready` and apply it again. The plan comment records fingerprints of the issue text and of the plan, so the Build slice can refuse to start if either has changed since you approved.

## Install in a hive

Needs the triage install first (secret `CLAUDE_CODE_OAUTH_TOKEN`, `tiers` in `.apiary/hive.json`). Then `.github/workflows/apiary-plan.yml`, with both actions pinned to a full commit SHA of this repository:

```yaml
name: Apiary plan
on:
  issues:
    types: [labeled]
concurrency:
  group: apiary-plan-${{ github.event.issue.number }}
  cancel-in-progress: false
permissions: {}
jobs:
  agent:
    if: github.event.label.name == 'apiary:ready'
    runs-on: ubuntu-latest
    timeout-minutes: 15
    permissions:
      contents: read
      issues: read
    outputs:
      model: ${{ steps.plan.outputs.model }}
      run: ${{ steps.plan.outputs.run }}
      result: ${{ steps.plan.outputs.result }}
      started: ${{ steps.plan.outputs.started }}
      ended: ${{ steps.plan.outputs.ended }}
      issue-sha: ${{ steps.plan.outputs.issue-sha }}
    steps:
      - uses: actions/checkout@<full-commit-sha>
        with:
          persist-credentials: false
      - id: plan
        uses: michaeldhart/apiary/actions/plan/agent@<full-commit-sha>
        with:
          claude-token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
          switch: ${{ vars.APIARY_PLAN }}
  post:
    needs: agent
    if: always() && needs.agent.result != 'skipped' && (needs.agent.outputs.run == 'true' || needs.agent.result != 'success')
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
      issues: write
    steps:
      - uses: michaeldhart/apiary/actions/plan/post@<full-commit-sha>
        with:
          result: ${{ needs.agent.outputs.result }}
          issue-sha: ${{ needs.agent.outputs.issue-sha }}
          started: ${{ needs.agent.outputs.started }}
          ended: ${{ needs.agent.outputs.ended }}
          model: ${{ needs.agent.outputs.model }}
          project-token: ${{ secrets.APIARY_PROJECT_TOKEN }}
```

Protect the workflow (risk `R3`). **Turn it off:** set the variable `APIARY_PLAN` to `off`.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```
