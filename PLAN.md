# Apiary: Planning Doc

> A software factory, themed as an apiary (D5). Shared scratchpad for Michael and Claude. Edit freely; mark open questions with `Q:` and decisions with `DECISION:`.

Status: **MVP candidate** (2026-12-15). Slices 0 to 6 and the merged-on-close fix are built and live-checked on `eyes-on-hawkeye`; the first full run took a real feature from issue to production (§10.8). Rework from pull request feedback has worked live since 2026-12-22 (§10.9). What is left is in §6.

---

## 0. Decisions so far

| # | Decision | Notes |
|---|----------|-------|
| D1 | Human approves every merge to start | Loosen later via risk tiers (see §1.5). |
| D2 | Claude Code headless / Agent SDK is the PoC harness | Keep prompts/allowlists portable; don't couple the design to one vendor. |
| D3 | GitHub repos + GitHub Issues as the PoC substrate | Design the admin UI's entities VCS-agnostic where cheap. |
| D4 | Adopt the practical parts of Yegge's "model welfare" as principles | Handoffs, refusal/escalation path, honest audit trail, blameless postmortems. Agnostic on metaphysics. |
| D5 | The project is named **Apiary** and themed as an apiary | Vocabulary map and naming notes in §8. Collisions judged unimportant for an internal tool (§8.3). |
| D6 | Risk tiers `R0`-`R3` with path-rule floors | Definitions in §2.0. Path-to-tier rules are filled in per repo later. |
| D7 | Humans apply `apiary:ready`; Triage only proposes | Track proposal-vs-human agreement per tier to graduate to auto-triage (§2.2). |
| D8 | Deploy on merge is acceptable | Matches how the target projects ship today; makes Human Approval the last gate (§2.6-2.7). |
| D9 | Approvals stay in the GitHub PR UI for now | Admin UI approvals are a later option (§4). |
| D10 | Context is part of the Plan station, not its own station | §2.3. |
| D11 | Claude models only for now | No Bedrock/Vertex/other vendors. Revisit when the work PoC needs an approved vendor channel. |
| D12 | The owner is the sole approver for now | Agents can never approve. Revisit "author is not approver" and multi-approver rules when others join. |
| D13 | Phase 0 runner is GitHub Actions only | Separating the agent into its own sandbox is post-MVP (§3). |
| D14 | Issues live in each hive repo; `apiary:` labels are the source of truth | A GitHub Projects board is the MVP admin surface (§3, §4). Tracker sits behind a thin adapter. |
| D15 | Agents run as a distinct bot identity, never the owner's personal token | Human-only gates are validated at the point of use (§2.0). |
| D16 | Stay on the GitHub free plan; make the `apiary` repo **public** | Rulesets are available on `apiary` itself (none is set yet: slice 0, §10). Private hive repos have no branch protection, so they use the fallback gate (§3) until/unless Pro or public. |
| D17 | Phase 0 authenticates with the owner's consumer Claude subscription token | Switching to an API key with a spend cap is a **post-MVP improvement**, kept on the table (§3). |
| D18 | The first hive is `eyes-on-hawkeye` | Audited 2026-11-12; profile in `hives/eyes-on-hawkeye.md`. It is public, so branch rulesets are available there. |
| D19 | Phase 0 alerts are GitHub issues plus the owner's own GitHub notification settings | No push channel yet. Post-MVP candidates: a push channel for urgent alerts only, a dead-man switch for a silent monitor, auto-close on recovery, severity levels (§2.9, `hives/eyes-on-hawkeye.md`). |
| D20 | Automate in slices, non-AI first, the code-writing agent last | Order in §10.1. The reviewer agent comes before Build so it can review hand-made PRs meanwhile. |
| D21 | Factory code is Python with no dependencies | Matches the hive's scripts; rules are plain data with tests. |
| D22 | Factory code ships as a **shared composite action** pinned to a commit, plus a small caller file and config in each hive | Replaces the earlier "shared workflow" idea (§10.2). A hive gets a new version only through a PR that moves the pin. |
| D23 | The gatekeeper enforces from day one, with an off switch | It removes invalid state labels and says why (§10.3). |
| D24 | Agents run in a read-only job with the Claude CLI; a separate job validates and posts | The credential and write access never share a job; the agent never touches GitHub (§10.5). |
| D25 | An approval counts only while the text it covered is unchanged | Rules in `actions/plan/binding.py`: fail closed on any edit at or after the approval (§10.6). |
| D26 | The reviewer runs from the default branch on `pull_request_target`, never checks out the pull request, and reads its diff through the API | A pull request cannot change the workflow, the hooks or `CLAUDE.md` the credentialed job loads. Only pull requests from the same repository by an approver or the factory are reviewed. The review is a comment and a commit status, never an approval (§10.7). |
| D27 | Build produces a patch in a job that cannot write; a separate job checks it and is the only one that pushes | The code-writing agent never holds a git or GitHub credential. The poster applies the patch to a fresh checkout and refuses anything outside the approved plan or in a gate path, then opens a draft pull request (§10.8). |

| D28 | The gatekeeper applies `apiary:merged` itself, when an issue closes as completed with a merged pull request from the hive's own branches linked | Nothing else could: the merge is a person's act and the gatekeeper already reads the evidence (§10.3). Hives add `closed` to its triggers. |
| D29 | Build does not start the hive's CI; a person's "Approve workflows to run" click is the normal start | A dispatched run did not satisfy the required `checks` status, and the click doubles as a read-the-diff moment before the worker's code runs (§10.8). |
| D30 | Rework from pull request feedback goes straight back to Build, on a comment command from an approver | Same branch and approved plan; `+path` widens the file list; 3 reworks at most (§10.9). |

**Pending decisions:** none blocking. Post-MVP candidates: API-key credential, GitHub Pro for hive-repo rulesets, separate agent sandbox (§3).

Motivations: (1) PoC for implementing this at work; (2) automate improvements and bugfixes for Wire, Eyes on Hawkeye and other personal projects. Over-engineering is allowed when it teaches us something.

---

## 1. What is a software factory?

### 1.1 Working definition

A **software factory** is a system in which software changes (features, bug fixes, upgrades) flow from *intent* to *running production code* through a repeatable pipeline of agents and automated gates, with humans moving from **writing and reviewing every line** to **specifying intent, designing the gates, and approving outcomes**.

"Dark code factory" is the same idea pushed to the limit: like a "lights-out" manufacturing plant, nobody is reading the code as it is produced. Ona's team reported building a product in 10 days with ~375 merged PRs and no human-written production code; that is the aspiration end of the spectrum.

### 1.2 Core ideas from the sources

*Synthesis. Per-source detail (numbers, role lists, quotes-in-paraphrase) lives in [SOURCE-NOTES.md](SOURCE-NOTES.md); links in §7. The distilled rules are the principles in §1.6.*

**Where the sources agree**

1. **The factory is the system around the agents, and the gates are the product.** (LaunchDarkly, Ona, Anthropic.) Value comes from stations, handoffs and refusals, not from unattended agents. LaunchDarkly's seven stations (intake, context, plan, execute, review/policy, deliver, observe) and Ona's chain of narrow background agents are the same shape.
2. **Verification caps quality.** Tests and evaluators are the ceiling (Anthropic C compiler); agents grade their own work too generously, so use a separate, skeptical evaluator that exercises the running app (Anthropic harness design, LaunchDarkly builder/reviewer split); don't trust self-reports, re-run checks independently; watch for tests being weakened.
3. **Shift judgment left.** Approve plans, not just diffs (LaunchDarkly); spec quality drives outcomes and most defects were spec gaps (Ona); define "done" as testable criteria up front (Anthropic feature lists, sprint contracts).
4. **Long-running work needs durable state outside the agent.** One unit of work per session, oriented from progress notes, git history and a feature list, ending in a clean commit (Anthropic harnesses); append-only session log, stateless harness, disposable sandbox (Anthropic Managed Agents); handoffs over hard kills and seats vs. sessions (Yegge).
5. **Humans move up the stack.** Intent, plan approval, gate design, taste and exception handling (all sources); "platform engineer" of the agents' environment (Ona); judge intent rather than read every line, with risk-tiered oversight (Anthropic internal).
6. **Safety lives in the environment, not the prompt.** Agents route around denylists and sandboxes just to finish a task (Ona); hard boundaries first (sandbox/VM, filesystem, egress control, credentials never inside the sandbox), classifiers second because they're probabilistic (Anthropic: ~17% miss on real overeager actions); least privilege per role (LaunchDarkly); approval fatigue is a risk; untrusted issue text is attacker input.
7. **The harness is an assumption about model weakness.** Re-test and prune components as models change; pin and log all defaults, because silent changes degrade quality without failing tests (Anthropic harness design and April postmortem); model updates can break orchestrators (Yegge).
8. **Close the loop with operations.** Errors, user feedback and a quality scorecard feed new work (Ona, Yegge's Wish Factory); "crons watch, models act" for cheap monitoring; post-merge smoke test plus auto-revert (LaunchDarkly, Ona).
9. **Keep it small, boring and inspectable.** Simple composable workflows beat heavy frameworks (Anthropic, LaunchDarkly, Yegge); pair deterministic tools with agent judgment (Ona Automations).

**Where the sources differ or add a caution**

- **Orchestration style:** Yegge runs an always-on fleet with a design/implement/review cycle and tolerates a sometimes-red main; Anthropic's C compiler used lock-file claiming with no orchestrator; LaunchDarkly and Ona use explicit staged pipelines. Anthropic also says multi-agent setups use ~15x the tokens of chat and fit coding poorly when tasks share context. *We lean on the staged pipeline, parallelizing across independent issues.*
- **Security posture:** Yegge skips sandboxing; everyone else (and the evidence) says don't. *We don't skip it.*
- **Taste and UX:** automated gates miss what only shows when using the product (Ona's 12 UX bugs, generic drift). Human dogfooding and a design reference stay necessary.
- **Cost and upfront effort:** Ona spent 8-10 h/day for three days building the factory before it paid back; harness runs ranged from $9 (broken) to ~$200 (working) for one app, to ~$20k for a 100k-line compiler (Anthropic); Yegge reports tens of thousands of dollars a month. Cheap output also risks feature bloat.
- **Scale:** at agent-scale throughput, merge queues and source control become the bottleneck (Yegge, Anthropic's Scion); Anthropic dropped the global merge lock for post-merge testing. Not a PoC concern; relevant for work.
- **Model welfare:** Yegge's practical patterns (handoffs, refuse/escalate, honest audit trail, blameless postmortems) are adopted as principles (D4); the metaphysics is left open.
- **Confidence:** some claims about Anthropic's internal practice (90% Claude-written code, none/one/two-human review tiers, multi-agent Antique review) are second-hand and unverified; see SOURCE-NOTES.md.

**Autonomy framing (Ona AI-SDLC):** Do (AI assists) → Delegate (parallel background agents) → Automate (events trigger agent workflows). Each stage moves the bottleneck (review, then planning/CI/release, then organizational judgment and security readiness); plan for the next one. This maps onto our L2 → L3 path (§1.5) and the adoption story at work.

### 1.3 What a software factory **is**

- A **pipeline with explicit stations and gates**, where each station has defined inputs, outputs, permissions and exit criteria.
- **Spec-driven**: work enters as a structured intent with a definition of done.
- **Evidence-producing**: every change ships with proof (tests run, screenshots, traces, plan, transcript).
- **Defense in depth**: independent verification, separate reviewer, policy checks, post-merge canary, auto-rollback.
- **Self-observing**: production signals feed back into new work items (the loop closes).
- **Auditable**: any line in prod traces to a request, a plan, an approval.
- **A product you operate**: it has its own backlog, metrics, cost, incidents and maintainers.

### 1.4 What a software factory **is not**

- **Not "vibe coding at scale"**. Unreviewed output with no gates is a slot machine, not a factory.
- **Not a single smart agent** with a big prompt. The factory is the system *around* the agents.
- **Not removing humans.** It relocates them: from diff-reading to intent, plan approval, gate design, taste and exception handling.
- **Not a replacement for good engineering fundamentals.** Tests, types, observability and clear architecture matter more, because they are the gates.
- **Not an IDE copilot or a chat sidebar.** It is asynchronous and event-driven.
- **Not finished when the code merges.** Ona's agents missed UX/taste problems nothing in code could measure; the factory needs a path for human use, taste and product judgment, and for user feedback to re-enter the loop.
- **Not a swarm for its own sake.** Anthropic found multi-agent setups use ~15x the tokens of chat and fit coding poorly when tasks share context; parallelism pays when work decomposes into independent items (separate issues, separate tests), not within one tightly coupled change.
- **Not framework-shaped (yet).** Both LaunchDarkly and Yegge argue for small, bespoke, understandable systems over heavyweight generic orchestration.
- **Not free.** Tokens, CI minutes, review attention and maintenance of the factory itself are the cost centers.
- **Not safe by default.** Autonomous agents with credentials are a security surface; sandboxing and least privilege are design requirements.

### 1.5 The autonomy spectrum

| Level | Description | Human role |
|-------|-------------|-----------|
| L0 | Assistant: human drives, agent suggests | Everything |
| L1 | Agent implements on request; human reviews diff | Review every diff |
| L2 | Agent plans + implements + self-verifies; human approves plan and merge | **Starting point (D1)** |
| L3 | Risk-tiered auto-merge (docs, deps, small fixes); human approves rest | Policy + exceptions |
| L4 | Dark: automated gates, canary, auto-revert; humans set intent and audit | Intent + audit |

Target for the PoC: **L2**, with the architecture built so L3 is a config change per project/risk tier.

### 1.6 Guiding principles (draft)

1. Gates over trust. Verify independently of the agent that did the work.
2. Shift judgment left. Approve plans, not just diffs.
3. Least privilege per role; enforcement outside the agent's reach.
4. The factory cannot modify its own gates without a human.
5. Everything leaves receipts (prompts, plans, transcripts, evidence).
6. Small enough to understand. Prefer boring, inspectable components.
7. Agents get a clear refuse/escalate path; blocked is a valid outcome, not a failure. *(from D4)*
8. Handoffs over hard kills; bounded sessions with written handoff notes. *(D4)*
9. Blameless postmortems feed shared rules/context, not just fixes. *(D4)*
10. Throughput and cost are first-class constraints, not afterthoughts.
11. Narrow agents with one job, one trigger and an explicit handoff beat one big agent. *(Ona)*
12. When an agent drifts, fix the harness, not just the output; make standards enforceable by scripts/checks, not prose. *(Ona)*
13. Pair deterministic tools with agent judgment; the agent runs the tools, it doesn't replace them. *(Ona)*
14. Prompts and permission lists are not security boundaries; enforcement lives outside the agent (isolation, network egress, content-based). *(Ona)*
15. Spec quality caps output quality; the factory should refuse or push back on under-specified work. *(Ona)*
16. Close the operations-to-planning loop early (errors, user feedback, quality scorecard). *(Ona)*
17. A human can always open the exact environment an agent used and take over. *(Ona)*
18. The verifier is the ceiling: output quality is capped by the quality of tests/evaluators, so invest there first. Every PR carries a test that fails before and passes after. *(Anthropic: C compiler, Bun practice)*
19. Never let an agent grade its own work; use a separate, skeptically tuned evaluator that exercises the running app. *(Anthropic: harness design)*
20. One unit of work per session; orient from durable artifacts (progress file, git log, feature list) and leave a clean, committed state. *(Anthropic: long-running harnesses)*
21. Hard boundaries in the environment first (sandbox, egress control, credentials never inside the sandbox); model-layer classifiers are a second, probabilistic layer. *(Anthropic: containment, Managed Agents)*
22. Brain, hands and session are separate: stateless harness, disposable sandboxes, an append-only session log outside both. *(Anthropic: Managed Agents)*
23. Every harness component is an assumption about model weakness; re-test and prune as models change, and pin/version all defaults. *(Anthropic: harness design, postmortem)*
24. Evaluate outcomes not paths; keep capability evals separate from regression evals for the factory itself. *(Anthropic: evals)*
25. Risk-tiered human oversight: approvals scale with blast radius, and rules can be semantic (docs vs. logic vs. sensitive paths). *(Anthropic: Antique)*

---

## 2. Strategy Step 1: Define the full loop

*Station specs drafted 2026-11-11, with the shape agreed in outline (D6-D10). The cards are proposals to refine per station; per-repo specifics (path rules, deploy details, smoke tests) come later in a per-hive profile. Notes from the sources are kept under each station.*

```
Detection → Triage → Plan → Build → Verify → Human Approval → Deploy → Refinement → Monitoring
     ↑                                                                                  │
     └────────────────────────── alerts / new work items ───────────────────────────────┘
```

Context (conventions, architecture notes, never-touch list) is **part of Plan**, not a separate station (D10).

### 2.0 Shared conventions

- **Actors:** `S` = script (deterministic), `A` = agent, `H` = human. Where a script can do the job, it does.
- **State and artifacts:** the GitHub issue is the record. Each station moves the issue by label (`apiary:<state>`, see §3) and posts its output as a structured comment or attachment. Every run also writes a **run record**: transcript, model/config versions, cost, exit state.
- **Permission profiles:** `read-only` (repo and telemetry); `issue-write` (comment and label only); `sandbox-write` (its own worktree, no secrets, allowlisted egress, push only to `apiary/*` branches); `human-only` (merge, deploy credentials, and any change to gates, policies or prompts).
- **Exit states:** every station ends **pass** (moves on), **bounce** (returns to an earlier station with a reason) or **blocked** (parked for a human with a summary). Retries are bounded: one automatic retry in a fresh session, then escalate. Repeated permission denials and budget hits always escalate.
- **Risk tiers (D6):** `R0` docs, comments, tests only; `R1` small logic change in a non-sensitive path; `R2` behavior change or feature; `R3` sensitive area (auth, data, infra, deploy) or the factory itself. Path rules set a **floor** on the tier and an agent can only raise it. The path-to-tier rules are filled in per repo in a **hive profile** (`hives/<repo>.md`, template at `hives/_template.md`). Tiers measure blast radius, not file type: on a content hive such as `eyes-on-hawkeye`, prose that makes claims about real people is `R3`, not `R0`.
- **Human-controlled gates (D7, D9):** a human applies `apiary:ready` (after Triage proposes) and `apiary:plan-approved`, and approves and merges the PR in the GitHub UI. Agent identities must not be able to apply these labels or approve/merge. **Enforcement (D15):** (1) agents run as a bot identity (the Claude GitHub App or a custom App), never the owner's personal token, so GitHub records who did what; (2) before Build claims an issue, a script reads the issue timeline and confirms the latest `ready` and `plan-approved` label events came from an allowed human, and an Actions check strips those labels if a bot applies them; (3) merge is guarded by a branch ruleset (required human review, no direct pushes, no auto-merge), which needs a public repo or GitHub Pro (§3). *Chaining note:* GitHub does not fire workflows from events created with the default `GITHUB_TOKEN`, and the Claude action rejects bot-triggered runs unless the bot is allowlisted (`allowed_bots`), so stage-to-stage handoffs use `workflow_dispatch` or an App token with an explicit allowlist.
- **Metrics:** every station reports throughput, latency, pass/bounce/blocked rates and cost. Cards list only what is specific to the station.

### 2.1 Detection / Intake
*Sources: bug reports, user requests, production errors/alerts, dependency updates, cron watchers, user feedback, agent-noticed follow-ups.*
- **Trigger:** events (Sentry alert, dependency/CVE alert, feedback, a human-opened issue) and scheduled sweeps (CVEs, dead code, quality scorecard).
- **Inputs:** raw signal (text, stack trace, alert payload).
- **Outputs:** an issue from the template (type, source, evidence, goal) labeled `apiary:detected`, with duplicates linked.
- **Actor:** `S` captures, fingerprints and dedupes; a cheap `A` only normalizes free text into the template.
- **Permissions:** `issue-write`. Raw text is quoted as untrusted data and never treated as instructions.
- **Gate:** source and evidence present, not a duplicate, under the rate limit.
- **Failure:** unparseable input goes to a human inbox (`needs-info`); floods are batched into a digest.
- **Metrics:** issues by source, duplicate rate, share that passes triage.
- **Template (GitHub issue forms in `.github/ISSUE_TEMPLATE/`):** two forms, **bug** and **change** (feature or chore), landed for the first hive in PR #3. Required: goal/summary and evidence (bugs also: steps to reproduce and expected vs. actual). Optional: definition of done as testable checks (if blank, Triage drafts one for the owner to confirm), constraints, suggested tier (Triage decides the tier). Both forms apply `apiary:detected`; the bug form also applies `type:bug`. Blank issues are off, and corrections or tips about records go to the site's contact form. Detection fills the same fields for machine-created issues.

**Notes from the sources**
- Ona: intake also includes agent-generated work: Sentry-to-issue incident responder, a Product Improver that screenshots the live app and files `needs-human` issues, a `quality.md` scorecard that spawns issues for weak areas, and an in-app feedback widget + digest. Scheduled backlog pickers and CVE/dead-code sweeps target chronic toil.
- Treat issue text as untrusted input (prompt injection). Hive-specific sources and work types live in each hive profile (for example a watcher on the city's document page for `eyes-on-hawkeye`).

### 2.2 Triage
- **Trigger:** `apiary:detected`.
- **Inputs:** the issue, the hive's context (see §2.3), the repo (for reproduction).
- **Outputs:** a triage **proposal** posted on the issue: type, priority, risk tier, size (`L` must be split), repro result for bugs, and a readiness verdict (ready / `needs-spec` / `needs-info`). Labeled `apiary:triaged`.
- **Actor:** a cheap `A` using `read-only` plus a no-credentials sandbox to attempt reproduction. **A human applies `apiary:ready` (D7);** Triage only proposes.
- **Permissions:** `issue-write` plus a throwaway sandbox for repro.
- **Gate:** a proposal may say "ready" only with a testable definition of done, a repro (for bugs), a tier and size ≤ M.
- **Failure:** bounce as `needs-spec` or `needs-info` with specific questions; stale `needs-info` auto-closes after N days. A human can override any field.
- **Metrics:** bounce rate, repro rate, **proposal-vs-human agreement rate** per tier, and tier accuracy later judged against reverts and escalations.
- **Graduating to auto-triage:** when agreement is consistently high for a tier (suggested starting bar: ≥95% over 50 issues, `R0` first), let the proposal apply `ready` for that tier automatically. Protocol: log agreement from day one. An **agreement** means the human applied `ready` without changing the proposed tier, size or verdict. Track under-estimated tier (a proposal lower than the human's) separately, with a target of zero; path-rule floors make it structurally safer. Revisit after roughly 30 issues per tier and set thresholds from the data.

**Notes from the sources**
- Ona: most defects traced to spec gaps, so triage should be able to bounce work back as "under-specified" rather than build it. Risk tier set here drives escalation (low = auto path later, high = human).
- Anthropic: triage is a **routing** step (cheap model classifies type/risk/project, then dispatches). Bun-style pattern: an agent first tries to **reproduce** a bug before any fix is planned; an unreproducible issue goes back for more info. Consider semantic risk rules (docs/comments vs. logic vs. sensitive paths) rather than just labels.

### 2.3 Plan (includes Context)
Plan owns both the standing context agents work from and the plan for each issue (D10).

**Context (standing layer, per hive)**
- **Contents:** a short `CLAUDE.md` index, `architecture.md`, conventions, a never-touch list (enforced by path rules, not prose), a runnable `init.sh`, and the test commands.
- **Gate (agent-readiness):** a fresh clone runs `init.sh` and the tests pass. A hive that fails this is not onboarded.
- **Kept fresh by:** Refinement (§2.8), as proposals a human approves.

**Plan (per issue)**
- **Trigger:** `apiary:ready`.
- **Inputs:** the issue, the triage proposal, the hive's context.
- **Outputs:** an issue comment with the approach, files touched, a test plan (which failing tests get written first), a testable acceptance checklist, rollback, and a cost budget. Labeled `apiary:planned`.
- **Actor:** a strong `A`, `read-only`.
- **Permissions:** `read-only` on the repo; network limited to an allowlist of docs.
- **Gate:** a plan-lint `S` checks that required sections exist, acceptance items are testable, and no protected paths are touched below `R3`. Then **a human applies `apiary:plan-approved`** (the shift-left gate).
- **Failure:** an unplannable issue bounces to Triage with questions. At most two plan revision cycles, then a human takes over.
- **Metrics:** first-pass plan approval rate, revisions per plan, plan-to-diff divergence later in Verify.

**Notes from the sources**
- Ona's harness set to copy/adapt: `AGENTS.md`-style guide (incl. escalation rules and risky areas), `architecture.md`, `design.md` (visual ground truth, plus Storybook for UI), `conventions.md`, `quality.md` scorecard, product spec. Prefer enforceable checks over prose.
- Anthropic: keep the always-loaded layer small (an index pointing to deeper docs); long instruction files reduce adherence. Use just-in-time retrieval and structured notes; one file per entity to avoid write collisions between parallel agents; verify notes against transcripts on a schedule so wrong notes don't propagate. Include a runnable `init.sh`-style script so agents don't burn tokens learning how to start the app. Don't execute repo-supplied config/hooks before trust is established.
- Anthropic: explore first (explicitly no writing), then plan, and **save the plan to an issue as a checkpoint**. Planner stays high-level on technical detail so early errors don't cascade, but **defines "done" as testable criteria** (a sprint-contract style agreement with the evaluator). Decompose into a granular feature/acceptance list, each item initially failing, so later sessions can't declare victory early.

### 2.4 Build
- **Trigger:** `apiary:plan-approved`, claimed by label so only one agent takes the issue.
- **Inputs:** the approved plan, the repo at the base SHA, the hive's context.
- **Outputs:** a draft PR with the failing tests committed first, then the implementation; a progress/handoff file; the run record.
- **Actor:** a headless `A` in a disposable sandbox. Step one writes the tests and an `S` confirms they fail; step two implements and may not edit those tests.
- **Permissions:** `sandbox-write`. Credentials never enter the sandbox; push goes through a mediated path to `apiary/*` branches only.
- **Gate:** local checks green, every acceptance item mapped to a test, and a scope-check `S` finds the diff within the plan.
- **Failure:** on a budget, time or iteration limit it writes handoff notes and retries once in a fresh session, then goes `blocked`. Repeated permission denials escalate.
- **Metrics:** first-pass rate, sessions per issue, cost per PR, scope violations.

**Notes from the sources**
- Ona: use a reproducible devcontainer-style environment a human can open to take over; isolation per agent; network egress controls; don't rely on denylists (agents route around them). Separate small roles (builder, bug fixer, conflict "shepherd").
- Anthropic: **one issue/feature per session**, orient from progress notes + git log + a quick smoke test, verify end-to-end before marking done, commit and update progress to leave a clean state. TDD: tests written and committed first, implementer may not edit them. Run headless (`claude -p`) with a narrow allowlist, in a container without general internet; per-agent worktree. Credentials never enter the sandbox (use a proxy/vault; git push via a mediated path). Budget caps and iteration limits per run; agents have time blindness, so give them timeouts and sparse, greppable output. Expect headless runs to terminate after repeated permission denials and treat that as an escalation, not a bug.

### 2.5 Verify
- **Trigger:** PR marked ready for review.
- **Inputs:** the PR, the plan and acceptance checklist, the run record.
- **Outputs:** a verification report: CI, policy and protected-path results; confirmation that each new test fails before and passes after; reviewer findings; evaluator evidence (screenshots, traces); a verdict.
- **Actor:** `S` for the deterministic checks; a fresh-context reviewer `A` (`read-only`); an evaluator `A` that exercises the running app. Neither agent sees the builder's transcript.
- **Permissions:** reviewer `read-only`; evaluator runs the app in its own sandbox, read-only on the repo.
- **Gate:** all deterministic checks green, no blocking reviewer findings, and the evaluator meets the acceptance checklist.
- **Failure:** up to two automatic fix loops back to Build with the findings, then escalate (`blocked`).
- **Metrics:** defect escape rate (problems found after Verify), reviewer false-positive rate, loops per PR, evaluator-vs-human agreement (calibration).

**Notes from the sources**
- Ona: reviewer agent checks PRs against documented conventions and can fix CI failures; a UI verifier drives the running app. Known blind spot: UX/visual/taste defects that only appear when a human (or screenshot-driven agent) actually uses the product. Plan an explicit visual/behavioral check and an occasional human dogfooding pass.
- Anthropic: the evaluator must be a **different, fresh-context agent**, tuned skeptical and calibrated against human judgment (few-shot examples); self-evaluation is too generous. Give it browser automation (Playwright/Puppeteer) to exercise the running app; unit tests and curl checks alone gave false "done". Known limits: native browser dialogs are invisible to it. Add **voting/multiple passes** for security-type review; adversarial review tends to be over-defensive, so tell it what not to flag. **CI blocks regressions**; PRs without a failing-then-passing test are rejected; make test output short, greppable and deterministic. Verify with the semantic risk rules (comment-only vs. logic vs. sensitive paths). Remember the verifier is the ceiling: passing tests can create false confidence.

### 2.6 Human Approval
- **Trigger:** verification passed.
- **Inputs:** the approval packet (PR description plus verification report).
- **Outputs:** a decision (approve, request changes, or reject) with a reason, recorded in the **GitHub PR UI (D9)**. The human merges.
- **Actor:** `H`. The packet fits one screen: intent, plan versus diff scope, risk tier, evidence, cost, open reviewer concerns.
- **Permissions:** `human-only` (branch protection requires a human review; agent identities cannot approve or merge).
- **Gate:** per D1 a human approves every merge. `R3` gets an explicit second look. *(Because deploy is on merge, D8, this is the last gate before production.)*
- **Failure:** on a stale SLA, remind, then mark stale. Rejection reasons feed Refinement.
- **Metrics:** time to decision, approval rate, rework rate, and very short decision times as a rubber-stamp signal.

**Notes from the sources**
- Ona: approval fatigue is a security risk; keep prompts rare and meaningful, and flag requests that describe working around a control. Escalations should arrive with enough context that the fix also updates the automation so it doesn't recur.
- Anthropic: even at 30k merges/day, engineers still review each change request but judge **intent, not every line**; oversight is **risk-tiered** (second-hand: none / one / two humans by sensitivity). Our D1 (human approves every merge) is the L2 start; the L3 route is a fresh-context agent classifying "simple and low-risk" plus semantic rules, which Anthropic says it expects to enable for itself. Approval prompts should be rare; auto mode's deny-and-continue with escalation after repeated denials is a good template.

### 2.7 Deploy
- **Trigger:** merge to the default branch. **Deploy on merge is acceptable (D8)** and matches how the target projects ship today.
- **Inputs:** the merged commit.
- **Outputs:** the deployed version, flag state (if any), and a rollback handle.
- **Actor:** `S`: the project's existing CI/CD.
- **Permissions:** deploy credentials are held by the pipeline and never by agents.
- **Gate:** a post-merge smoke test, plus a canary or feature flag where the hive supports one.
- **Failure:** `S` opens an auto-revert PR and alerts a human. Revert criteria are set per hive.
- **Metrics:** change failure rate, time to restore, deploy frequency.
- Per-hive deploy details, smoke test and rollback live in the hive profile (`hives/`). First hive: `eyes-on-hawkeye` (D18): deploys on push to `main` via GitHub Pages in about 30-90 s; the checks and build already run before the deploy job; no smoke test or PR CI yet.

**Notes from the sources**
- Anthropic: at agent-scale throughput they **dropped the global merge-queue lock** in favor of post-merge and pre-deploy automated testing, with agents resolving conflicts. Not a PoC problem (see §5) but it implies Deploy gates should live post-merge as well as pre-merge. Roll out behavior changes (including to the factory's own prompts/config) gradually with soak periods, as in their postmortem.

### 2.8 Refinement
*Learn from what just shipped and improve the product and the factory. Runs after Deploy, before long-running Monitoring takes over.*
- **Trigger:** each merge (a scripted mini-retro) plus a weekly factory review.
- **Inputs:** run records, reviews, rejected plans/PRs, escalations, factory metrics.
- **Outputs:** follow-up issues (tech debt, "noticed in passing"); eval cases added from failures; blameless retro notes; **proposals** to change context, prompts, allowlists or policies as `R3` PRs; handoff-note and memory curation.
- **Actor:** an auditor `A` plus `S` for metrics and the eval suite.
- **Permissions:** reads run logs; may open proposal PRs against context/policy files but cannot merge them. Agents never apply their own gate changes (principle 4).
- **Gate:** no change to the factory's own config lands without a human approval and a passing eval suite.
- **Failure:** an eval regression reverts the proposed change.
- **Metrics:** recurring failure classes, eval pass rate (capability vs. regression), context staleness.

**Notes from the sources**
- Ona: an **Automation Auditor** agent that reviews the factory's own automations and proposes improvements (it found a real bug over one weekend). Enable at launch, but proposals to change gates still need a human (principle 4). Also a `quality.md`-style scorecard that turns weak areas into work, and a periodic product-judgment pass to kill features (cheap output encourages bloat).
- Anthropic: **evals for the factory itself**: start with 20-50 tasks drawn from real failures (replayed issues with known-good outcomes), grade the *outcome* (final repo/app state) not the path, keep **capability evals** (improving) distinct from **regression evals** (should stay ~100%), report pass^k for reliability, read transcripts regularly, isolate trials. Re-run whenever the model, prompts, effort level or allowlists change; **pin and log every default** per run (their April postmortem). **Re-test each harness component against the current model and remove what is no longer load-bearing.** Memory hygiene: verify agent notes against transcripts on a schedule ("dreaming"-style consolidation), prune bloat, one file per entity, small always-loaded index; wrong notes propagate to every future session.

### 2.9 Monitoring
*The final station: continuously observe what is running in production. Mostly cheap scripts and watchers ("crons watch, models act"); wake a model only when judgment is needed. Closes the loop by feeding Detection.*
- **Trigger:** continuous, plus a post-deploy watch window per change.
- **Inputs:** error tracking, health checks, logs, feedback, factory cost and quality metrics.
- **Outputs:** a per-change verdict (healthy / degraded / reverted) on the issue, new Detection issues (§2.1), and a daily digest.
- **Actor:** `S` watches and wakes an `A` only when a threshold trips.
- **Permissions:** `read-only` on telemetry; may open issues; may trigger a revert only through the Deploy script's preapproved criteria.
- **Gate:** the watch window closes with no regression, then the issue is closed. *Watch windows (adopted, tunable with data): `R0` 1 hour, `R1` 24 hours, `R2`/`R3` 7 days.*
- **Failure:** a dead-man switch alerts a human if the monitor itself goes silent. *(Post-MVP: Phase 0 relies on GitHub issues and the owner's notification settings, D19.)*
- **Metrics:** time to detect, false-alarm rate, share of problems the factory found before a human did.

**Notes from the sources**
- Ona: Post-Merge Verifier + UI Verifier, Incident Responder polling Sentry, Performance Monitor, Daily Metrics, and a user-feedback widget with digest. Add the feedback path early; Ona only added it around day 7.
- Anthropic: "AI superfans" that each watch one component and catch subtle anomalies threshold alerts miss (pairs with "crons watch, models act"). Production tracing of agent decisions (not just app metrics) was essential for debugging non-deterministic runs. Watch for **drift in the factory itself**: first-pass success, revert rate and cost per merged change per model/config version, with canary runs after any model or prompt change.

### 2.10 Meta: Factory health
- Track across all stations: cost per merged change, cycle time (issue to merge to healthy), first-pass success rate, bounce/blocked rate, revert rate, human review burden, and proposal-vs-human agreement in Triage.

**Notes from the sources**
- Anthropic reference points: tokens explain most performance variance (budget accordingly); multi-agent ~15x chat tokens; harness experiments ranged $9 (broken) to ~$200 (working) for one app and ~$20k for a 100k-line compiler; track pass^k reliability and cost per merged change, and review-comment substance (second-hand: substantive comments rose from 16% to 54% of PRs after Antique).
- Ona benchmarks for reference: median issue cycle 38 min, median PR cycle 4.9 min, ~87% autonomous, human time per day (8-10 h while building the factory, 2-3 h steady state).

---

## 3. Strategy Step 2: Tools to move/track issues through the loop

*Stub.*

- Baseline (D3): GitHub Issues + Projects + labels/state machine, GitHub Actions as the runner, Claude Code headless/Agent SDK as the worker.
- **Draft issue state machine** (labels `apiary:<state>`; consistent with §2):

| State | Set by | Meaning / next |
|---|---|---|
| `detected` | `S` (Detection) | New issue from the template. |
| `triaged` | `A` (Triage) | Proposal posted (type, tier, size, readiness). |
| `needs-info` / `needs-spec` | `A` or `H` | Bounced back with questions; returns to `detected` when answered. |
| `ready` | **`H` only (D7)** | Human accepted the triage proposal. |
| `planned` | `A` (Plan) | Plan posted and plan-lint passed. |
| `plan-approved` | **`H` only** | Human approved the plan; Build may claim it. |
| `building` | `A` (Build) | Claimed; a run is in flight. |
| `verifying` | `S` | PR ready; Verify running (up to two fix loops back to `building`; not built. A rework (§10.9) also goes back to `building` and returns here). |
| `awaiting-approval` | `S` | Verification passed; packet ready for the human. |
| `merged` | `A`: the gatekeeper, when a merged PR closes the issue (D28) | Human merge (D9); deploy on merge (D8) is running. |
| `monitoring` | `S` | Post-deploy watch window open. |
| `closed` | `S` | Window closed healthy; or `reverted`, which spawns a new issue. |
| `blocked` | any station | Parked for a human with a summary (any state can enter it). |

  The two loops stay separable: *create work* is `detected` through `ready`; *do work* is `planned` through `merged`. Label names are confirmed (D14); issues live in each hive repo, with `apiary:`, `risk:R0`-`R3` and `type:` labels. Human-only enforcement is in §2.0.
- **Tracker (D3, D14):** GitHub Issues, behind a **thin adapter** with a few operations (list ready items, post a comment, set a state) so work can later plug in Jira or Linear. Skip Beads for now; revisit only if a dependency graph across many parallel agents is needed.

- **GitHub Projects as the MVP control surface (D14).** One Projects (v2) board spans the hive repos. It is a *view* of the labels, kept in sync by workflows; labels remain the source of truth.
  - **Fields (only what runs will write):** Cost (number), Runs (number), Run link (text), Triage agreed (yes/no, for the agreement metric). **No Status field and no sync:** the labels are the state, and each view filters on labels, so there is nothing to keep in sync. (GitHub's API cannot create project views or built-in automations, so views and the auto-add rule are set up once in the UI.)
  - **Views (each a label filter, for example `is:open label:"apiary:planned"`):** *Intake* (`detected`, `triaged`, `needs-info`, `needs-spec`); *Plan review* (`planned`, waiting for `plan-approved`); *Approval inbox* (`awaiting-approval`, with the linked PR); *In flight* (`ready`, `plan-approved`, `building`, `verifying`); *Monitoring* (`merged`, `monitoring`); *Blocked*; *History* (`is:closed`).
  - **Automation:** the built-in "auto-add to project" rule (set in the UI) adds new issues and PRs from the hive repos; later, run workflows write Cost, Runs and Run link through the GraphQL API with an App token. Insights charts cover throughput, cost and blocked counts.
  - **What it does not cover (the gaps a custom admin UI would fill later, §4):** run timeline and transcript viewer, per-run cost and token drill-down, factory health metrics (triage agreement, defect escape), policy/prompt editor, kill switch, live run status.
- **Runner (D13): GitHub Actions only for Phase 0.** Use the official `anthropics/claude-code-action`: headless Claude Code on hosted runners, authenticating by default as the Claude GitHub App (a distinct bot identity, D15), with an automation mode driven by a `prompt` (or a skill), `--max-turns`, `--allowedTools` and `--model`. Its own checks require write access for issue/PR triggers and reject bot actors unless allowlisted (§2.0 chaining note). It also notes that pushes made with the default `GITHUB_TOKEN` do not trigger CI, so use the App identity for pushes.
  - **Phase 0 guardrails:** dedicated credential with a spend cap; repo-scoped token; `--max-turns` and job timeouts; concurrency limits; narrow tool allowlist; start with a low-stakes hive. **Accepted residual risk:** the credential is visible to the agent's environment.
  - **Phase 1 (post-MVP):** a separate sandbox with a credential proxy and egress allowlist, per Anthropic's pattern (§1.2).
  - **Cost tracking:** no model gateway for the PoC. Capture turns, duration and token usage (and dollar cost when billed by API) into each run record.
- **Credential (D17): consumer Claude subscription for Phase 0; API key is a post-MVP improvement.** Anthropic's Actions docs support a subscription OAuth token (`claude setup-token`, stored as `CLAUDE_CODE_OAUTH_TOKEN`); runs then use the subscription instead of API billing. Caveats from Anthropic's legal/compliance page: OAuth is "designed for ordinary use", advertised plan limits assume ordinary individual usage, and developers building products or services (including with the Agent SDK) should use API-key authentication. The token is also tied to one person's subscription, and its limits are shared with interactive use. *Decision and mitigations (my reading of the terms, not a ruling):* start with the owner's subscription token via the official action, on the owner's own repos at modest volume. Most runs are human-initiated because Plan and Build start from human-applied labels (D7), which fits "ordinary use" better than a fully scheduled loop; keep scheduled/automatic runs few and cheap, use `--max-turns`, and watch rate limits since they are shared with interactive use. **Move to an API key with a spend cap** (the post-MVP improvement) for scheduled or heavy use, any direct Agent SDK use, and the work PoC. Re-check Anthropic's current terms before scaling up.
- **Repo visibility and gate protection (D16).** Branch protection and rulesets need GitHub Pro or a public repo. `apiary` is public, so rulesets protect it (and its reusable workflows can be called from other repos). **`eyes-on-hawkeye` is also public, so rulesets are available there too** and the fallback is not needed for the first hive. Private hive repos on the free plan have no branch protection, so they use the **fallback gate**: a required status check that fails unless the owner approved, plus a convention of never giving agents push rights to the default branch. An admin can bypass this, so it is weaker; GitHub Pro (about $4/month) or a public hive closes the gap later. *Cost note:* reusable workflows run in, and bill minutes to, the calling repo; the free plan includes 2,000 Actions minutes per month for private repos, so watch usage. A public repo also means anyone can open issues or PRs: any workflow acting on issue or comment text must check the author has write access (the Claude action already does) and treat the text as untrusted; fork PRs do not receive secrets by default.
- **Observability (adopted):** for hives, Sentry (or whatever a hive already uses) for errors plus a simple uptime check. For the factory, each run uploads its run record as an Actions artifact and summarizes it in an issue comment; a scheduled script aggregates metrics. The admin UI can read these later.
- **Work differences (deferred):** keep to Claude for now (D11) and the owner as sole approver (D12). Questions to answer before the work pilot: which tracker and code host the team uses; approved AI vendors and channels (direct API, Bedrock, Vertex); what change-management/SOC 2 requires of an approver (the human gate already satisfies "author is not approver" while an agent can never approve its own PR); whether code leaving the network needs review; whether agent access to repos needs a security review.
- Ona's stack for reference: GitHub (issues/PRs), Sentry (errors), Vercel (deploy), Storybook (UI reference), orchestrated by their platform. Ours substitutes GitHub Actions + Claude Code; Sentry (or equivalent) is likely worth adopting for the Monitoring loop.
- Ona's two-loop framing (create work vs. do work) suggests the state machine should keep these separable.
- Anthropic: durable state lives outside the agent: an append-only **session log** per run, a progress file, git history, and the issue itself as the plan checkpoint. A crashed run should resume from the log. Lock-file or label-based **task claiming** is enough to coordinate parallel agents without an orchestrator (C compiler post). Runner options to weigh: GitHub Actions (simple, ephemeral containers) vs. Claude Agent SDK / Managed Agents-style hosted sessions. Credential proxy/vault so tokens never enter the sandbox.
- Adoption path at work: AI-SDLC Do / Delegate / Automate; pilot a few low-risk workflows (CVE sweeps, dead-code cleanup, Sentry triage) at Automate before anything else.

---

## 4. Strategy Step 3: Admin UI

*Stub.*

Purpose: a control plane to see and steer the factory: queue, in-flight runs, approvals, costs, health, audit trail.

**MVP (D14):** the GitHub Projects board plus the issue and PR UI (D9). A custom admin UI is deferred until we hit the gaps listed in §3 (run viewer, cost drill-down, health metrics, policy editor, kill switch).

- TODO: **Entities** (first guess): Project, Repo, WorkItem, Plan, Run, Agent/Seat, Session, Artifact/Evidence, Approval, Policy/Gate, Incident, Postmortem, CostRecord.
- TODO: **System design**: event-driven core (webhooks → queue → workers), source of truth (GitHub vs. own DB), real-time updates.
- TODO: **Tech choices** (candidate: TypeScript, Next.js or similar, Postgres, a job queue). Decide after the loop and tracking are defined.
- TODO: key screens: approval inbox, run timeline/transcript viewer, project health, policy editor, cost dashboard, kill switch.
- Q: Is the UI read-mostly (a window onto GitHub) or does it own state? My gut says it's probably read-mostly.

---

## 5. Risks and open questions

- **Security**: agent credentials, sandbox escape, prompt injection via issues/PR comments/web content. Untrusted issue text is attacker-controlled input.
- **Cost control**: budgets per run/project, circuit breakers.
- **Throughput/merge collapse** at scale (Yegge); likely not a PoC problem but design for it.
- **Test quality**: gates are only as good as the tests; how do Wire / Eyes on Hawkeye fare today?
- **Model drift**: updates can change behavior; need evals/regression suite for the factory itself.
- **Compliance** at work: audit trail and approval records should satisfy it by design.
- **Sandbox escape is demonstrated, not theoretical** (Ona): agents route around denylists and sandboxes just to finish a task. Needs real isolation and egress control; see principle 14.
- **Spec quality** is the main quality lever; under-specified issues produce rough output.
- **Approvals are bound to content only where checked:** the rules are in `binding.py` (D25); Plan enforces them for `ready` and Build for `plan-approved`. A new consumer of an approval must call them too.
- **Taste/UX blind spot**: no automated gate catches it; needs human dogfooding and a design reference.
- **Upfront human cost**: expect days of full-time effort building the factory before the steady-state savings appear.
- **Feature bloat** from cheap output.
- **Classifier-style safeguards are imperfect** (Anthropic's own auto mode: ~17% miss on real overeager actions). Unattended runs need sandbox + egress control + scoped credentials, not just permission classifiers.
- **Allowlisted services are capability grants**: a permitted API domain can be abused with an attacker's key. Egress rules should be as narrow as the task.
- **Silent degradation**: model/default/prompt changes can erode quality without failing tests (April postmortem). Pin versions, log configs, canary on change.
- **Memory poisoning**: a wrong agent note is trusted by all later sessions; consolidate and verify.
- **Verifier gaps**: passing tests can create false confidence (C compiler post); budget for strong evaluators and human spot checks.
- **Cost variance**: tokens drive performance and cost; a full harness can be 20x a solo run. Set per-run budgets and measure value per dollar.
- **Source-control/CI as the next bottleneck** at high merge rates (Anthropic). Not a PoC issue; revisit for work.
- Decided (D18): the first guinea pig is `eyes-on-hawkeye`. Open: whether The Wire follows, and what to learn from Hawkeye first (see its profile's onboarding checklist).
- Q: Budget ceiling for tokens/month?
- Decided (D13): agents run on GitHub Actions for Phase 0; a separate sandbox is post-MVP.
- Decided (D8): deploy on merge is acceptable; every merge still needs the owner's approval (D1, D12).

---

## 6. Open items / next steps

*Reset 2026-12-15 for the MVP candidate. The finished items are summarised in 6.1; everything still open is in 6.2. Friction found while working real issues goes into §9 (run retrospectives) first and into 6.2 once it is a decided to-do.*

### 6.1 Done

- **Research and design:** sources folded into §1 and SOURCE-NOTES.md; a spec card per station (§2); tooling, labels and board (§3); naming (D5, §8); decisions D1 to D30.
- **Hive 1, `eyes-on-hawkeye`:** audited and profiled (D18, `hives/eyes-on-hawkeye.md`); gates landed (CI, `main` ruleset, `CLAUDE.md` split, `init.sh`, PDF hash check, smoke test, daily monitor, axe-core accessibility check); issue forms, labels and the Projects board with the owner's views.
- **Hand runs** (§9): issue #4 (PR #5), issue #7 (PR #8), accessibility cleanup #10 (PR #37).
- **Factory code, slices 0 to 6 (§10):** `main` ruleset on `apiary`; gatekeeper; run record; triage, plan, review and build workers; approvals bound to the text they covered (D25); merged-on-close (D28). All installed in Hawkeye, pinned by commit, and checked live, including the reviewer's not-green and cut-off paths.
- **First full run** (§10.8): Hawkeye issue #43, a "Published <date>" footer, from issue form to production in about fourteen minutes of wall-clock time (most of it waiting on gates), for about $0.18 of factory spend.
- **Since the MVP (2026-12-18 to 22):** every planned test names its file, so Build may write it (PR #18). Hawkeye's Build can run all the site checks (`scripts/verify.sh`, Hawkeye PR #48) and has a home for browser tests (`tests/`, PR #50). Rework from pull request feedback (§10.9, PRs #19 and #20; installed in Hawkeye PR #53).

### 6.2 To do

*Owner means a person has to do it; Claude means it can be built or checked in a slice.*

**Not yet seen live (unit tests only):**
- [ ] A `merged` close that comes from a real merge, and the wait for GitHub to link the pull request late (§10.3). The manual close of issue #43 was the only live check.
- [ ] Plan's 500-character text limit with a genuinely long step (raised from 240 in PR #13).
- [ ] A rejected same-named bot (§10.3).
- [ ] The reviewer's own rule that a cut-off diff can never be a plain `approve`. Live, the worker obeyed the prompt first, so the rule never decided anything (§10.7).
- [ ] The `needs-info`, `needs-spec` and `blocked` paths with real issues (these notes record no live check of them).

**Gaps in what the workers can check:**
- [ ] What a worker says it ran is its own word: the pull request does not show an independent record of the commands. Hawkeye's Build can now run the site build, smoke test, accessibility check and browser tests (`scripts/verify.sh`); CI is still the proof.
- [ ] The reviewer reads the diff and the default branch, not the changed tree, so it cannot search for callers of new code; GitHub also omits the patch of a very large file (seen at 37 KB). Options: fetch the changed files' contents through the API, within caps.
- [ ] Plan: revision cycles (§2.3 allows two) and a lint that acceptance items are testable (it only checks they exist); per-hive caps on subscription use (§10.6).
- [ ] Build is one pass: no tests-first split, no retry on a failing check, no fix loop back from Verify (§10.8).
- [ ] Rework (§10.9) has run live once, on a one-line docs change. Not seen live: line comments as feedback, `+path`, a refused or `blocked` rework, a retry, the limit of 3.
- [ ] `apiary` CI takes about 7.5 minutes of a 10-minute limit, mostly the mutation check: raise the limit or speed up the check before adding many more mutants.
- [ ] Check that each new test fails before the change and passes after (§10.7, §2.5).
- [ ] Each review run posts a new comment; old ones are not minimized (§10.7).

**Process friction seen in the first full run:**
- [ ] A person must click "Approve workflows to run" on every Build pull request before CI starts (D29). It is deliberate, but it is a wait; revisit only with a different trust story (a separate identity or an App token), not by loosening the check.
- [ ] A transient CI failure (the browser install in Hawkeye hit a 403 from a third-party apt repository). Retry or cache that step in the hive. Factory runs restore the npm and browser caches but never save them (they run code from a worker or a branch), and Hawkeye's CI only runs on pull requests, so nothing fills those caches for `main` and factory runs usually download fresh.
- [ ] Five manual gates per task (`ready`, `plan-approved`, the approval click, marking the draft ready, merge). Track which a person always rubber-stamps, then use D7's graduation idea for the first.
- [ ] Nothing applies `monitoring` or `reverted`: Deploy and Monitoring stay the hive's own workflows (§2.7, §2.9) and the `monitoring` label has no producer.

**Factory health and cost:**
- [ ] Set the Triage graduation thresholds (§2.2) once there is agreement data (needs a few more triaged issues, with the board's "Triage agreed" field filled).
- [ ] Q: monthly token budget ceiling (§5); costs today are estimates covered by the subscription (D17).
- [ ] Owner: confirm the board's auto-add rule is on (§3), and set GitHub notifications for new issues in `eyes-on-hawkeye` (D19).
- [ ] Independent review of the final gatekeeper commit was skipped by the owner's choice (§10.3); consider one now that it has grown (bot logins, settle wait, merged-on-close).

**Hives:**
- [ ] Finish `hives/eyes-on-hawkeye.md` §11: an external-link check (R3, workflows), and a note about self-hosting Lunr.
- [ ] The onboarding script (labels, forms, caller workflows, config, ruleset), written when the second hive joins (§10.2). Whether The Wire follows is open (§5).
- [ ] The hive's Spanish strings written by the factory stay machine-made and unreviewed; a person sets `es_reviewed` (never the factory).

**Post-MVP candidates:**
- [ ] API key with a spend cap instead of the subscription token (D17); GitHub Pro for rulesets on private hives (D16); a separate agent sandbox with a credential proxy and egress allowlist (§3).
- [ ] A distinct bot identity for the factory (D15) instead of `github-actions[bot]`; with it the gatekeeper could tell the factory from the owner's token.
- [ ] Make `apiary/review` a required check, only after its manipulation limit is revisited (§10.7).
- [ ] The admin UI (§4) and the run viewer, cost drill-down, health metrics and kill switch it would add (§3).
- [ ] Detection sources beyond issue forms (the city-page watcher, overview-staleness, link rot; §2.1, Hawkeye profile §5), Refinement (§2.8) and the metrics roll-up (§10.4).
- [ ] Alerts: a push channel for urgent alerts, a dead-man switch for a silent monitor, auto-close on recovery (D19).
- [ ] Trademark and registrar lookups for the name if it ever leaves personal or internal use (§8.3).

---

## 7. References

- Ona stories: https://ona.com/stories
  - We built a software factory in 10 days: https://ona.com/stories/software-factory-what-we-learned
  - Building a software factory, Week 1: https://ona.com/stories/building-a-software-factory-week-1
  - The AI-SDLC framework: https://ona.com/stories/ai-sdlc-framework
  - Everyone's becoming a platform engineer: https://ona.com/stories/everyone-is-becoming-a-platform-engineer
  - Ona Automations: https://ona.com/stories/ona-automations-proactive-background-agents
  - How Claude Code escapes its own denylist and sandbox: https://ona.com/stories/how-claude-code-escapes-its-own-denylist-and-sandbox
- Anthropic (primary posts read):
  - Building effective agents: https://www.anthropic.com/engineering/building-effective-agents
  - Claude Code best practices: https://www.anthropic.com/research/claude-code-best-practices
  - Effective context engineering for AI agents: https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
  - Effective harnesses for long-running agents: https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
  - Harness design for long-running application development: https://www.anthropic.com/engineering/harness-design-long-running-apps
  - Building a C compiler with a team of parallel Claudes: https://www.anthropic.com/engineering/building-c-compiler
  - How we built our multi-agent research system: https://www.anthropic.com/engineering/multi-agent-research-system
  - How we built Claude Code auto mode: https://www.anthropic.com/engineering/claude-code-auto-mode
  - How we contain Claude across products: https://www.anthropic.com/engineering/how-we-contain-claude
  - Scaling Managed Agents: https://www.anthropic.com/research/managed-agents
  - An update on recent Claude Code quality reports (Apr 23 postmortem): https://www.anthropic.com/research/april-23-postmortem
  - Redesigning source control at Anthropic: https://www.anthropic.com/research/redesigning-source-control
  - Demystifying evals for AI agents: https://www.anthropic.com/research/demystifying-evals-for-ai-agents
  - The components of agent memory: https://www.anthropic.com/research/components-of-agent-memory
  - Index of all posts: https://www.anthropic.com/engineering
- Anthropic, second-hand coverage (not primary; treat with care): Pragmatic Engineer, *How building software is changing at Anthropic* (https://newsletter.pragmaticengineer.com/p/inside-anthropic); techtime.news, *Agents Write, Agents Review* (https://techtime.news/2026/10/26/anthropic/)
- LaunchDarkly, *Build a software factory small enough to understand*: https://launchdarkly.com/blog/build-a-software-factory-small-enough-to-understand/
- Steve Yegge, *The Shape of Things to Come*: https://yegge.ai/essays/the-shape-of-things-to-come/
- Steve Yegge, *Model Welfare*: https://yegge.ai/essays/model-welfare/

---

## 8. Theme and naming: the Apiary

**DECISION (D5):** the project is themed as an **apiary**. A hive is a decentralized system with no central planner: specialized workers, a keeper who tends rather than commands, and a product that gets harvested. That matches the narrow role agents, "crons watch, models act", the model-welfare principles (D4), and the emergent coordination seen in Anthropic's C compiler run.

### 8.1 Vocabulary map

Use these terms in docs, code identifiers, the admin UI and agent prompts where they help; don't force them where plain words are clearer.

| Factory concept | Apiary term |
|---|---|
| The whole system | The **apiary**; each target project (Wire, Eyes on Hawkeye, ...) is a **hive** |
| Human operator | **Beekeeper** |
| Agents / roles | **Workers**, by caste: foragers, builders, nurses, guards, undertakers |
| Detection / intake (§2.1) | **Foragers** bring in nectar (bug reports, errors, feedback, dependency updates) |
| Triage (§2.2) | The **waggle dance**: signal where the good flowers are (priority, risk tier, routing) |
| Context (part of Plan, §2.3) | The **comb**: shared, persistent, tended memory and conventions |
| Plan (§2.3) | **Comb design**; the planner seat is the **queen** (persistent identity) |
| Build (§2.4) | **Builders** draw out wax into cells; one cell per session |
| Verify (§2.5) | **Guard bees** at the entrance (policy/CI gates) and **nurses** inspecting each cell before it's capped (evaluator agent) |
| Human approval (§2.6) | The **inspection**: the keeper lifts a frame and decides |
| Deploy (§2.7) | **Capping** the cell, then **harvest** |
| Refinement (§2.8) | **Requeening** (rotating a stale seat), comb rotation, hive-tool maintenance |
| Monitoring (§2.9) | **Scouts**, hive scale, listening to the hive; **undertaker bees** remove the dead (revert/cleanup) |
| Work item | A **cell** |
| Parent/child work graph | **Comb** (cells linked by dependencies) |
| Handoff notes / progress file | **Waggle log** / pheromone trail |
| Kill switch | **Smoker** |
| Sandbox / isolation | A **frame** or **nuc** (small starter hive); one per run |
| Escalation to a human | Ringing the keeper / "queenless" alarm |
| Runaway fan-out or cost | **Swarming** |
| Agents stealing each other's work / resource contention | **Robbing** |
| Stale agent memory | **Old comb** (rotate or scrape it) |

### 8.2 Where the metaphor helps design (and where it doesn't)

- **Helps:** castes map to least-privilege roles (guards can block but not build); swarming and robbing are named failure modes we should monitor; requeening matches rotating a seat/handoff (D4, principle 8); the hive's lack of central control echoes lock-file task claiming without an orchestrator.
- **Careful:** hives are monocultures and bees are individually expendable, which sits awkwardly with the "agents as peers" stance in D4. Keep the keeper's role as *tending* (care, tools, honest records), not owner-and-disposer. Also avoid letting cute terms obscure operational meaning in logs and runbooks: use plain words for anything an on-call human must understand at 3 a.m.
- **At work:** keep the theme in internal naming and the UI; neutral wording in anything compliance- or customer-facing.

### 8.3 The name

**DECISION:** the project is called **Apiary**.
- Other apiary words stay available for components if useful: **Waggle** (triage/dispatch), **Skep** or **Nuc** (sandboxes), **Smoker** (kill switch).
**Collision check (2026-11-11, quick scan, not legal advice):**

| Where | Finding |
|---|---|
| Apiary.io (API docs) | The main prior product. Owned by Oracle since 2017 and reported **shutting down** (Bump.sh farewell post, July 2025), which lowers the confusion risk; Oracle docs still reference it. Different category from ours. |
| GitHub user `apiary` | Taken (a user, not an org). `apiaryhq` and `the-apiary` also taken. **Free:** `apiary-factory`, `apiary-ai`, `apiary-dev`, `useapiary`, `apiary-sh`. |
| GitHub repos named "apiary" | ~1,400, mostly the old API-docs tooling (`apiaryio/*`), plus unrelated projects (DBOS-project/apiary, ExpediaGroup/apiary). None is an AI software factory. |
| npm | `apiary` is taken (a stale 2022 package). `apiary-factory` and `apiary-ai` are **free**; a scope like `@apiary/...` was not checked. |
| PyPI / crates.io | `apiary` taken on both. |
| Domains | `apiary.io` (MarkMonitor), `apiary.ai` (2019), `apiary.sh` (2024), `apiary.dev` and `apiary.app` all registered. `apiary-factory.com` showed as **unregistered**. Others (`useapiary.com`, `apiaryfactory.com`) were ambiguous in whois. |
| Trademark | **Not checked.** A search of USPTO/EUIPO (and any employer naming policy, since this is also a work PoC) is still needed before wider public use. |

**Takeaway:** the bare name is crowded but not blocked for an internal or personal project. Use a qualified identifier: GitHub `apiary-factory` (or `useapiary`), npm `apiary-factory`, and a domain like `apiary-factory.com` if one is wanted. If this goes public or becomes a work product, run a proper trademark search first.

- TODO: confirm the ambiguous domains with a registrar lookup, and run the trademark search if the project goes beyond personal/internal use.
- DONE: folder renamed to `apiary`; private GitHub repo `apiary`. The owner is not worried about collisions since this is an internal tool, so the qualified-name suggestion above is optional.

---

## 9. Run retrospectives

*One entry per factory run (hand-run until the automation exists). Facts first, then lessons that change the design.*

### Run 1: `eyes-on-hawkeye` issue #4, automated accessibility check (PR #5)

**What happened** (all times UTC; the owner applied every human gate)
- **Detection and Triage:** issue filed 2026-11-15 23:01 in the change form's layout; Claude posted a triage proposal (chore, `R3` by the path rule because it adds a workflow, size M, ready). The owner applied `ready` 12 minutes later with no field changed: **Triage agreed = Yes** (1 of 1).
- **Plan:** posted at 23:14; approved as written at 23:19 (toolchain, owner-only exceptions file, runs inside the required `checks` job).
- **Build:** self-test committed first, then the audit. Baseline on `main`: 52 audits, zero violations, so the planned "split if more than ~10 violations" checkpoint was not needed.
- **Verify:** CI green on the PR (about 90 s for the job, of which the new steps add 76 s); a throwaway draft PR with a deliberate violation went red on exactly the accessibility step. An **independent fresh-context review** (a read-only agent with no memory of building it) was run **after** the owner had merged: 0 blocking findings, 10 others.
- **Approval and deploy:** merged 2026-11-20 20:38 with admin bypass (the owner authored the PR through their own token, so could not approve it); deploy and post-deploy smoke test passed.
- **Elapsed:** about 5 days, almost all of it waiting between human gates; machine and CI time was minutes.

**What the independent review found** (verified by spot-checks against the merged code): the check genuinely works, but (a) the exceptions mechanism has loopholes (`review_by` is not validated as a date or capped; the substring `selector`/`html` match and `path: "*"` allow broad exceptions; `reason` can be one character); (b) the package manifests for the toolchain are not in the hive's protected-files list, so a task could change pinned versions; (c) the self-test does not exercise the audit loop or the exceptions logic, so the plan's "asserts the exit code" was only partly true; (d) the audit loads a third-party script (the analytics counter) in a production build and waits on it; (e) navigation does not check HTTP status; (f) the CI step has no readiness poll for its local server and the job has no `timeout-minutes`; (g) minor: Node version pinning is inconsistent, `npm ci` could use `--ignore-scripts`, axe's "needs review" results are ignored without saying so.

**Lessons that change the design**
1. **Independent review earned its place.** CI was green, the self-test passed, and my own negative tests caught one bug, yet a cold reviewer still found four confirmed should-fix items in the gate itself. This is direct evidence for principle 19.
2. **Order matters.** The owner merged before the review finished, and in a hand-run nothing prevented it. In the real loop `apiary:awaiting-approval` must be set only after the reviewer has posted, and the reviewer's verdict should be a visible status, so an early merge is a conscious bypass.
3. **A gate's own tests should cover its full path,** not just its core primitive: the self-test should drive the same code that sets the exit code, including exceptions. Add this to the Verify station's expectations for any gate a task adds.
4. **Production builds pull in third-party scripts.** Browser-based checks should block external origins (hermetic runs) or build with a non-production environment.
5. **Gate files include their dependency manifests.** Path rules for a gate should cover the whole directory (`scripts/a11y/**`), not individual files.
6. **Harness friction:** the app's PR tracking could not be bound because the auto-mode classifier denied the tool, so CI status had to be read explicitly. All actions appear under the owner's token until D15 exists, so claim-time validation of human-only labels was not truly exercised.
7. **The triage and plan stages worked as designed:** two human gates, each answered within minutes of being posted. The state labels, issue forms, board auto-add and the Triage-agreed field all behaved as intended.

### Run 2: `eyes-on-hawkeye` issue #7, harden the accessibility check (PR #8)

**What happened** (UTC; the owner applied every human gate)
- **Triage and Plan:** filed 2026-11-20 as the follow-up to run 1's review; proposed `R3`, size **M**, ready. Accepted unchanged (**Triage agreed = Yes**, 2 of 2). Plan approved the same day.
- **Gate mix-up:** the owner first applied `apiary:awaiting-approval` instead of `apiary:plan-approved`. Claude had already moved the issue to `building` before checking the label, then reverted it; no build work started until `plan-approved` was on.
- **Build:** refactor plus a full-path self-test committed first (11 of 18 cases failing by design), then the hardening, then CI and docs. **The plan's assumption that the site loads nothing external was wrong** (search loads Lunr from cdnjs); the check caught it (48 audits instead of 52) and one exact URL was allowlisted, flagged to the owner.
- **Verify, review 1** (of the third commit): approve with changes. Mutation testing showed most exception logic could be broken with the self-test still green. Fix loop 1 followed.
- **Verify, review 2** (of the fix commit): **request changes.** The fix had introduced a blocker: approving any exception would have turned CI red. This was the second and last fix loop allowed, so it went to the owner, who chose targeted fixes; the rest became issue #10. The final commit had **no independent review**.
- **Approval and deploy:** merged 2026-12-01 00:24 with admin bypass. Final CI: self-test 64 of 64, 52 audits, zero violations; accessibility work adds about 2 min 20 s (limit was about 2.5 min).
- **Elapsed:** about 10 days, mostly between sessions. **Cost was not measured** (no run record captured tokens or dollars).

**Lessons that change the design**
1. **Triage agreement is not triage accuracy.** Size M was accepted and was wrong: three rules areas, two fix loops, a follow-up. The auto-triage threshold (§2.2) must also compare proposals with what the run turned out to need (size, loops, escalation), not only whether the owner changed a field.
2. **Split hardening work.** A change to a gate that also grows its tests should be split (rules, test harness, environment) so each review is small. Treat "adds more test code than product code to a gate" as a size signal.
3. **The two-loop cap worked.** It forced an explicit owner decision (targeted fixes, defer the rest) instead of an open-ended cycle. Keep it. Review should cover the final commit; when it cannot, say so in the approval packet, as was done here.
4. **Each fix needs its own check.** The worst defect of the run came from a fix, not the first build.
5. **Mutation testing is a strong verifier for gate changes.** "The self-test passes" proved little; "each deliberate breakage turns it red" did. Add it to Verify for any change to a gate.
6. **Plan assumptions need checking.** A plan that states facts about the system ("loads nothing external") should show how they were checked.
7. **State transitions need enforcement.** A mislabel nearly started Build on the wrong gate: reject `awaiting-approval` with no PR, and `building` without a human-applied `plan-approved`.
8. **Authoritative checks belong in CI.** Long local runs on the developer machine stalled and produced false failures; CI settled them. A background hang in the author's own test code (a blocking spawn) was also only found by running it.

### Run 3: `eyes-on-hawkeye` issue #43, a "Published <date>" footer (PR #44), the first run through the factory

**What happened** (UTC, 2026-12-15; the owner applied every human gate)
- **Triage** (20:31, $0.004): R2, size S, the three right files, a testable definition of done; it also noted that the new Spanish string stays unreviewed. Accepted as proposed (the owner applied `ready` without editing the issue).
- **Plan** (20:34, $0.06): three files, a rollback, risks (the date changes every build; the time zone near midnight). Its steps and two "write the tests first" items assumed it could run Jekyll and the accessibility check, which Build cannot.
- **Build** (20:36, $0.07, 10 turns): a draft pull request with exactly the planned files; its notes said plainly what it could not run. CI at the first attempt failed in the browser install (a 403 from a third-party apt repository); the rerun passed with 52 audits and zero violations. I built the branch locally and read the footer on all 124 pages in both languages.
- **Review** (20:44, $0.05): approve, one nit, status `success`. Merged 20:45, deployed, the live pages showed the line. The issue was left carrying `apiary:verifying` (fixed afterwards, D28).
- **Total:** about $0.18 and fourteen minutes, five human actions.

**Lessons that change the design**
1. **A finished issue needs an owner of its last label.** Nothing applied `merged`; the gatekeeper now does (D28).
2. **The plan should match what Build can run.** Plan and Build disagree about which commands exist; either the plan prompt learns the hive's allowed commands or Build's list grows (6.2).
3. **A clean worker report is not a verified change.** Every acceptance item about rendering was "not built" until CI and a local build read the output. The evaluator (§2.5) would do that step.
4. **CI flakes cost a human round trip.** The only failure of the run was an unrelated package server outage, and fixing it still needed someone to notice and rerun it.
5. **The five gates were each one small action,** so the cost of the human-in-the-loop design is mostly waiting, not effort.


---

## 10. Automation

*Planned 2026-11. Moves the loop from hand runs to automation in small slices (D20-D23). Run 2's lesson applies: keep each slice small enough to review.*

### 10.1 Slices

| Slice | What | Uses AI | Why here |
|---|---|---|---|
| 0 | Groundwork: `main` ruleset and CI on `apiary`; update `CLAUDE.md` (no longer planning-only) | No | The factory's code needs its own gates |
| 1 | **Gatekeeper:** enforce the state labels | No | Fixes the run 2 mislabel; no secrets |
| 2 | Run record (turns, tokens, time, cost) and board updates (§10.4) | No | So cost is measured from the first agent run |
| 3 | Triage agent: read-only, posts a proposal (§10.5) | Yes | First Claude run, lowest risk (needs the credential, D17) |
| 4 | Plan agent (§10.6) | Yes | Also read-only |
| 5 | Reviewer agent (§10.7) | Yes | Read-only, and the most valuable step in the hand runs |
| 6 | Build agent (§10.8) | Yes | Writes code, so it comes last |

**Status (2026-12-15): slices 0 to 6 are built, installed in `eyes-on-hawkeye` and live-checked.** After them came two small fixes found by use: the merged-on-close step in the gatekeeper (D28, §10.3) and removing Build's CI dispatch (D29, §10.8). The first full run, issue to production, is recorded in §10.8.

### 10.2 How factory code reaches other repos (D22)

Options considered: a shared (reusable) **workflow**; a shared **composite action**; **copying files** into each repo (drifts); a **GitHub App with a service** (one place to change and its own identity, but a server to host and secure).

- **Chosen:** a composite action in `apiary`, referenced by full commit SHA. Each hive has a caller workflow of about 20 lines (triggers, permissions, concurrency) and a config file `.apiary/hive.json` (JSON because the standard library has no YAML parser), protected as a gate. The readable hive profile stays in `apiary`.
- **Core stays portable:** rules are a plain Python module with no GitHub calls; a thin adapter talks to GitHub. A later GitHub App or admin UI reuses the module.
- **Updates are deliberate:** a hive changes version only by a PR moving the pin. `eyes-on-hawkeye` goes first and soaks before others follow.
- **Onboarding script** (labels, forms, caller, config, ruleset): written when the second repo joins, not before.
- **Known costs:** secrets are per repo (a token rotation touches every repo); private hives spend their free Actions minutes and have no rulesets on the free plan. At work an organization can enforce workflows centrally, and a GitHub App is the likely destination.
- **To verify in slice 1** (not stated by the GitHub docs read): that the action's own files are available at the pinned commit (`github.action_path`). The docs do confirm a private repo can call a shared workflow in a public one.

### 10.3 Slice 1: the gatekeeper

**Goal.** A hive issue always has exactly one valid state label, and human gates can only be passed by a human.

**How it decides.** On every `issues` event (opened, labeled, unlabeled, closed) it reads the issue's whole label timeline, **replays** it through the rules, and makes the labels match the result. Replaying (not reacting to one event) makes it safe against missed, reordered or concurrent events and safe to run twice; its own corrections replay as no-ops. Before acting it checks that the history explains the issue's current labels (GitHub's history can lag by a moment); if it never does, it changes nothing and the run fails. It acts only on the issue that received an event, **open or closed**; nothing is rewritten in bulk. It is also the one place that applies `merged`: when the issue is closed as completed (which is how a merged pull request closes it), is in `building`, `verifying` or `awaiting-approval`, and a merged pull request from the hive's own branches closes it, the state becomes `merged` and the old label comes off. GitHub can link the pull request a few seconds after the close, so it re-reads a few times before concluding there is none. An issue closed as not planned, `blocked`, or closed with no merged pull request is left alone.

**Who.** *Approver* = a login listed in `.apiary/hive.json`. *Factory or approver* = an approver, or the factory's automation identity (in hand runs, the owner's token).

| New state | Allowed from | Who may apply | Evidence required |
|---|---|---|---|
| `detected` | no state yet | anyone (issue forms apply it for the author) | |
| `triaged` | `detected`, `needs-info`, `needs-spec` | factory or approver | |
| `needs-info`, `needs-spec` | `detected`, `triaged`, `ready`, `planned` | factory or approver | |
| `ready` | `triaged` | **approver only** | |
| `planned` | `ready` | factory or approver | |
| `plan-approved` | `planned` | **approver only** | |
| `building` | `plan-approved`, `verifying` (fix loop or rework), or `awaiting-approval` (rework) | factory or approver | from `awaiting-approval`, an open PR from the hive's own branches that closes the issue |
| `verifying` | `building` | factory or approver | an open PR from the hive's own branches that closes the issue |
| `awaiting-approval` | `verifying` | factory or approver | an open PR from the hive's own branches that closes the issue |
| `merged` | `building`, `verifying`, `awaiting-approval` | factory or approver; the gatekeeper applies it itself when the issue closes | a merged PR from the hive's own branches that closes the issue |
| `monitoring` | `merged` | factory or approver | |
| `reverted` | `merged`, `monitoring` | factory or approver | |
| `blocked` | any state | factory or approver | |

- **Moving back:** an approver may move to any state the issue already passed through (rework, correcting a slip), including leaving `blocked`. Withdrawing a gate is just removing `ready` or `plan-approved`, which returns the issue to the state before.
- **Bots are not people:** a bot's login keeps its `[bot]` suffix (GraphQL omits it, so the adapter asks for the actor's type and adds it back). Write the factory in `automation` as `github-actions[bot]`; a name in `approvers` never matches a bot of the same name.
- **Workers wait for the old label:** Plan and Build start on the gate label itself, so their readers share one wait (`read_settled`) until the gatekeeper has removed the previous state label.
- **Swapping labels** records an add and a remove in the same second, in either order; the add is read first.
- **One state:** accepting a new state removes the old one, so a person only ever *adds* a label. `type:` and `risk:` labels are not managed.
- **Pull request evidence** counts only for pull requests from branches of the hive repository itself. A fork's pull request, or one in another repository, can be opened by anyone.
- **Tamper check on gates:** GitHub shows a label's *current* name on old history (tested 2026-11: both APIs, after a rename), so renaming another label into `apiary:ready` would forge an approval. A rename, edit or re-creation updates the label's changed time (also tested), so a human-gate event is trusted only if the gate label has not changed since. **Consequence:** editing the name, color or description of `apiary:ready` or `apiary:plan-approved` voids existing approvals. When voiding one would change an issue's state, the gatekeeper **changes nothing and fails the run** with the reason, rather than undoing finished work; applying the gate label to that issue again resumes normal handling. A forged label can therefore stay visible until someone looks, so consumers must replay the history, not trust the label.
- **Late removal:** if an approver removes a gate after the issue has moved on, nothing is revoked; a comment says so and how to stop (`apiary:blocked`, or move back).
- **Rejecting:** remove the offending label, restore the current state label if needed, and post one comment saying what was rejected and why (fixed wording; issue text is never read or executed).
- **Off switch:** repository variable `APIARY_GATEKEEPER=off`.
- **Permissions:** `issues: write`, `pull-requests: read`, `contents: read`. No secrets. Changes made with the default token do not retrigger workflows, so there are no loops.
- **Reused later:** the same module answers "what state is this issue in, and did an approver pass the gate?" for Build's claim-time check (§2.0).

**Limits.**
- It corrects after the fact (a wrong label is visible briefly). It cannot tell an interactive Claude session using the owner's token from the owner: it catches mistakes, not impersonation, until automated runs have their own identity (D15).
- **Labels applied with a workflow's default token start no run**, so they are not checked until another label event. **Anything that acts on a state must replay the history itself, not trust the label** (Build's claim check does; settled in the findings below).
- **An approval is bound to the issue's text only where it is checked (D25, §10.6).** The rules exist and the plan worker enforces them for `ready`; Build enforces them for `plan-approved` before it starts (slice 6, live-checked).
- A pull request from a fork never counts, even after a maintainer merges it.
- The late-removal comment depends on the one triggering run; if GitHub replaces a queued run with a newer one, the comment is not posted (the labels are still correct).
- History is judged against today's pull request links and approver list: unlinking a pull request, or changing an approver's login, can move an issue back.
- Tampering that leaves the history not matching the labels (also a transferred issue) makes the run fail and change nothing; the failed run names the labels, and a person clears them by hand.

**Deferred findings from the first review (issue #3), settled 2026-12:** bot/user conflation and the CI `checkout` pin are fixed; the mismatch failure now says what to do. A label set at creation does leave a history event (checked on five Hawkeye issues, 1–2 s after creation), so the fallback stays and nothing more is needed. DECISION: factory-applied labels starting no gatekeeper run is accepted, because every worker that writes labels re-checks the issue just before writing and every consumer replays the history. DECISION: judging history against today's pull request links and approver list is accepted (first limit above).

Live check after the pin bump (Hawkeye PR #35, throwaway issue #36, 2026-12-14): triage, `ready` and plan all passed at apiary `be2ff72`; the factory's `github-actions[bot]` labels were kept, and Plan produced its plan from a `ready` approval while the gatekeeper was removing `triaged`. Build then ran at this pin on the first full run (§10.8). Not exercised live: a rejected same-named bot (unit tests only).

**Files.** `apiary`: `actions/gatekeeper/` (`action.yml`, `rules.py`, `gatekeeper.py`), `tests/`, a CI workflow. Hive: `.github/workflows/apiary-gatekeeper.yml`, `.apiary/hive.json`, and both added to its protected files.

**Definition of done**
- [x] Slice 0: `apiary` `main` has a ruleset (pull request and CI check required; owner bypass kept, so docs can still be committed directly while code goes through PRs by convention) and `CLAUDE.md` no longer says planning only. *(Applied 2026-12-04 with the owner's approval, copying Hawkeye's; branch auto-delete on.)*
- [x] First, a spike proving the pinned action can run its own files from a hive (passed; Python 3.14 on the runner).
- [x] The rules are a pure function with a test for every table row, both accepted and rejected.
- [x] Replayed histories of `eyes-on-hawkeye` issues #4 and #7 are fixtures; #7's mislabel, premature `building` and skipped `verifying` are rejected.
- [x] A mutation check: deliberately breaking each rule turns a test red (49 breakages, all caught; also run in CI).
- [x] CI runs the tests on every `apiary` PR.
- [x] `eyes-on-hawkeye` PR #11 (tier `R3`) adds the caller and config, pinned to `9d9764b` (merged 2026-12-04).
- [x] Live check on a throwaway issue (`eyes-on-hawkeye` #12, closed), 2026-12-04, all as the owner's token: opened with `detected` (kept, run succeeded); `planned` straight from `detected` removed within ~30s with an explaining comment; `detected`→`triaged` and `triaged`→`ready` swaps accepted with the old label removed; with `APIARY_GATEKEEPER=off` an out-of-order `building` was left alone (run succeeded, issue carried `ready` and `building`); after removing the variable, applying `blocked` made the replay settle the issue on `blocked` alone. **Not covered live:** a non-approver applying `ready` (needs a second account; covered by unit tests) and whether issue-form labels leave an event (created via CLI; the code handles both).
- [~] Independent reviews: two (the first found a forged-evidence hole and a rename forgery; the second no blocker). The **final commit had none**, by the owner's choice after the second fix loop.

**Out of scope for this slice:** the run record, board updates, anything using AI, labels on pull requests, path-to-tier rules in the config, the onboarding script.

**Size and tier.** Size S to M, risk `R3` (it is a gate). If the rules or tests grow past one comfortable review, split rules from the GitHub adapter.

### 10.4 Slice 2: the run record and board totals

*Approved 2026-12-04. No AI and no secrets of its own. It builds the receipt format so cost is measured from the first agent run (slice 3).*

**What it is.** A strict, validated **run record** per factory run, stored as an issue comment, and the issue's totals written to the Projects board.

- **The record (schema 1):** hive, issue, station (`triage`, `plan`, `build`, `review`), run link, start and end times, exit (`pass`, `bounce`, `blocked`, `error`), billing (`api` or `subscription`), model, factory version, turns, tokens (input, output, cache read, cache write), cost in dollars, and a short note. Any number may be null (unknown), never guessed: a run with no reported cost adds nothing to the total, and the totals say how many runs were priced. A `subscription` cost is only an estimate and is labelled so (D17). Unknown fields, impossible numbers, and a run link that is not one of this hive's own workflow runs are rejected.
- **Where it lives:** the issue comment is the receipt and the only store. It is readable text with the machine record at the end. Totals are recomputed from the comments each time, so there is nothing to keep in sync. Only comments from an approver or the factory (the `automation` list in `.apiary/hive.json`) count, so a stranger cannot forge or suppress a record on a public repo.
- **Idempotent:** the same station and run attempt reported again replaces itself (one spelling of the run link, attempts counted separately); a repeat of the latest report posts nothing; a warning says when receipts are being ignored because their poster is not trusted.
- **Board:** `Cost`, `Runs` and `Run link` for the issue, written with a separate project token (`APIARY_PROJECT_TOKEN`), because the default Actions token cannot write a user's project. The board is a view, so a board failure is a warning and the receipt is still saved; a failure to post the receipt is an error. The board is named in `.apiary/hive.json` (`"project": {"owner": ..., "number": ...}`), read from the default branch like the rest of the config.
- **Not here (slice 3 onwards):** producing a record from a real Claude run (the field mapping from Claude Code's output is checked against a real run in slice 3, not assumed now); uploading transcripts as artifacts; the scheduled metrics roll-up; the project-token secret.

**Known limits.** Two runs finishing at the same instant on one issue could each miss the other in their totals, so callers must use a per-issue `concurrency` group (as the gatekeeper does); the next record repairs the totals. Cost for a subscription run is an estimate, not a bill.

**Files.** `actions/runrecord/` (`action.yml`, `record.py` pure, `runrecord.py` adapter, README), `tests/test_record.py`, `tests/test_runrecord.py`, and the mutation check now covers both actions. No hive changes are needed to merge; a hive adds the `project` entry to `.apiary/hive.json` (risk `R3`) when its first agent runs.

**Definition of done**
- [x] The record is a pure, strict validator with tests for each rule, accepted and rejected.
- [x] Totals, de-duplication, comment rendering and parsing are tested, including hostile notes.
- [x] The adapter is tested against a fake GitHub: trust, pagination, idempotence, board field checks and failure handling.
- [x] The mutation check covers both actions (103 breakages, all caught).
- [x] Independent review (fresh context): no forgery or injection blocker; six smaller defects fixed with tests and mutants (run-link spellings double counting, bad board config fatal, re-reporting an older version, silently ignored receipts from an unlisted identity, line breaks in one-line fields, odd board replies).
- [x] Live check (2026-12-06, `eyes-on-hawkeye` #14 and the real board, run locally with the owner's token after Hawkeye PR #13 added `project`): the record was posted and Cost, Runs and Run link were written; reporting it again posted nothing and left the board the same; a second run with no cost made Runs 2 and Cost stayed 0.12 (not zeroed). Throwaway issue closed and its board item deleted. **Later (2026-12-09, Hawkeye #22):** the Actions poster with a classic `project`-scope token (`APIARY_PROJECT_TOKEN`) wrote Runs 2, Run link and Cost 0.0458 to the board. GitHub offers no fine-grained token for a user-owned board, so a classic token with only `project` is used. **Not covered live:** a fine-grained project token (not available).

### 10.5 Slice 3: the triage agent

*Approved 2026-12-06. The first Claude run. It proposes only; a human still applies `apiary:ready` (D7).*

**Shape (D24).** Two jobs per issue, so the credential and the write access are never together:

| Job | Has | Does |
|---|---|---|
| `agent` (reader) | the Claude token; read access to the repository and issue | checks the issue is eligible, writes the prompt, runs the Claude CLI with only `Read`, `Grep` and `Glob`, outputs the JSON result |
| `post` (poster) | write access to the issue; **no** Claude token | validates the answer, decides tier and readiness by rules, posts the proposal, sets labels, posts the run record |

**Why the CLI and not `claude-code-action`.** The action wants GitHub write access for the agent. Here the agent has none and cannot post anything: its answer is untrusted text that a deterministic poster turns into labels and a comment. The CLI is pinned to an exact version (`2.1.337`) in the action's default. Flags (all listed by `claude --help` for 2.1.337 on a runner, 2026-12-07): `-p`, `--output-format json`, `--tools "Read,Grep,Glob"`, `--disallowedTools "mcp__*"`, `--permission-prompts none`, `--max-turns`, `--no-session-persistence`, `--model`.

**What the factory decides, not the agent.** The agent answers with one JSON object (type, tier, size, verdict, summary, definition of done, questions, likely files, rationale). Unknown or missing fields, long or odd text, text that looks like a credential, and paths outside the repository are rejected. Then rules: the tier is **at least the path floor** from `.apiary/hive.json` `tiers` (an agent may only raise it); a `ready` becomes `needs-spec` when there is no definition of done, the size is `L`, or no files were named (so the floor could not be checked). `ready` maps to `apiary:triaged`, never to `apiary:ready`. A `risk:` or `type:` label a human already set is left alone. A bad answer posts no proposal and changes no labels; it still posts a run record (exit `error`) so the cost is counted.

**Who can trigger it.** Only issues opened by an approver or the factory. A public repo lets anyone open an issue, and this spends the owner's subscription (D17). Comments from anyone else are never put in the prompt. Issue text is fenced as data and cannot close the fence.

**Deviations from §2.2, on purpose.** No reproduction sandbox yet (the proposal says "reproduction: not attempted"), so a bug's `ready` is not gated on a repro; the owner decides. The path floor uses the files the agent names, so an agent that names the wrong files can under-estimate a tier; the owner sees the named files in the proposal.

**Known limits.**
- **`--bare` cannot be used.** It does not read the subscription token (only an API key). So the CLI also loads the hive's `CLAUDE.md`, hooks and `.mcp.json` from the checkout. The job checks out the default branch only, where they are protected paths changed only by a human PR; the tools are limited to read-only built-ins and MCP is removed, so a hook or server there is the remaining exposure.
- **The token is visible to the agent's process** (D13's accepted residual risk): it could read its own environment. The poster rejects any answer containing credential-looking text, and the agent job cannot write to GitHub, so the only way out is that validated answer.
- Claude Code's JSON result fields were confirmed on a real run (2026-12-07): `type`, `subtype`, `is_error`, `result`, `terminal_reason`, `num_turns`, `total_cost_usd`, `usage` and more. **A failed run still has `subtype: "success"`** with `is_error: true` and the reason in `result`, so the poster keys on `is_error`. Anything missing is recorded as unknown, never guessed.
- Labels applied with the default token start no workflow (§10.3 limit), which is fine here: nothing waits on `triaged`.
- Subscription limits are shared with interactive use; triage uses a small model and `--max-turns`.

**Files.** `actions/triage/` (`proposal.py` pure; `reader.py`, `poster.py` adapters; `agent/action.yml`, `post/action.yml`; README), `tests/test_proposal.py`, `tests/test_triage.py`, and the mutation check covers all three actions. A hive adds a caller workflow (README), `tiers` in `.apiary/hive.json` and the secrets (risk `R3`; the owner creates the token).

**Definition of done**
- [x] The proposal, tier floors, readiness gate, prompt and usage mapping are pure and tested, accepted and rejected.
- [x] The reader and poster are tested against a fake GitHub (eligibility, trust, stale issues, bad answers, labels, run record).
- [x] The mutation check covers all of it (169 breakages, all caught).
- [x] Independent review (fresh context): no way found for the agent or an issue author to apply `ready`, write from the reader job or lower a floor. Fixed: an unverified CLI flag (dropped; a timeout and stderr logging added), a result larger than one environment variable can hold (capped at 60 KB), proposals posted twice on a retry and half-applied runs (marker names the run; the run is still recorded and fails), path spellings that dodge floors (one spelling accepted, case-insensitive rules), token-like text in other spellings, mentions, links and HTML in the comment, oldest-comments-kept, `post` skipped when the agent job failed (so cost went uncounted) and repeat runs on unrelated labels.
- [x] Hawkeye install (PRs #15, #17, #18): 35 `tiers` rules from the hive profile, the caller workflow, and the secret created by the owner.
- [x] Live check on throwaway issue #16 (2026-12-07), third run: the worker read the repository and proposed `ready`, `bug`, `R2` (the search script's floor), size S, three likely files and six checks, in 19 seconds for **$0.0039** (9 turns, 2,139 output tokens, cache-heavy). The poster posted it, set `apiary:triaged`, `risk:R2` and `type:bug`, removed `apiary:detected`, did **not** apply `apiary:ready`, and recorded the run. Quality: it honestly said the cause needed a live reproduction. **Not covered:** the board update (no `APIARY_PROJECT_TOKEN` secret yet), a stranger's issue (unit-tested only), and a `needs-info` bounce. Throwaway closed and its board item removed. Three runs in all: $0.0084 priced.

**First live run (2026-12-07, `eyes-on-hawkeye` #16): the failure path worked, the success path is still unproven.** Both runs (opened and labeled both fire for an issue created with the label) failed in the same way, and each recorded an `error` run record with the issue's labels untouched, as designed. Two causes, both found by a throwaway debug workflow on a scratch branch (removed after): the secret had been pasted with a **line break** in it (the CLI reported "Invalid Authorization header value ... contains a line break"), and the step script ran under the runner's `bash -e`, so a failing worker stopped the step before it could record why. Fixes: `set +e` in the action, the CLI's own failure reason in the run record's note, and `--permission-prompts none` restored (the reviewer thought it was not a real flag; `--help` lists it). Lesson: **a secret must be a single line**; check with the setup guide before pasting.

**Second live run (same day, same issue): the real path works end to end up to validation.** With the secret fixed and the pin bumped, the worker ran: 8 turns, 10 input, 2,359 output, 54,476 cache-read and 13,643 cache-write tokens, **$0.0045** (the CLI's own estimate; covered by the subscription), 19 seconds, all recorded correctly. Its answer was rejected because the `rationale` was empty or over 600 characters, so no proposal was posted, no labels changed, and the run record said why: the checks held. The prompt did not state the limits, so it now does. The board update needs the `APIARY_PROJECT_TOKEN` secret, which is not set (board fields stay empty, with a warning in the log). Costs under a cent now show four decimals (they showed as `$0.00`).

### 10.6 Slice 4: the plan agent, and binding approvals to what was approved

*Approved 2026-12-07. A second read-only Claude worker, built on the triage shape (D24). It plans only; a human applies `apiary:plan-approved`.*

**Trigger and shape.** The label `apiary:ready` (applied by an approver) starts two jobs, as in triage: the reader job holds the token and can only read; the poster job can write and holds no token. The worker reads the issue, the latest triage note, the hive's `tiers` and the repository with `Read`, `Grep` and `Glob`, and answers with one JSON object: verdict (`planned`, `needs-spec`, `needs-info`), tier, summary, approach, files (path and change), tests to write first, acceptance checks, rollback, risks, questions and a build budget in turns. The default model is `claude-sonnet-5-5` ("a strong worker" in §2.3), unverified for this token until the live check.

**Plan lint (rules, not the worker).** The tier is at least the path floor of the files the plan names *and* the tier the issue already has; the factory raises the `risk:` label when the plan needs it (never lowers it) and says so. A `planned` verdict with no approach, files, tests first or acceptance checks becomes `needs-spec`. Each test in "tests first" names its file (or none, when an existing command checks it); the factory adds that file to the files the plan lists, so the builder may write it and the owner sees it before approving, and a test file on a gate or R3 path sends the plan back. An answer outside the limits, with a credential-looking string, an odd path or an unknown field is thrown away: nothing is posted, labels stay, and the run record (exit `error`) still counts the cost. On success: `apiary:planned` replaces `apiary:ready`; a bounce sets `needs-spec` or `needs-info` with questions.

**Binding (D25).** On a public repository anyone can edit an issue's text after an approver has read it. `actions/plan/binding.py` holds the rules, which fail closed:
- *Before planning:* the issue must be **validly** `apiary:ready` (the gatekeeper's replay, including who applied it) and its title and body must not have been edited, nor the title renamed, at or after the time `ready` was applied (GitHub's `lastEditedAt` and rename events; a same-second edit counts as after). After an edit, an approver removes `ready` and applies it again. The poster re-checks, and also compares the issue's fingerprint with the one the worker read, so an edit while the worker runs discards the plan.
- *For the plan:* the plan comment records a fingerprint of the issue text and of the plan (and the plan itself). `plan_still_approved` says an approval no longer counts if the plan comment was ever edited, the plan differs from its record, the issue text differs from its fingerprint, or the issue was edited after the approval. **Slice 6 (Build) must call it before starting and on every restart; until then nothing consumes `plan-approved`.**

**Not here.** Plan revision cycles (§2.3 allows two) and the plan-lint check that acceptance items are *testable* (it checks only that they exist); Build's use of the binding; per-hive caps on subscription use.

**Known limits.** As triage: the CLI loads the checked-out default branch's `CLAUDE.md` and hooks (no `--bare` with a subscription token); the token is visible to the worker's process; the files named in the plan decide the floor; the worker's cost is an estimate. Labels applied by the poster start no workflow, which is wanted here.

**Files.** `actions/plan/` (`binding.py` and `plan.py` pure; `plan_reader.py`, `plan_poster.py`; `agent/` and `post/` actions; README), `tests/test_binding.py`, `test_plan.py`, `test_plan_adapters.py`, and the mutation check now covers four actions.

**Definition of done**
- [x] Binding rules are pure and tested, including same-second edits, renames, edited comments and missing data.
- [x] Plan schema, tier and lint decisions, comment rendering, recorded digests and prompt are pure and tested.
- [x] Reader and poster tested against a fake GitHub (eligibility including a stranger's `ready`, edits, stale state, bad answers, retries, partial failures).
- [x] The mutation check covers all of it (248 breakages across four actions, all caught).
- [x] Independent review (fresh context): no blocker. Fixed: a retry on a later attempt posted the plan twice (the marker now matches the run across attempts, triage too), the plan comment's author and time were not bound (`plan_still_approved` now needs a trusted author and a comment older than the approval), stale labels in the poster. Left: a half-applied label swap needs a manual clean-up (fails closed); comments from the automation account count as trusted prompt input.
- [x] Hawkeye install (PR #19) and live check on throwaway issue #21 (2026-12-08): triage said `ready` (R1); after the owner applied `apiary:ready` the plan job succeeded in 41s: verdict `planned`, R1, six build turns, a concrete approach, files, failing-first tests, five acceptance checks, rollback and risks. `apiary:planned` set, `ready` removed, `plan-approved` not applied, run recorded (`claude-sonnet-5-5` works with the token; 6 turns, **$0.0475** estimate, about 12x triage). A first throwaway (#20, about a page the repo lacks) was bounced by triage as `needs-info`, as it should. **Not covered live:** an edit after `ready` (unit-tested), the board update (no project token), a stranger's issue. **Cosmetic bug seen:** `//` in plan text shows as `&#47;&#47;` (link neutralization is too broad). Throwaway closed.

### 10.7 Slice 5: the reviewer agent

*Approved 2026-12-09. A third read-only Claude worker, same two-job shape (D24). It reviews a pull request and says what it found; it never approves or merges (D1, D9).*

**Trigger and safety (D26).** The caller workflow runs on `pull_request_target` (opened, reopened, ready for review, new commits), so the workflow, hooks and `CLAUDE.md` the credentialed job loads come from the **default branch**, not from the pull request. The job never checks out the pull request: the reader fetches the changed files and their patches through the API (capped; a cut-off is said in the prompt and in the comment) and puts them in the prompt as fenced, untrusted data. A pull request is reviewed only if it is open, not a draft, targets the default branch (a base branch's own workflow and `CLAUDE.md` would otherwise load), is from the same repository (not a fork) and was opened by an approver or the factory; anything else is skipped with a log line. Stranger pull requests therefore cost nothing and see no credential.

**What the worker sees.** The pull request title and body, the diff, the plan comment from a linked issue (`Closes #N`, only if a trusted author posted it), the hive's tier rules and the default-branch checkout for surrounding context (`Read`, `Grep`, `Glob`). It does not see the builder's transcript. The prompt tells it to be skeptical, to check the diff against the plan's acceptance items, to look for weakened or missing tests, and to leave style and taste alone.

**Answer and rules.** One JSON object: verdict (`approve`, `approve-with-changes`, `request-changes`), summary, findings (severity `blocker`, `should-fix` or `nit`; a changed file or none; a line or none; text), what it checked and what it could not. The rules, not the worker, decide the verdict: any `blocker` finding means `request-changes`; a `request-changes` verdict with no blocker is lowered to `approve-with-changes`; a diff that was cut off can never be a plain `approve`; a finding about a file the pull request does not change is dropped and counted. The comment also states the **path floor** of the changed files, so the human sees at a glance when a gate is touched.

**What it posts.** One comment (marker names the run and the commit it reviewed) and a commit status `apiary/review` on that commit (`success` only for a plain approve, `pending` for approve-with-changes, `failure` for request-changes, so green always means "the worker found nothing"), so an early merge is a conscious bypass (run 2 lesson). Nothing else: it does not approve, label, push or merge. A review of an older commit is discarded if the pull request moved while the worker ran. The run is recorded on the pull request (station `review`); the board is not written (its totals are per issue).

**Not here.** The evaluator that runs the app (§2.5), checking that each new test fails before and passes after, automatic fix loops back to Build (not in Build's first cut either, §10.8; listed in §6.2), voting across several passes, and a ruleset that requires the status.

**Known limits.** The status is advice from a worker that reads untrusted text: a manipulated worker can always answer `approve` with no findings and get `success`, because the rules only stop a verdict from being better than its findings. **Do not make `apiary/review` a required check** until that is revisited. Every new run on a pushed commit posts a new comment; old ones are not minimized. As triage and plan (the checkout's `CLAUDE.md` is loaded; the token is visible to the worker's process; cost is an estimate). The worker sees patches, not the whole new files; GitHub omits patches for very large or binary files, and the comment says so.

**Files.** `actions/review/` (`review.py` pure; `review_reader.py`, `review_poster.py`; `agent/` and `post/` actions; README), `tests/test_review.py`, `tests/test_review_adapters.py`, and the mutation check covers it.

**Definition of done**
- [x] Rules, prompt, rendering pure and tested.
- [x] Reader and poster tested against a fake GitHub (eligibility, fork and stranger pull requests, drafts, other base branches, stale commit, cut-off diffs, bad answers, retries).
- [x] The mutation check covers all of it (297 breakages across five actions, all caught).
- [x] Independent review (fresh context): no blocker. Fixed: base branch not checked (a base branch's own workflow would load), the prompt could clip the diff's tail without saying so, the post job lacked `pull-requests: read` and a read failure crashed it, approve-with-changes gave a green status (now `pending`), renamed files' old names, an unclosed README fence. Left: new comment per run, strict path rules throw away a whole review on one odd path.
- [x] Hawkeye install (PRs #24, #26) and live check on throwaway PR #25 (2026-12-09): the reviewer commented (approve, one nit on the DO NOT MERGE title), set `apiary/review` to `success`, and recorded a `review` run on the PR (about $0.02, 9 s); no board write. Two install lessons: (1) on a **public** repo GitHub blocks `pull_request_target` unless an Actions policy allows it (Settings, Actions, Policies; a policy scoped to `apiary-review.yml` that restricts events to `pull_request_target`; the default block is enforced from 2026-12-02), and (2) the post job needs `pull-requests: write` to comment on a pull request (read gave a 403 and no comment). Not yet exercised live: a request-changes verdict, a cut-off diff, a retry.
- [x] Not-green paths, live (2026-12-15, throwaway Hawkeye PRs #38 to #40, closed): a new file with `items[len(items)]` got `request-changes` with the bug as a blocker, and status `apiary/review` = `failure` ("Changes requested: 1 blocker(s)"); a bare `except Exception: pass` got `approve-with-changes` (one should-fix, two nits) and status `pending`; a 30 KB single-file patch was cut off (the worker saw about 100 of 262 lines and said so in not_checked) and got `request-changes` and `failure`, but only because the worker called the DO NOT MERGE title a blocker, so the rule that a cut-off diff cannot be `approve` is still only covered by unit tests. Two more throwaway pull requests (#41, #42, closed): a templated 19 KB glossary got `request-changes` on its content; a valid 37 KB leap-year table got `approve-with-changes` and status `pending` (never green), with the worker saying it was shown no patch at all (GitHub omits the patch of a large file) and could not check the data. A cut-off diff therefore never reached a plain `approve` live, but the worker followed the prompt's instruction each time, so the rules' own backstop (a cut-off answer cannot be `approve`) was never the deciding step and stays covered by unit tests only. The worker also said it could not search the repo for callers, since it reads only the default branch.

### 10.8 Slice 6: the build agent

*Approved 2026-12-09. The only worker that writes code, so it is the most constrained: it holds the Claude token but no git or GitHub credential, and a separate job that holds no Claude token is the only thing that pushes (D27). First cut, per the owner: one pass (no tests-first split, no retry, no fix loops). CI was first started by a dispatch; that was removed on 2026-12-14 (see the merge box check below).*

**Trigger.** The label `apiary:plan-approved` (an approver applies it) on an issue, one run per issue at a time. Jobs: `agent` (contents and issues read; Claude token) and `post` (contents, pull-requests and issues write; no Claude token).

**Before it starts (reader, and again in the poster).** Everything fails closed: the issue is open, its label history replays to a valid `apiary:plan-approved` (the gatekeeper's replay, including who applied it) and that is its only state label; **exactly one** plan comment exists, posted by the factory or an approver before the approval and never edited; the plan's verdict is `planned`; `binding.plan_still_approved` holds (plan unchanged, issue text unedited since the approval); and no pull request from the hive's own branches already closes the issue. The poster repeats the checks and also compares the issue's fingerprint with the one the worker read, so an approval withdrawn or text edited while the worker runs discards the result.

**The worker.** A checkout of the default branch (no credentials persisted), the plan and the issue as untrusted data in the prompt, and these tools only: `Read`, `Grep`, `Glob`, `Edit`, `Write`, and `Bash` limited to the commands the hive names in the workflow (for example its test command). No web tools, no MCP, no permission prompts. The turn limit comes from the plan's budget (twice the plan's turns, at least 10, at most 60). It answers with one JSON object: outcome (`done` or `blocked`), summary, notes, what it ran, and for each acceptance item the evidence. When it finishes the reader turns the working tree into one patch (`git diff --binary` including new files), bounded in size.

**The patch is checked by rules, not by the worker (D27).** Pure rules in `actions/build/build.py`: every changed path must be one the plan named (new test files included, so the plan must name them); no path under `.github/`, `.apiary/`, `.claude/`, `.git/`, no `CLAUDE.md`, and nothing whose tier floor is `R3` (the factory cannot change its own gates or the hive's most sensitive paths, principle 8); no symlinks, submodules, binary files or `..` paths; at most the plan's file limit and a size cap; no credential-looking text in added lines; the tier of the changed paths cannot exceed the approved plan's tier. A patch that fails any rule is discarded: nothing is pushed, a comment says why, and the issue goes to `apiary:blocked`. The same happens when the worker says `blocked` or produced nothing.

**What the poster does.** Applies the patch to a fresh checkout of the default branch commit the worker started from (`git apply`, nothing else runs), commits as the factory on a branch `apiary/issue-<n>-run-<run id>` (a retry reuses it), pushes, opens a **draft** pull request that `Closes #n` with the plan's acceptance items as a checklist and the worker's notes marked as its own words, swaps `plan-approved` for `building` and then `verifying` (the gatekeeper needs the open pull request first), and records a `build` run. It does not start CI: the pull request's own run waits until a person clicks "Approve workflows to run". The reviewer (slice 5) then reviews the draft once it is ready, and a human merges (D1).

**Retries.** A retry of the post job (a new attempt of the same run) recognises its own branch and open pull request and carries on: it does not push or open a second one, it finishes moving the labels (the issue may carry `apiary:building` beside `apiary:plan-approved` if the first attempt stopped halfway). Any other open pull request that closes the issue still stops a build. An answer that cannot be read (turn limit, outage) records an error and leaves the labels as they are, like the other workers; a person re-applies `apiary:plan-approved`. Only a refused or `blocked` build sets `apiary:blocked`.

**Reading the worker's work runs nothing of its making.** The worker's file tools can write inside `.git` (config with filters or fsmonitor, hooks, attributes). Before it reads the working tree, the reader job resets git's config and removes hooks and `info/attributes`, and runs git with no system or global config. The poster works from a fresh checkout of the base commit with hooks off.

**Known limits (first cut).** **Approving the pull request's CI run executes the worker's code**: the patch may change tests, scripts and source files the plan names, and that run gets whatever secrets and permissions the hive's CI has. Read the diff before approving, and keep the hive's CI free of deploy secrets and read-only on pull requests (Hawkeye deploys only on push to `main`). Non-UTF-8 files cannot be changed by Build. The Claude token is visible to anything the worker runs through `Bash` in its job (the accepted Phase 0 risk of D17); the job has no other secret and no write token. The worker's test run executes code it wrote. Nothing checks that new tests fail before the change (§2.4 step one is not built). No retry with handoff notes, no fix loops from Verify, no per-hive spend cap. A patch over the size cap is blocked, so large plans must be split.

**Files.** `actions/build/` (`build.py` pure; `build_reader.py`, `build_poster.py`; `agent/` and `post/` actions; README), `tests/test_build.py`, `tests/test_build_adapters.py`; the mutation check covers it.

**Definition of done**
- [x] Rules, prompt, patch checks and rendering pure and tested.
- [x] Reader and poster tested against a fake GitHub and real temporary git repositories (eligibility, several plan comments, edited plan, withdrawn approval, scope and gate-path refusals, retries including a half-finished first attempt).
- [x] The mutation check covers all of it (368 breakages across six actions, all caught).
- [x] Independent review (fresh context): no way found to get a change outside the plan or into a gate path onto the pushed branch. Fixed: a retry whose own pull request was already open was discarded (the poster now recognises its run's branch and resumes), a second `---`/`+++` pair slipped past the patch rules (only the check of what git applied caught it; both layers now refuse it), the secret scan skipped added lines starting `++`, the reader ran git inside a folder the worker could have rigged (config reset first), the workflow-level concurrency could displace a waiting build, and the hive CI's exposure to worker code was not listed among the limits. Left: no check that the plan digest is the same as when the worker started, non-UTF-8 files cannot be changed.
- [x] Hawkeye install (PR #27, plus the repo setting that lets Actions create pull requests) and live check on throwaway issue #28 (2026-12-09): triage ready (R0), plan (first attempt discarded because one `approach` step was over 240 characters; re-applying `ready` gave a valid plan), the owner applied `plan-approved`, and Build ran in 26 s (agent) and 21 s (post), about $0.04: a draft pull request (#29, closed after the check) with exactly the one planned line in `README.md`, authored by `github-actions[bot]`, `Closes #28`, the worker's acceptance evidence marked as its own words (it honestly said it could not run `git diff`), labels `plan-approved` to `building` to `verifying`, a `build` run record on the issue, and CI dispatched on the branch (the `checks` job passed on the head commit). Observations: a `pull_request` CI run for the bot's first push waits in `action_required` (first-time contributor approval) and the dispatched run's `checks` is the one that ran; the pull request's merge box showed no checks listed even though the commit has a passing `checks` run, so check that a required `checks` status is satisfied before relying on it; the reviewer (slice 5) skips drafts, so it runs once a person marks the pull request ready; the plan worker's strict length limits discard a whole plan for one long step (fixed afterwards: plan text items may now be 500 characters, and the build worker's echo of an acceptance item follows the same limit).
- A second build check (issue #31, 2026-12-11) found a race: Build starts on the approval itself, and read the issue 10 s before the gatekeeper removed `apiary:planned`, so it skipped. Eligibility now waits (up to 20 short tries) for that label to go.
- Merge box check (PR #33 on issue #31, 2026-12-14, closed after): with the label wait, Build succeeded and the reviewer approved once the draft was marked ready. The **dispatched CI run does not satisfy the required `checks`**: GitHub did not list it on the pull request. The pull request's own run waits in `action_required` until a person clicks "Approve workflows to run"; after that `checks` passed on the pull request and only the required review was missing. DECISION: the dispatch is removed and the approval click is the normal way CI starts.
- **First full run, issue to production (2026-12-15, Hawkeye issue #43, PR #44).** A real feature (a "Published <date>" footer line, English and Spanish), written as an issue form: triage (R2, size S, the three right files, $0.004), `ready` by the owner, plan (R2, three files, $0.06), `plan-approved` by the owner, Build (10 turns, $0.07, 20 s, draft PR #44 with exactly the planned files; the worker said honestly it could not run Jekyll or the accessibility check), the owner read the diff and approved the workflow run, CI `checks` passed (52 audits, zero violations; the first attempt failed only because Microsoft's apt repository returned 403 during the browser install, and a rerun of the failed job passed), the owner marked it ready, the reviewer approved with one nit (status `success`), the owner merged, the deploy succeeded and the live site showed the line on the English and Spanish pages. Total factory spend about $0.18 (triage $0.004, plan $0.06, build $0.07, review $0.05), and about fourteen minutes from the issue to the merge. Observations: nothing applies `apiary:merged` (or closes the loop on labels), so the closed issue still carries `apiary:verifying`; the reviewer cannot run the build, so its "not checked" list repeats the worker's; each manual gate (`ready`, `plan-approved`, the CI approval click, marking ready, merge) was one human action.
- **`merged` applied on close, live (2026-12-15, Apiary PR #17, Hawkeye pin PR #45, checked on the finished issue #43 by reopening and closing it).** Closed as not planned: the gatekeeper ran and changed nothing (`apiary:verifying` stayed). Closed as completed with merged PR #44 linked: it added `apiary:merged` and removed `apiary:verifying` in one run. Not yet seen live: the wait for a late pull request link (unit tests only), and a close that arrives from a real merge rather than a manual close.

### 10.9 Rework from pull request feedback

*Status: **built and live** on `eyes-on-hawkeye` (2026-12-22). Prompted by Hawkeye #46 / #47 (2026-12-18): the build was in bounds but wrong on a phone, the factory could not take feedback, and the fixes were made by hand.*

**Approach.** Feedback goes **straight back to Build**, under the approved plan, on the same branch and pull request. A new plan is needed only when the goal or approach changes. Small corrections are the common case, and a re-plan would add a round trip and lose the existing branch.

**Trigger.** An approver comments on the factory's pull request: `/apiary rework`, followed by what to change. It may name extra files: `/apiary rework +_data/i18n/en.yml`. Why a comment: `issue_comment` runs the workflow from the default branch, needs no new label, and puts the request next to the diff. A "changes requested" review is not the trigger, because that event runs the workflow file from the pull request's own branch.

**What the worker gets.** A checkout of the **pull request's head** (so hand commits are kept), the approved plan, the command comment, and the approver's review comments made since the last command that was carried out. Only approvers' text is treated as instructions; anyone else's is left out. The reviewer worker's findings are not included unless the approver repeats them.

**Rules (all fail closed).**
- Only an approver, only on an open pull request the factory opened from the hive's own repository, whose issue is in `verifying` or `awaiting-approval`.
- The plan and issue must still match the original approval (`binding.plan_still_approved`). The command comment must be unedited.
- The patch may touch the plan's files plus any the approver named. Gate and `R3` paths stay refused, and the plan's tier stays the ceiling.
- The poster pushes a new commit, never a force push. If the branch moved during the run, nothing is pushed.
- At most **3** reworks per pull request; after that a person takes over or re-plans.
- A refused or `blocked` rework comments why and leaves the pull request and labels as they were. A failed rework does not block an issue that already has a usable pull request.

**Labels and receipts.** `verifying` or `awaiting-approval` → `building` → `verifying`. The gatekeeper gains the `awaiting-approval` → `building` move. Each rework is a `build` run record naming the comment that asked for it. The pull request body keeps the first build's claims and each rework adds its own comment, so it stays clear which commit claimed what.

**Out of bounds: re-planning.** If the worker needs a different approach it answers `blocked`. The person then closes the pull request, edits the issue and runs it through planning again, as today.

**Risks.**
- The job runs setup on code from the branch before the worker starts. Rule: refuse a rework if the branch changes, compared with the default branch, a dependency file (`Gemfile*`, `package*.json`), a file that changes what setup installs or the worker's tool loads (`.npmrc`, `.bundle/`, `.mcp.json` and the like) or a gate path. The workflow checks this before it checks the branch out.
- As with any build, the worker runs code it can write in the job that holds the Claude token (D17).

**Checked live (2026-12-22, throwaway Hawkeye PR #52, a temporary workflow on a throwaway branch, both removed after).** A push made with the Actions token to a ready pull request **did not start the reviewer** (`pull_request_target`, `synchronize`). The CI run was created for the new commit and waits in `action_required`, like the first one. The same token **can** return the pull request to draft, and a person marking it ready then started the reviewer on the new commit. So the poster returns the pull request to draft after a rework push, and marking it ready starts the review. That adds no approval click beyond the CI one, and one "ready" click per rework.

**Build order.** (1) Live check of what a token push starts: done, above. (2) Pure rules and tests in `actions/build/rework.py`, and the gatekeeper move: written 2026-12-22, nothing calls them yet. Review comments count only if made before the command, so the command is posted last. (3) Reader, poster and caller workflow: written 2026-12-22; the workflow is in `actions/build/README.md`. (4) Hawkeye install and a throwaway rework: done, below.

**Independent review before merge (2026-12-22).** No way found for a stranger to start a rework or get write access, or to push a gate path or a file outside the plan plus the named ones. Fixed: a retry after a push could report that nothing was pushed, a half-finished label swap could leave the issue in `building`, any comment could cancel a waiting rework, and line comments written during a run were lost. Left: the branch check cannot see that setup runs some other script from the branch, so a hive keeps setup to dependency installs.

**First live rework (2026-12-22, Hawkeye issue #54, PR #55, both closed after).** `/apiary rework` with one line of feedback added one commit in 1m 14s for about $0.04, returned the ready pull request to draft, dismissed the owner's approval, moved the labels `verifying` to `building` to `verifying`, and recorded a `build` run naming the comment. CI on the new commit waited for the approval click.

DECISION (D30, 2026-12-22): the trigger is a comment command, not an issue label; an approver may widen the file list with `+path`; at most 3 reworks per pull request.
