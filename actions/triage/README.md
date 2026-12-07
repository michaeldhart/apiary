# Apiary triage

A read-only Claude worker proposes a type, risk tier, size and readiness for each new issue. Design, limits and risks: [PLAN.md section 10.5](../../PLAN.md). It proposes only: **you** apply `apiary:ready` (D7).

Two jobs, so the credential and the write access are never in the same place:

| Job | Has | Cannot |
|---|---|---|
| `agent` | the Claude token; reads the repository and issue | write to GitHub |
| `post` | write access to the issue | see the Claude token; trust the worker (it validates everything) |

## Install in a hive

1. Secret `CLAUDE_CODE_OAUTH_TOKEN` (create with `claude setup-token`; subscription limits are shared with your own use, D17). Optional secret `APIARY_PROJECT_TOKEN` for the board.
2. `.apiary/hive.json` gains path rules (floors a worker can only raise):

```json
{
  "approvers": ["you"],
  "automation": ["github-actions[bot]"],
  "project": {"owner": "you", "number": 1},
  "tiers": [{"path": "_documents/**", "tier": "R3"}, {"path": "README.md", "tier": "R0"}]
}
```

3. `.github/workflows/apiary-triage.yml`, with both actions pinned to a full commit SHA of this repository:

```yaml
name: Apiary triage
on:
  issues:
    types: [opened, labeled]   # `labeled` only counts for apiary:detected, below
concurrency:
  group: apiary-triage-${{ github.event.issue.number }}
  cancel-in-progress: false
permissions: {}
jobs:
  agent:
    if: >-
      contains(github.event.issue.labels.*.name, 'apiary:detected') &&
      (github.event.action == 'opened' || github.event.label.name == 'apiary:detected')
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      contents: read
      issues: read
    outputs:
      model: ${{ steps.triage.outputs.model }}
      run: ${{ steps.triage.outputs.run }}
      result: ${{ steps.triage.outputs.result }}
      started: ${{ steps.triage.outputs.started }}
      ended: ${{ steps.triage.outputs.ended }}
    steps:
      - uses: actions/checkout@<full-commit-sha>
        with:
          persist-credentials: false
      - id: triage
        uses: michaeldhart/apiary/actions/triage/agent@<full-commit-sha>
        with:
          claude-token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
          switch: ${{ vars.APIARY_TRIAGE }}
  post:
    needs: agent
    # Also when the agent job failed or timed out, so its cost and the failure are still recorded.
    if: always() && needs.agent.result != 'skipped' && (needs.agent.outputs.run == 'true' || needs.agent.result != 'success')
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
      issues: write
    steps:
      - uses: michaeldhart/apiary/actions/triage/post@<full-commit-sha>
        with:
          result: ${{ needs.agent.outputs.result }}
          started: ${{ needs.agent.outputs.started }}
          ended: ${{ needs.agent.outputs.ended }}
          model: ${{ needs.agent.outputs.model }}
          project-token: ${{ secrets.APIARY_PROJECT_TOKEN }}
```

4. Protect the workflow and `.apiary/**` (risk `R3`). **Turn it off:** set the variable `APIARY_TRIAGE` to `off`.

The issue form applies `apiary:detected` when the issue is opened. It only runs for issues opened by an approver or the factory, because it spends your subscription.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```
