"""Plan, job 2 (the poster): turn the worker's answer into a plan comment, labels and a run record.

Can write to the issue, holds no Claude credential, and trusts nothing the worker said: the answer is
validated, the tier and lint are decided here, and the issue is re-checked (still validly ready, text
unchanged since the worker read it) before anything is posted. Standard library only.

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, APIARY_RESULT, APIARY_ISSUE_SHA,
APIARY_STARTED, APIARY_ENDED, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, and optionally APIARY_MODEL,
APIARY_BILLING, APIARY_FACTORY_VERSION, APIARY_PROJECT_TOKEN.
"""
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import binding  # noqa: E402
import gatekeeper  # noqa: E402
import plan  # noqa: E402
import plan_reader  # noqa: E402
import poster as triage_poster  # noqa: E402  (shared: run link, run record)
import proposal  # noqa: E402
import reader as triage_reader  # noqa: E402
import record  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError


def issue_tier(labels):
    tiers = [l[len("risk:"):] for l in labels if l.startswith("risk:") and l[len("risk:"):] in proposal.TIERS]
    return max(tiers) if tiers else None


def already_posted(comments, config, url):
    """True if this run, on any attempt, already posted. A retry has a new attempt URL, not a new run."""
    marker = "<!-- apiary-plan run=" + url.split("/attempts/")[0]
    def same_run(body):
        return body.startswith(marker) and body[len(marker):].startswith((" -->", "/attempts/"))
    return any(config.is_factory_or_approver(author) and same_run(body) for author, body in comments)


def apply(github, repo, number, decision, labels, url, issue_sha, comments, config, log):
    base = f"/repos/{repo}/issues/{number}"
    if already_posted(comments, config, url):
        log("This run's plan is already on the issue. Not posting it again.")
    else:
        body = plan.render(decision, url, issue_sha, binding.plan_digest(decision.plan.to_json()))
        github.request("POST", f"{base}/comments", {"body": body})
    old_risk = [l for l in labels if l.startswith("risk:")]
    add = [decision.state]
    if f"risk:{decision.tier}" not in labels and (decision.raised or not old_risk):
        add.append(f"risk:{decision.tier}")
    github.request("POST", f"{base}/labels", {"labels": add})
    remove = ["apiary:ready"] + ([l for l in old_risk if l != f"risk:{decision.tier}"] if decision.raised else [])
    for label in remove:
        github.request("DELETE", f"{base}/labels/{urllib.parse.quote(label, safe='')}", allow=(404,))
    log(f"Posted the plan ({decision.verdict}, {decision.tier}). Labels added: {', '.join(add)}; removed: {', '.join(remove)}")


def run(github, project_github, repo, number, raw_result, meta, log=print):
    config = gatekeeper.load_config(github, repo)
    tiers = triage_reader.load_tiers(github, repo)
    try:
        result = json.loads(raw_result)
        if not isinstance(result, dict):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        result = {"is_error": True, "subtype": "bad_result"}
    usage = proposal.usage_from_result(result)

    issue = github.request("GET", f"/repos/{repo}/issues/{number}")
    if "pull_request" in issue:
        log(f"#{number} is a pull request. Nothing posted.")
        return 0
    labels = [l["name"] for l in issue.get("labels", []) if isinstance(l, dict) and "name" in l]
    exit_state, note, failed = "error", "", False
    decision, problem = None, None
    try:
        decision = plan.decide(plan.validate(proposal.answer_from_result(result)), tiers, issue_tier(labels))
    except proposal.ProposalError as error:
        problem = str(error)
    if problem:
        note = f"No plan posted: {problem}"
        log(f"::warning::{note}")
    else:
        why, details = plan_reader.eligibility(github, repo, number, config)
        if not why and binding.issue_digest(details["title"], details["body"]) != meta.get("issue_sha"):
            why = "the issue text changed while the plan was being written"
        if why:
            note = f"Plan discarded: {why}."
            log(f"::warning::{note}")
        else:
            try:
                comments = runrecord.read_comments(github, repo, number)
                apply(github, repo, number, decision, details["labels"], meta["run_url"], meta["issue_sha"], comments, config, log)
                exit_state = decision.exit
                note = f"{decision.verdict}; {decision.tier}; about {decision.plan.budget_turns} build turns"
            except GitHubError as error:
                failed = True
                note = f"The plan may be only partly applied: {error}"
                log(f"::error::{note}")
    rec = triage_poster.build_record(repo, number, meta, exit_state, usage, note, station="plan")
    code = runrecord.run(github, project_github, repo, rec, log)
    return 2 if failed else code


def main(env=os.environ):
    try:
        with open(env["GITHUB_EVENT_PATH"]) as f:
            number = json.load(f)["issue"]["number"]
        api = env.get("GITHUB_API_URL") or "https://api.github.com"
        repo = env["GITHUB_REPOSITORY"]
        token = env.get("APIARY_PROJECT_TOKEN", "").strip()
        meta = {"run_url": triage_poster.run_url(repo, env), "issue_sha": env.get("APIARY_ISSUE_SHA", ""),
                "started": env.get("APIARY_STARTED") or triage_reader.now(),
                "ended": env.get("APIARY_ENDED") or triage_reader.now(), "model": env.get("APIARY_MODEL", ""),
                "billing": env.get("APIARY_BILLING", ""), "config": env.get("APIARY_FACTORY_VERSION", "")}
        return run(GitHub(env["GH_TOKEN"], api), GitHub(token, api) if token else None, repo, number,
                   env.get("APIARY_RESULT", ""), meta)
    except record.RecordError as error:
        print(f"::error::Apiary plan run record is not valid: {error}")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary plan could not post: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
