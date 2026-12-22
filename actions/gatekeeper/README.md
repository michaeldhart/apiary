# Apiary gatekeeper

Keeps a hive issue's `apiary:` state label valid, and keeps the human gates human-only. Rules and limits: [PLAN.md section 10.3](../../PLAN.md). A rework (section 10.9) may send `awaiting-approval` back to `building` only while the issue has an open pull request.

## Install in a hive

1. `.apiary/hive.json` on the default branch:

```json
{
  "approvers": ["your-github-login"],
  "automation": ["github-actions[bot]"]
}
```

Write a bot with its `[bot]` suffix, as above: a name without it means a person and never matches a bot.

2. `.github/workflows/apiary-gatekeeper.yml`, pinned to a full commit SHA of this repository:

```yaml
name: Apiary gatekeeper
on:
  issues:
    types: [opened, labeled, unlabeled, closed]
permissions:
  contents: read
  issues: write
  pull-requests: read
concurrency:
  group: apiary-gatekeeper-${{ github.event.issue.number }}
  cancel-in-progress: false
jobs:
  gatekeeper:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: michaeldhart/apiary/actions/gatekeeper@<full-commit-sha>
        with:
          switch: ${{ vars.APIARY_GATEKEEPER }}
```

   `closed` is what lets it mark an issue `apiary:merged` when a merged pull request closes it. A hive that leaves it out still works, but a finished issue keeps its last state label.

3. Add both files to the hive's protected files (changing them is risk tier `R3`).

4. **Do not rename, recolor or edit `apiary:ready` or `apiary:plan-approved`.** The gatekeeper treats a changed gate label as tampering and voids approvals applied before the change. It will not undo work on that basis: the run fails with the reason, and applying the gate label to the issue again resumes normal handling.

**Turn it off** without removing it: set the repository variable `APIARY_GATEKEEPER` to `off`.

**Update it:** change the SHA in a pull request in the hive.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```
