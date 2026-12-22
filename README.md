# Apiary

An internal **software factory**: a system where software changes (features, bug fixes, upgrades) flow from intent to running production code through a pipeline of narrow agents and automated gates, with humans moving from reading every line to specifying intent, designing the gates, and approving outcomes.

Themed as an apiary: target projects are **hives**, agents are **workers**, work items are **cells**, and the human is the **beekeeper**. See [PLAN.md §8](PLAN.md) for the vocabulary.

## Status

**MVP candidate** (2026-12-15). The loop from issue to production runs in one hive, [eyes-on-hawkeye](hives/eyes-on-hawkeye.md): the first real feature went from an issue form to the live site in about fourteen minutes, for about $0.18 of model spend, with a person applying each gate. Since 2026-12-22 an owner can also send a factory pull request back with `/apiary rework`. What is built, and what is still open, is in [PLAN.md §6](PLAN.md).

| Piece | What it does | Uses a model |
|---|---|---|
| [Gatekeeper](actions/gatekeeper/) | Keeps each issue's `apiary:` state label valid, keeps the human gates human-only, and marks an issue `merged` when a merged pull request closes it | No |
| [Run record](actions/runrecord/) | A receipt for every agent run (turns, tokens, time, estimated cost), posted as a comment and written to the project board | No |
| [Triage worker](actions/triage/) | Reads a new issue and proposes a type, risk tier, size and readiness | Yes, read-only |
| [Plan worker](actions/plan/) | Writes a plan for an accepted issue, and checks an approval still covers the text that was approved | Yes, read-only |
| [Build worker](actions/build/) | The only one that writes code: it cannot push, and a separate job checks its patch against the approved plan before opening a **draft** pull request. On an approver's `/apiary rework` comment it adds one commit to that pull request | Yes |
| [Review worker](actions/review/) | Reads a pull request's diff and posts findings and an `apiary/review` status; never an approval | Yes, read-only |

A person still applies `apiary:ready` and `apiary:plan-approved`, clicks "Approve workflows to run" on a build or rework, marks the draft ready and merges (D1). Deploy and monitoring stay the hive's own workflows.

The planning work behind it:

1. Define the full loop (Detection, Triage, Plan, Build, Verify, Human Approval, Deploy, Refinement, Monitoring).
2. Choose the tools that move and track work through the loop.
3. Design an admin UI on top (entities, system design, tech): not started.

## How a worker is kept safe: two jobs, never both keys

Every worker that runs a model (triage, plan, review, build) is split into two jobs so the Claude credential and any GitHub write access are never in the same place:

| Job | Holds | Cannot |
|---|---|---|
| **Reader** (`agent`) | the Claude token, read access | write to GitHub |
| **Poster** (`post`) | a write token, plain rules | see the Claude token, or run a model |

**Why.** A worker reads text anyone can influence: issue bodies, comments, diffs, repository files. That text can carry instructions (prompt injection), and a model cannot reliably tell them from yours. If one job held both keys, a successful injection could push code, apply labels, open pull requests or leak the token, all under the factory's identity. With the split, the reader's answer is only data. The poster checks it against deterministic rules and posts only what passes, so an injected reader can at worst produce output the rules reject. The rules, not the worker, decide the tier, the verdict, and what a patch may touch.

This is the "gates over trust" and "least privilege" principles in practice (see [PLAN.md §1.6](PLAN.md) and §10.5, D24 and D27).

**What it does not cover.** These are accepted Phase 0 risks, recorded in PLAN.md and the worker READMEs:

- The Claude token is visible to the reader's own process, so a hijacked reader could try to leak it. The poster rejects credential-looking text, and the reader has no write path out except its validated answer.
- The build worker runs code it wrote (its tests), and the hive's CI runs it before a human reads it.
- The split only holds if each hive's caller workflow gives each job exactly those permissions. The workflow is a protected path (`R3`), so changing it needs a human.

## Goals

- A proof of concept for running this process at work.
- Automating improvements and bug fixes for the author's own projects (The Wire, Eyes on Hawkeye, and others).

## Docs

| File | What it is |
|---|---|
| [PLAN.md](PLAN.md) | The living planning doc: decisions, what a software factory is and isn't, the loop, tooling, admin UI, risks, references. Start here. |
| [hives/](hives/) | Per-repo hive profiles: risk rules, readiness audit, deploy and monitoring specifics. Start with `eyes-on-hawkeye.md`; the template is `_template.md`. |
| [SOURCE-NOTES.md](SOURCE-NOTES.md) | Detailed notes on the source articles (Ona, Anthropic, LaunchDarkly, Yegge) that the plan synthesizes. |
| [CLAUDE.md](CLAUDE.md) | Instructions for Claude Code working in this repo. |

## Starting decisions

- A human approves every merge to start (loosen later via risk tiers).
- Claude Code headless / the Agent SDK is the PoC harness.
- GitHub repos and Issues are the PoC substrate.
- Practical parts of Yegge's "model welfare" ideas are adopted as design principles.

See [PLAN.md §0](PLAN.md) for the current list.
