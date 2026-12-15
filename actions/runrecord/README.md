# Apiary run record

Posts a factory run's record on its issue and writes the issue's totals (Cost, Runs, Run link) to the project board. Format, trust and limits: [PLAN.md section 10.4](../../PLAN.md).

The triage, plan, review and build workers call this after each run: the worker's workflow writes a record file, then calls the action.

## Use

```yaml
concurrency:
  group: apiary-run-record-${{ github.event.issue.number }}   # one run per issue at a time
  cancel-in-progress: false
permissions:
  contents: read
  issues: write
steps:
  - uses: michaeldhart/apiary/actions/runrecord@<full-commit-sha>
    with:
      record-path: run-record.json
      project-token: ${{ secrets.APIARY_PROJECT_TOKEN }}   # optional
```

The comment is posted by the default Actions token, so the hive's `.apiary/hive.json` must list `github-actions[bot]` under `automation`: comments from anyone else are ignored when totals are counted, and the run warns when it sees such comments. To update the board, add the board to the same file:

```json
{"approvers": ["you"], "automation": ["github-actions[bot]"], "project": {"owner": "you", "number": 1}}
```

The project token needs permission to write that project (a fine-grained token with the project permission). Without it the record is still posted and the run logs a warning.

## Record

See `tests/test_record.py` for a full example. Times are UTC like `2026-01-31T09:30:00Z`; the run link must be `https://github.com/<hive>/actions/runs/<id>`; every token count and the cost may be `null` when unknown, but are never guessed.

## Develop

```bash
python3 -m unittest discover -s tests
```

```bash
python3 tests/mutation_check.py
```
