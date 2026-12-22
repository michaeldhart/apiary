# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this project is

Apiary is an internal **software factory**: a pipeline of narrow agents and automated gates that moves software changes from intent to production, with humans setting intent, designing gates and approving outcomes. It is a proof of concept for use at work and a way to automate improvements to the owner's own projects (The Wire, Eyes on Hawkeye, others). Over-engineering is acceptable when it teaches something.

## Current phase

**MVP candidate** (2026-12-15): slices 0 to 6, and rework from pull request feedback (PLAN.md §10.9), are built and live in the first hive, and the owner is now working real issues through the factory and tuning the process. Changes are small, owner-approved fixes and slices (PLAN.md §6.2 lists what is open; §10 describes what is built). Design and decisions are tracked in [PLAN.md](PLAN.md). Build only what the owner has approved; don't add dependencies or change the tech stack without asking.

- Factory code is **Python with no dependencies** (D21), shipped as composite actions that hives pin by commit (D22).
- Code is a **gate**: change it on a branch and a pull request, never directly on `main`. Docs may still be committed directly when the owner asks.
- Before opening a pull request, run `python3 -m unittest discover -s tests` and `python3 tests/mutation_check.py`. A change to a rule needs a test that fails without it, and a mutant in the mutation check.

## Where things are

- [PLAN.md](PLAN.md): the living planning doc and source of truth. Decisions are in the §0 table, the loop in §2, tooling in §3, admin UI in §4, risks in §5, next steps in §6, references in §7, theme in §8.
- [SOURCE-NOTES.md](SOURCE-NOTES.md): detailed per-source notes behind PLAN.md §1.2.
- [hives/](hives/): per-repo hive profiles (`_template.md`, `eyes-on-hawkeye.md`): path-to-tier rules, readiness, verify, deploy, monitoring, onboarding checklist.
- [README.md](README.md): short overview.
- [actions/gatekeeper/](actions/gatekeeper/): the gatekeeper action. `rules.py` is the pure rules; `gatekeeper.py` talks to GitHub; its README says how a hive installs it.
- [actions/runrecord/](actions/runrecord/): the run record action. `record.py` is the pure record and totals; `runrecord.py` posts the comment and updates the board.
- [actions/triage/](actions/triage/): the triage worker. `proposal.py` is the pure rules; `reader.py` runs the read-only agent job and `poster.py` validates and posts, as a separate job without the credential.
- [actions/plan/](actions/plan/): the plan worker, same two-job shape as triage. `binding.py` (an approval counts only while the text is unchanged) and `plan.py` are pure; `plan_reader.py` and `plan_poster.py` are the jobs.
- [actions/review/](actions/review/): the reviewer worker, same two-job shape. `review.py` is pure (the rules decide the verdict, not the worker); `review_reader.py` reads the diff through the API (the pull request is never checked out, D26) and `review_poster.py` posts a comment and the `apiary/review` status.
- [actions/build/](actions/build/): the build worker, same two-job shape but the only one that writes code. `build.py` is pure (what its patch may touch is decided by rules against the approved plan, not by the worker); `build_reader.py` checks the approval still holds (`binding.plan_still_approved`) and turns the worker's edits into a patch; `build_poster.py`, the only job with a write token, checks and applies it and opens a draft pull request (D27). `rework.py` (pure), `rework_reader.py`, `rework_poster.py` and `rework-check/` send a factory pull request back to Build on an approver's comment (D30).
- [tests/](tests/): unit tests, real label histories as fixtures, and the mutation check.

## Working conventions

- **PLAN.md is shared.** The owner edits it too, so re-read it before editing and treat on-disk changes as deliberate. Don't revert them.
- Mark open questions `Q:` and decisions `DECISION:`. Add new decisions to the §0 table with the next `D#`.
- When a decision changes something, update every section it touches (the loop, tooling, principles, to-dos in §6).
- Keep the doc honest about sourcing: label second-hand or unverified claims as such, and keep detailed per-source evidence in SOURCE-NOTES.md rather than growing PLAN.md §1.2.
- Paraphrase sources; don't reproduce long passages.

## Naming and vocabulary

The project is **Apiary** (D5). Target projects are hives, agents are workers, work items are cells, the human operator is the beekeeper (full map in PLAN.md §8.1). Use the theme in docs, identifiers and the UI where it helps, but use **plain words for anything an on-call human must understand** (logs, runbooks, compliance-facing material).

## Design principles to respect

The full list is PLAN.md §1.6. The ones most likely to matter when proposing designs:

- Gates over trust: verify independently of the agent that did the work, and never let an agent grade its own work.
- Least privilege per role; enforcement lives outside the agent's reach (sandbox, egress control, credentials never inside the sandbox).
- The factory cannot modify its own gates, policies or context files without a human.
- Everything leaves receipts (prompts, plans, transcripts, evidence).
- Prefer small, boring, inspectable components over frameworks.
- Agents get a refuse/escalate path; blocked is a valid outcome.

## Git and sharing

- This repo is **public** on the owner's GitHub account (D16), so everything committed is world-readable. Never commit secrets, private employer details or anything the owner wouldn't want public. Don't add collaborators or publish artifacts of it without asking.
- Commit and push only when the owner asks.
- Never commit secrets, tokens or credentials.
