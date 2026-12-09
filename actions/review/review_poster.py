"""Review, job 2 (the poster): validate the worker's answer, then post the review and a commit status.

Writes to the pull request and holds no Claude credential. Trusts nothing the worker said. It never approves,
labels, pushes or merges. Standard library only. See PLAN.md section 10.7.

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, APIARY_RESULT, APIARY_HEAD_SHA, APIARY_STARTED,
APIARY_ENDED, APIARY_MODEL, APIARY_BILLING, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, APIARY_FACTORY_VERSION.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage", "plan"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import gatekeeper  # noqa: E402
import poster as triage_poster  # noqa: E402  (shared: run link, run record)
import proposal  # noqa: E402
import reader as triage_reader  # noqa: E402
import record  # noqa: E402
import review  # noqa: E402
import review_reader  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError


def already_posted(comments, config, url, head_sha):
    """True if this run, on any attempt, already posted its review of this commit."""
    marker = f"<!-- apiary-review run={url.split('/attempts/')[0]}"

    def same_run(body):
        return body.startswith(marker) and body[len(marker):].startswith((" head=", "/attempts/")) \
            and f" head={head_sha} -->" in body.split("\n", 1)[0]
    return any(config.is_factory_or_approver(author) and same_run(body) for author, body in comments)


def apply(github, repo, number, decision, url, head_sha, cut, comments, config, log):
    """Post the review (once per run), then set the status on the commit that was reviewed."""
    if already_posted(comments, config, url, head_sha):
        log("This run's review is already on the pull request. Not posting it again.")
    else:
        github.request("POST", f"/repos/{repo}/issues/{number}/comments",
                       {"body": review.render(decision, url, head_sha, cut)})
    state, description = decision.status
    github.request("POST", f"/repos/{repo}/statuses/{head_sha}",
                   {"state": state, "context": review.STATUS_CONTEXT, "description": description, "target_url": url})
    log(f"Posted the review ({decision.verdict}) and set {review.STATUS_CONTEXT} to {state} on {head_sha[:12]}.")


def run(github, repo, number, raw_result, meta, log=print):
    config = gatekeeper.load_config(github, repo)
    tiers = triage_reader.load_tiers(github, repo)
    try:
        result = json.loads(raw_result)
        if not isinstance(result, dict):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        result = {"is_error": True, "subtype": "bad_result"}
    usage = proposal.usage_from_result(result)
    exit_state, note, failed = "error", "", False
    try:
        answer = review.validate(proposal.answer_from_result(result))
    except proposal.ProposalError as error:
        note = f"No review posted: {error}"
        log(f"::warning::{note}")
        answer = None
    if answer:
        try:
            why, pr = review_reader.eligibility(github, repo, number, config)
        except GitHubError as error:
            why, pr = f"the pull request could not be read ({error})", None
        if not why and pr["head"]["sha"] != meta.get("head_sha"):
            why = "the pull request has new commits since the worker started"
        if why:
            note = f"Review discarded: {why}."
            log(f"::warning::{note}")
        else:
            try:
                files, more = review_reader.read_files(github, repo, number)
                _, cut = review.diff_text(files, more)
                decision = review.decide(answer, review.changed_paths(files), tiers, cut)
                comments = runrecord.read_comments(github, repo, number)
                apply(github, repo, number, decision, meta["run_url"], meta["head_sha"], cut, comments, config, log)
                exit_state = decision.exit
                note = f"{decision.verdict}; {len(decision.findings)} finding(s); floor {decision.floor or 'none'}"
            except GitHubError as error:
                failed = True
                note = f"The review may be only partly posted: {error}"
                log(f"::error::{note}")
    rec = triage_poster.build_record(repo, number, meta, exit_state, usage, note, station="review")
    code = runrecord.run(github, None, repo, rec, log, board=False)  # the board's totals are per issue
    return 2 if failed else code


def main(env=os.environ):
    try:
        with open(env["GITHUB_EVENT_PATH"]) as f:
            number = json.load(f)["pull_request"]["number"]
        api = env.get("GITHUB_API_URL") or "https://api.github.com"
        repo = env["GITHUB_REPOSITORY"]
        meta = {"run_url": triage_poster.run_url(repo, env), "head_sha": env.get("APIARY_HEAD_SHA", ""),
                "started": env.get("APIARY_STARTED") or triage_reader.now(),
                "ended": env.get("APIARY_ENDED") or triage_reader.now(), "model": env.get("APIARY_MODEL", ""),
                "billing": env.get("APIARY_BILLING", ""), "config": env.get("APIARY_FACTORY_VERSION", "")}
        return run(GitHub(env["GH_TOKEN"], api), repo, number, env.get("APIARY_RESULT", ""), meta)
    except record.RecordError as error:
        print(f"::error::Apiary review run record is not valid: {error}")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary review could not post: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
