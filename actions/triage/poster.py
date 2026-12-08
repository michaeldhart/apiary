"""Triage, job 2 (the poster): turn the agent's answer into a proposal comment, labels and a run record.

This job can write to the issue but holds no Claude credential. The agent's answer is parsed and
validated, the tier floor and readiness are decided here by rules, and only then is anything
posted. A bad answer posts nothing but the run record, with exit "error". Standard library only.

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, APIARY_RESULT, APIARY_STARTED,
APIARY_ENDED, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, and optionally APIARY_MODEL, APIARY_BILLING,
APIARY_FACTORY_VERSION, APIARY_PROJECT_TOKEN.
"""
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "gatekeeper"))
sys.path.insert(0, os.path.join(HERE, "..", "runrecord"))

import reader  # noqa: E402
import gatekeeper  # noqa: E402
import proposal  # noqa: E402
import record  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError


def run_url(repo, env):
    url = f"https://github.com/{repo}/actions/runs/{env['GITHUB_RUN_ID']}"
    attempt = env.get("GITHUB_RUN_ATTEMPT", "1")
    return url if attempt in ("", "1") else f"{url}/attempts/{attempt}"


def build_record(repo, number, meta, exit_state, usage, note, station="triage"):
    return record.validate({
        "schema": 1, "hive": repo, "issue": number, "station": station, "run_url": meta["run_url"],
        "started": meta["started"], "ended": meta["ended"], "exit": exit_state,
        "billing": meta.get("billing") or "subscription", "model": meta.get("model") or None,
        "config": meta.get("config") or None, "turns": usage["turns"], "tokens": usage["tokens"],
        "cost_usd": usage["cost_usd"], "note": note[:record.NOTE_LIMIT]})


def already_posted(comments, config, url):
    """True if this run, on any attempt, already posted. A retry has a new attempt URL, not a new run."""
    marker = "<!-- apiary-triage run=" + url.split("/attempts/")[0]
    def same_run(body):
        return body.startswith(marker) and body[len(marker):].startswith((" -->", "/attempts/"))
    return any(config.is_factory_or_approver(author) and same_run(body) for author, body in comments)


def apply(github, repo, number, decision, labels, url, comments, config, log):
    """Post the proposal (once per run), then swap the state label and add type and risk labels the issue lacks."""
    base = f"/repos/{repo}/issues/{number}"
    if already_posted(comments, config, url):
        log("This run's proposal is already on the issue. Not posting it again.")
    else:
        github.request("POST", f"{base}/comments", {"body": proposal.render(decision, url)})
    names = {l["name"] for l in labels}
    add = [decision.state] + [l for l in decision.labels
                              if not any(n.startswith(l.split(":")[0] + ":") for n in names)]
    github.request("POST", f"{base}/labels", {"labels": add})
    github.request("DELETE", f"{base}/labels/{urllib.parse.quote('apiary:detected', safe='')}", allow=(404,))
    log(f"Posted the proposal ({decision.verdict}, {decision.tier}). Labels added: {', '.join(add)}")


def run(github, project_github, repo, number, raw_result, meta, log=print):
    config = gatekeeper.load_config(github, repo)
    tiers = reader.load_tiers(github, repo)
    try:
        result = json.loads(raw_result)
        if not isinstance(result, dict):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        result = {"is_error": True, "subtype": "bad_result"}
    usage = proposal.usage_from_result(result)

    decision, problem = None, None
    try:
        decision = proposal.decide(proposal.validate(proposal.answer_from_result(result)), tiers)
    except proposal.ProposalError as error:
        problem = str(error)

    issue = github.request("GET", f"/repos/{repo}/issues/{number}")
    if "pull_request" in issue or not config.is_factory_or_approver((issue.get("user") or {}).get("login", "")):
        log(f"Issue #{number} is not one this worker may triage. Nothing posted.")
        return 0
    exit_state, note, failed = "error", "", False
    if problem:
        note = f"No proposal posted: {problem}"
        log(f"::warning::{note}")
    else:
        why = reader.eligible(issue, config)
        if why:
            note = f"Proposal discarded: the issue changed while triage ran ({why})."
            log(f"::warning::{note}")
        else:
            try:
                comments = runrecord.read_comments(github, repo, number)
                apply(github, repo, number, decision, issue.get("labels", []), meta["run_url"], comments, config, log)
                exit_state = decision.exit
                note = f"{decision.verdict}; {decision.tier}; size {decision.proposal.size}"
            except GitHubError as error:
                failed = True
                note = f"The proposal may be only partly applied: {error}"
                log(f"::error::{note}")
    rec = build_record(repo, number, meta, exit_state, usage, note)
    code = runrecord.run(github, project_github, repo, rec, log)
    return 2 if failed else code


def main(env=os.environ):
    try:
        with open(env["GITHUB_EVENT_PATH"]) as f:
            number = json.load(f)["issue"]["number"]
        api = env.get("GITHUB_API_URL") or "https://api.github.com"
        repo = env["GITHUB_REPOSITORY"]
        token = env.get("APIARY_PROJECT_TOKEN", "").strip()
        meta = {"run_url": run_url(repo, env), "started": env.get("APIARY_STARTED") or reader.now(),
                "ended": env.get("APIARY_ENDED") or reader.now(), "model": env.get("APIARY_MODEL", ""),
                "billing": env.get("APIARY_BILLING", ""), "config": env.get("APIARY_FACTORY_VERSION", "")}
        return run(GitHub(env["GH_TOKEN"], api), GitHub(token, api) if token else None, repo, number,
                   env.get("APIARY_RESULT", ""), meta)
    except record.RecordError as error:
        print(f"::error::Apiary triage run record is not valid: {error}")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary triage could not post: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
