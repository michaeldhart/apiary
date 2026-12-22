# Hive profile: eyes-on-hawkeye

Status: **onboarded; factory running** (gates landed 2026-11-12, workers installed 2026-12; first full run 2026-12-15, issue #43; rework installed 2026-12-22; see §11 and §12) · Last audited: 2026-11-12 (facts in §1 to §4 are as of that audit) · Owner: Michael Hart

## 1. Identity
- **Repo:** [michaeldhart/eyes-on-hawkeye](https://github.com/michaeldhart/eyes-on-hawkeye), **public**, default branch `main`, 38 commits at audit time, 0 open issues or PRs.
- **What it is:** a community-run, bilingual (English/Spanish) archive of public records about a proposed data center, at eyesonhawkeye.com. Documents (PDFs with OCR text), a client-side timeline, people/organization pages, and AI-written summaries that the site discloses. It is a **content and accountability site more than an app**; accuracy and editorial stance matter more than features.
- **Stack:** Jekyll 4 static site (Ruby 3.4 in CI), Python 3 helper scripts with no dependencies, client-side JS (timeline, Lunr search). GitHub Pages deploys from Actions.
- **How it ships today:** push to `main` triggers the Pages workflow and goes live in roughly 30-90 seconds. No staging.

## 2. Agent-readiness (PLAN.md §2.3 gate)
Measured on a fresh clone in a throwaway directory (2026-11-12):
- **Init:** `bundle install` (about 28 s cold, gems into a local path).
- **Checks:** `python3 scripts/check_people.py` and `python3 scripts/check_i18n.py` (each under 0.1 s, no dependencies).
- **Build:** `JEKYLL_ENV=production bundle exec jekyll build --baseurl ""` (about 1 s, 124 pages, **zero warnings**).
- **Time to green:** about 30 seconds. All six hosted PDFs match the `sha256` in their front matter (verified by a one-off script).
- **Extra tools, only for ingesting new city documents:** poppler (`pdftotext`, `pdfinfo`, `pdftoppm`), `ocrmypdf` and `tesseract`; not on a stock runner (installable with apt).

| Readiness item | Status | Detail |
|---|---|---|
| Fresh clone goes green | ✅ | About 30 s, no warnings. |
| CI on pull requests | ✅ | Added in PR #1: `ci.yml` job `checks` runs both check scripts and a warning-free production build on every PR. (Before that, `pages.yml` ran only on push to `main`.) |
| Branch ruleset on `main` | ✅ | Active since 2026-11-12 (see §9). Available because the repo is public; the free-plan limit in D16 does not apply here. |
| Automated tests | ✅ | Two registry/translation checks, the PDF hash check and an axe-core accessibility check (52 audits: pages x English/Spanish x light/dark, plus the timeline with a record selected, search results and the open mobile menu; hardened in PR #8, with a self-test that exercises the real command line) gate every PR (PRs #1, #2, #5, #8). Browser tests in `tests/*.test.mjs` run there too (PR #50), and `bash scripts/verify.sh` runs everything locally (PR #48). The `checks` job takes about 2 min 50 s. Still missing: an external-link check beyond the timeline. |
| Behavioral/visual checks | ⚠ | Manual preview and an axe-core procedure in CLAUDE.md. |
| Smoke test after deploy | ✅ | `scripts/smoke_test.py` runs against the built site on every PR, against the live site after every deploy, and daily via `monitor.yml` (PR #2). |
| Init script | ✅ | `init.sh` (PR #1). |
| Context files | ✅ | `CLAUDE.md` cut to about 5 KB with an Apiary section; details in `docs/` (PR #1). |
| Issue forms, labels, Projects board | ✅ | Labels created; bug and change issue forms merged (PR #3); board (project #1) exists with the repo linked, fields added and the owner's label-filter views. Still to confirm: the board's auto-add rule. |
| Secrets | ✅ | None in the repo. |
| Deploy blocked by failing checks | ✅ | The people/i18n checks and the build run before the deploy job, so a failing check stops a bad deploy. |

## 3. Context
- **Files agents load:** `CLAUDE.md` (about 18.7 KB), `README.md` (8 KB), and one project skill, `.claude/skills/add-city-document` (a full ingest procedure, including OCR, privacy omissions, Spanish writing rules and a verification step).
- **Overrides needed to run under Apiary:** `CLAUDE.md` says "commit and push when asked" and that pushing to `main` deploys. Under Apiary, **agents never push to `main`**: they work on `apiary/*` branches and open PRs, and the owner merges. Add a short "Running under Apiary" section saying so.
- **Size:** `CLAUDE.md` mixes always-needed conventions with a long content-state table, per-document history and ingest narratives. Recommend splitting it into a short index (a few KB: voice rules, never-touch list, commands) plus deeper docs loaded on demand (editorial, Spanish style, accessibility, content state), following the small always-loaded-layer principle (§1.2).
- **Human decisions agents must not reverse:** names from the public records stay visible; personal emails, phone numbers, home addresses and IP addresses are omitted from OCR text (the PDF is untouched); the home-page overview wording was approved line by line; headline copy the owner edited stays as edited; summaries are AI-written and must keep the AI disclosure everywhere they appear; never invent a date (`undated: true`); a PDF is the record and must never be altered.

## 4. Risk rules (D6)
Tiers measure **blast radius, not file type**. Here prose is the sensitive part: the site makes factual statements about identifiable people, so "just content" is not `R0`.

| Path / pattern | Tier floor | Notes |
|---|---|---|
| `README.md` | R0 | Docs only. |
| `Gemfile`, `Gemfile.lock`, `robots.txt`, `sitemap.xml`, favicons, social cards | R1 | Build must pass. |
| `_layouts/**`, `_includes/**`, `assets/css/**`, `assets/js/**` (styling, markup) | R1 | Must keep zero accessibility violations and the AI-disclosure notes. |
| `_plugins/i18n.rb`, `assets/js/timeline.js`, search (`search.*`, `search.js`), `timeline.*`, `_data/types.yml`, `_data/i18n/*.yml` UI strings, `scripts/add_document.py`, `scripts/make_og_card.py` | R2 | Behavior changes; renaming a type slug means updating every record that uses it. |
| `_documents/**`, `_entries/**`, `_people/**`, `es/**` records, tags, roles, dates, quotes | **R3** | Claims about real people. A change that alters no claim, name, date, role or quote (for example a broken-link or formatting fix) may be proposed as R2 and confirmed by the owner. |
| `index.md`, `es/index.md` ("What the Records Show So Far") | **R3** | Wording was approved line by line; agents may only **propose** edits, listed for approval. |
| `about.md`, `es/about.md`, `contact.md`, `es/contact.md` | **R3** | Carries the AI, analytics and privacy disclosures. |
| `_config.yml` | **R3** | Analytics code, contact form, overview-date markers. A document-ingest task may change only `overview_through` and `overview_reviewed`, together with an overview change the owner approves. |
| `.github/workflows/**`, `scripts/check_people.py`, `scripts/check_i18n.py`, `scripts/check_pdfs.py`, `scripts/smoke_test.py`, `scripts/verify.sh`, `scripts/a11y/**` (the checker, its test runner, exceptions file, package manifests and `.npmrc`), `.apiary/**`, `CLAUDE.md`, `docs/**`, `.claude/**` | **R3** | These are the factory's gates and context (principle 4). Convention changes are proposed in a PR description, not edited by the task. The hive's `CLAUDE.md` lists the same paths (PR #8). |
| `docs/content-state.md` | **R3** (as part of an ingest) | The one `docs/` file an ingest task updates (content table and counts). |
| New files in `assets/documents/**` | **R3** | Only through the ingest skill/script; the hash is computed by the script. |

- **Human-only fields:** `es_reviewed: true` (a person's attestation that a Spanish text was checked), `sha256` (script-computed only), `overview_through` / `overview_reviewed` (set only together with an approved overview edit).
- **Never touch:** existing PDFs in `assets/documents/` (no edits, replacements or deletions; replacing one is owner-only, and the owner recomputes its `sha256`), `_site/`, `.jekyll-cache/`, DNS and Pages settings. New PDFs arrive only through `scripts/add_document.py`, which computes the `sha256`.

## 5. Work types and Detection sources
| Work type | Source / trigger | Typical tier |
|---|---|---|
| **Ingest a new city document** (flagship) | A scheduled watcher compares the PDF links on the city's data-center information page with the `file:` entries in `_documents/` and opens an issue for each new one. Build follows the existing ingest skill. | R3 |
| Overview may be stale | `check_people.py` already warns when a record is newer than `overview_through`; turn that into an issue. The result is a proposal for the owner to approve. | R3 |
| Spanish gaps | `check_i18n.py` failures | follows the path rules |
| Bugs and accessibility regressions | Owner-filed issues; failed checks | R1-R2 |
| Features | RSS feed, corrections log, a switch to Pagefind if the search index grows (owner's open work list) | R2 |
| Dependency and Ruby bumps | Scheduled sweep | R1 |
| Link rot and PDF integrity | Scheduled checks (see §8) | R1 |

## 6. Verify (PLAN.md §2.5)
- **Required checks on every PR (landed):** the two check scripts; the **PDF hash check**; a production build with zero warnings; a **smoke test of the built site**, whose timeline-link check would have caught the recent bug where PDF links were cut off at the first hyphen; the **browser tests** in `tests/` (PR #50); and the **axe-core accessibility check** (PRs #5 and #8; needs Node 22.12 or newer; hermetic except the site's search library on cdnjs, so a CDN outage can fail it). *Still to add:* an internal link check beyond the timeline (for example html-proofer).
- **Evaluator (behavioral):** serve the built site and exercise the timeline (keyboard and click), search in both languages, a document page, a people page, the language switch, in light and dark.
- **Reviewer focus:** every factual statement attributed to who made it; quotes and dates exact and checked against the source page image; no new personal contact details in text; AI disclosure present in any new view that shows a summary; Spanish twin present and matching the Spanish style rules; no generated claim of fact beyond what the records show.

## 7. Deploy and rollback (PLAN.md §2.7)
- **Mechanism:** merge to `main` triggers `pages.yml` (checks, build, upload, deploy) in roughly 30-90 s. Deploy-on-merge is accepted (D8).
- **Blocking gates already in place:** the people and Spanish checks and the build.
- **Smoke test (landed, PR #2):** a `smoke` job after each deploy tests the live site (sitemap pages, JSON feeds, timeline page and PDF links, both language pages for every document with the PDF link, hash and AI note, `hreflang`), with retries for CDN lag. A failure opens an issue. It deliberately does not roll back: a transient failure shouldn't trigger a revert, and reverting is a human call.
- **Rollback:** a revert PR (about 1.5 minutes to redeploy). For a factual error about a person, treat the revert as urgent and notify the owner immediately; it still needs the owner's approval (D1).
- **Note:** the workflow cancels an in-progress deploy when a newer push arrives; this was seen once in recent runs, which is fine.

## 8. Monitoring (PLAN.md §2.9)
A static site has no server-side errors to catch, so signals are about availability, integrity and drift:
- **Deploy status:** a failing check or build fails the run and blocks the deploy (GitHub's own run-failure notifications apply); a failed post-deploy smoke test opens an issue.
- **Daily smoke and uptime check (landed):** `monitor.yml` runs the smoke test against the live site every day at 14:17 UTC; a failure opens an issue or comments on the one already open.
- **Weekly link check** of external source links and the city page.
- **PDF integrity (landed):** the same monitor downloads every PDF and compares it with the front-matter hash on Mondays and on manual runs.
- **Overview staleness** (existing warning) and the **count of unreviewed Spanish records** as drift signals.
- **City-page watcher** (Detection, §5).
- GoatCounter (cookieless) shows traffic but is not an error signal.
- **Watch windows:** R0-R1 1 hour (smoke test), R2 24 hours, R3 7 days. For R3 content the automated signals are weak, so the real check is the owner's re-read and corrections arriving through the site's contact form.
- **Human feedback channel:** the Contact page's form (corrections and tips).
- **Alerts (D19):** GitHub issues, plus the owner's own GitHub notification settings (watch the repo, GitHub Mobile for push). Not built, kept as post-MVP candidates: a push channel for urgent alerts only (site down, PDF hash mismatch, monitor silent), a dead-man switch (for example Healthchecks.io) so a silent monitor is noticed, auto-close of the alert issue on recovery, and severity levels.

## 9. Gates and permissions
- **Branch ruleset on `main` (active, "Protect main (Apiary gates)"):** requires a pull request, the `checks` status check, and one approving review (stale approvals dismissed on push); blocks force pushes and deletion. The repo-admin role (the owner) can bypass, for hotfixes and for PRs opened with the owner's own token, which the owner cannot approve. Agents get no bypass. *Revisit:* once agents run as a separate bot identity (D15), consider removing the bypass.
- **Repo settings:** merged head branches are deleted automatically; auto-merge stays **off** (D1).
- **Labels, issue forms, board:** the 14 `apiary:` state labels, `risk:R0` to `R3` and `type:bug`/`feature`/`chore` exist (2026-11-13). Issue forms (bug and change; blank issues off) were merged in PR #3. The owner-level Projects board "Apiary" (project #1, private) exists with this repo linked and the fields Cost, Runs, Run link and Triage agreed; the owner has set up its label-filter views; the auto-add rule still needs confirming (PLAN.md §3).
- **Secrets the factory needs:** the Claude credential for Phase 0 (D17) as a repo secret (installed, §12). Workflows from forks do not receive it.
- **Who may open or label issues that trigger runs:** the repo is public and has issues enabled, so **strangers can open issues**. Detection and Triage must act only on issues authored by the owner, collaborators or the Apiary bot, and must treat all issue text as untrusted. Only the owner can apply `ready` and `plan-approved` (§2.0).

## 10. Run limits (initial guesses, calibrate with run data)
- Build and rework: the turn limit is twice the plan's budget (at least 10, at most 60), with a 40-minute job timeout; a rework is limited to 3 per pull request. Initial guess for an ingest task: about 150 turns, 180-minute job timeout (OCR plus many entries). One concurrent run per hive.
- Actions minutes are free here (public repo). Costs under D17 show up as subscription usage rather than dollars.

## 11. Onboarding checklist
Items marked **(R3)** touch gates or context, so the owner (with Claude, interactively) lands them first; the factory's own runs start only after the gates exist.
- [x] PR workflow that runs the checks and build without deploying (PR #1).
- [x] Branch ruleset on `main` and repo settings (2026-11-12).
- [x] Apiary section in `CLAUDE.md`, split into a short index plus on-demand docs (PR #1).
- [x] `init.sh` (PR #1).
- [x] Smoke test and PDF hash check scripts and workflows (PR #2).
- [x] Automated axe-core accessibility check in CI (issue #4, PR #5; the first hand-run task, see PLAN.md §9).
- [ ] Add an external-link check **(R3, workflows)**.
- [x] Follow-up from the first run's independent review (issue #7, PR #8; PLAN.md §9 run 2).
- [x] Remaining accessibility-check findings (issue #10, done by hand: PR #37, 2026-12-14; it touched R3 paths, which Build refuses by design).
- [ ] Note for the owner: visitors' search depends on a third-party CDN (Lunr from cdnjs); self-hosting it would remove that.
- [x] Labels created (14 `apiary:` states, 4 `risk:`, 3 `type:`).
- [x] Issue forms merged (PR #3).
- [x] Projects board created (project #1), repo linked, fields added.
- [x] Board views set up by the owner (2026-11-15).
- [ ] Confirm the board's auto-add rule is on for this repo.
- [x] Add the Claude credential secret (D17): `CLAUDE_CODE_OAUTH_TOKEN`; the board token is `APIARY_PROJECT_TOKEN`.
- [x] First factory tasks: throwaway checks (issues #12, #28, #31, #36), then the first real run, issue #43 (a footer date, R2; PLAN.md §9 run 3).
- [ ] More small R1 or R2 items (for example the RSS feed, R2) before any R3 content ingest; then the first ingest, with the owner approving every claim. Build refuses R3 paths, so an ingest or a change to the checkers is hand-made until that changes.
- [x] Site checks and browser tests available to Build (`scripts/verify.sh`, `tests/`; PRs #48, #50).
- [x] Rework from pull request feedback installed (PR #53) and checked live (issue #54, PR #55).

## 12. Factory install (as of 2026-12-22)
What a hive needs for the workers to run, so the next hive can copy it. Everything under `.github/workflows/` and `.apiary/` is `R3` (a gate).
- **Workflows**, each pinned to a full apiary commit (now `74a1d03`; moving a pin is a pull request here): `apiary-gatekeeper.yml` (issues: opened, labeled, unlabeled, closed), `apiary-triage.yml`, `apiary-plan.yml`, `apiary-build.yml`, `apiary-review.yml`, `apiary-rework.yml` (a comment on a pull request). Each worker has a read-only `agent` job and a `post` job (README of each action in apiary).
- **Config:** `.apiary/hive.json` holds the approvers (the owner), the automation identity (`github-actions[bot]`, written with its suffix) and the path-to-tier rules of §4.
- **Secrets:** `CLAUDE_CODE_OAUTH_TOKEN` (the `agent` jobs only) and `APIARY_PROJECT_TOKEN` (the run record's board update).
- **Repo settings the install needed:** Actions may create pull requests (Build opens a draft); an Actions policy that allows `pull_request_target` for `apiary-review.yml` only (GitHub blocks it on public repos otherwise); the ruleset still requires the `checks` status and one approving review.
- **Build's and rework's commands:** the three Python check scripts (`check_people.py`, `check_i18n.py`, `check_pdfs.py`) and `bash scripts/verify.sh`, after a setup that installs Ruby, Node and a browser. The worker's report of what it ran is its own word; CI is the proof. These jobs only restore the npm and browser caches; setup-ruby saves the gems at install, before the worker starts.
- **Human steps per task:** apply `apiary:ready`, apply `apiary:plan-approved`, read the draft and click "Approve workflows to run", mark the draft ready, merge. To send it back, comment `/apiary rework` and what to change on the pull request, then approve CI and mark it ready again.
- **Known quirks:** CI on a Build pull request waits for that click; the browser install in `ci.yml` failed once on a third-party apt repository (rerun fixed it); a rework dismisses an earlier approval.
