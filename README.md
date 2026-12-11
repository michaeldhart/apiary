# Apiary

An internal **software factory**: a system where software changes (features, bug fixes, upgrades) flow from intent to running production code through a pipeline of narrow agents and automated gates, with humans moving from reading every line to specifying intent, designing the gates, and approving outcomes.

Themed as an apiary: target projects are **hives**, agents are **workers**, work items are **cells**, and the human is the **beekeeper**. See [PLAN.md §8](PLAN.md) for the vocabulary.

## Status

**Automating in small slices** (PLAN.md §10). First: the [gatekeeper](actions/gatekeeper/), which keeps issue state labels valid and human gates human-only; then the [run record](actions/runrecord/), a receipt for each agent run that feeds the project board; then the [triage worker](actions/triage/), a read-only Claude worker that proposes a tier and readiness for new issues; then the [plan worker](actions/plan/), which writes a plan for accepted issues and checks that an approval still covers the text that was approved; then the [review worker](actions/review/), which reviews a pull request's diff and posts findings and a status, never an approval; then the [build worker](actions/build/), the only one that writes code: it cannot push, and a separate job checks its patch against the approved plan before opening a draft pull request. The planning work behind it:

1. Define the full loop (Detection, Triage, Plan, Build, Verify, Human Approval, Deploy, Refinement, Monitoring).
2. Choose the tools that move and track work through the loop.
3. Design an admin UI on top (entities, system design, tech).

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
