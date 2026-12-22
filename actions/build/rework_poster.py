"""Rework, job 2: check the worker's patch and, only then, add one commit to the pull request (PLAN.md 10.9).

Has write access and no Claude credential. Same patch rules as a first build, with the files the approver
added. It never force-pushes, pushes only if the branch has not moved, and leaves the issue and pull request
as they were if it stops. Standard library only.

Environment: as build_poster.py, plus APIARY_COMMENT_ID and APIARY_REFUSAL. The working directory is a
checkout of APIARY_BASE_SHA (the pull request's head) with push credentials.
"""
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage", "plan"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import binding  # noqa: E402
import build  # noqa: E402
import build_poster  # noqa: E402
import build_reader  # noqa: E402
import gatekeeper  # noqa: E402
import poster as triage_poster  # noqa: E402
import proposal  # noqa: E402
import reader as triage_reader  # noqa: E402
import record  # noqa: E402
import rework  # noqa: E402
import rework_reader  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError, GitFailed = gatekeeper.GitHub, gatekeeper.GitHubError, build_poster.GitFailed
git = build_poster.git
TRAILER = "Apiary-Rework-Run: "
TO_DRAFT = "mutation($id: ID!) { convertPullRequestToDraft(input: {pullRequestId: $id}) { clientMutationId } }"


def stopped_marker(run_url):
    return f"<!-- apiary-rework-stopped run={run_url.split('/attempts/')[0]} -->"


def say_stopped(github, repo, pull, reasons, answer, url, log):
    """Explain on the pull request, once. Labels and the branch stay as they are."""
    mark = stopped_marker(url)
    if not any((c.get("body") or "").startswith(mark) for c in build_reader.read_comments(github, repo, pull)):
        md = proposal._md
        lines = [mark, "**Apiary rework stopped:** nothing new was pushed, and the issue is unchanged.", ""]
        lines += [f"- {md(r)}" for r in reasons]
        if answer and answer.outcome == "blocked":
            lines += ["", f"The worker said: {md(answer.summary)}"] + [f"- {md(n)}" for n in answer.notes]
        github.request("POST", f"/repos/{repo}/issues/{pull}/comments", {"body": "\n".join(lines)})
    log("Rework stopped: " + "; ".join(reasons))


def render_done(command_id, url, answer, paths):
    md = proposal._md
    lines = [rework.marker(command_id, url), f"**Apiary rework** (a worker's change, not an approval): {md(answer.summary)}", "",
             "- Files changed: " + ", ".join(f"`{p}`" for p in sorted(paths)), f"- Run: {url}"]
    if answer.ran:
        lines += ["", "What it ran, as the worker reports it:"] + [f"- {md(r)}" for r in answer.ran]
    if answer.notes:
        lines += ["", "Notes from the worker:"] + [f"- {md(n)}" for n in answer.notes]
    lines += ["", "The pull request is a draft again. Read the new commit, approve the CI run, and mark it ready to have it reviewed."]
    return "\n".join(lines)


def pushed_by(run_id, branch, base_sha, cwd):
    """The paths this run already pushed to the branch, or None if its head is not this run's commit."""
    try:
        git("fetch", "-q", "origin", branch, cwd=cwd)
        parent = git("rev-parse", "FETCH_HEAD^", cwd=cwd).decode().strip()
        message = git("log", "-1", "--format=%B", "FETCH_HEAD", cwd=cwd).decode("utf-8", "replace")
        if parent != base_sha or TRAILER + run_id not in message.splitlines():
            return None
        return git("diff", "--name-only", "-z", "FETCH_HEAD^", "FETCH_HEAD", cwd=cwd).decode("utf-8").strip("\0").split("\0")
    except GitFailed:
        return None


def remote_head(branch, cwd):
    out = git("ls-remote", "--heads", "origin", f"refs/heads/{branch}", cwd=cwd).decode().split()
    return out[0] if out else ""


def move_labels(github, base, state):
    """state -> building -> verifying, whatever an earlier attempt left behind.

    The history only moves when a label is really added, so each one is taken off before it is put on.
    """
    def take(name):
        github.request("DELETE", f"{base}/labels/{urllib.parse.quote('apiary:' + name, safe='')}", allow=(404,))

    def put(name):
        github.request("POST", f"{base}/labels", {"labels": ["apiary:" + name]})

    if state != "building":
        take("building")
        put("building")
        take(state)
    take("verifying")
    put("verifying")
    take("building")


def publish(github, repo, pull, command_id, answer, packed, size, details, tiers, meta, cwd, done, log):
    """Returns (exit, note). `done` is the paths already pushed by an earlier attempt of this run, or None."""
    url = meta["run_url"]
    run_id = url.split("/runs/")[1].split("/")[0]
    branch, number = details["branch"], details["number"]
    paths = done
    if done is None:
        wide = {**details, "plan": rework.widened(details["plan"], details["extra"])}
        reasons, text = build_poster.refusals(answer, packed, size, wide, tiers)
        if not reasons:
            reasons, paths = build_poster.stage(text, tiers, wide, branch, cwd)
        if not reasons and remote_head(branch, cwd) != meta["base_sha"]:
            reasons = ["the branch moved while the worker was running; post the command again"]
        if reasons:
            say_stopped(github, repo, pull, reasons, answer, url, log)
            return "blocked", "Rework stopped: " + "; ".join(reasons)
        name, email = build_poster.IDENTITY
        git("-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-q", "-m",
            f"Rework #{number}: {build.one_line(answer.summary)[:80]}\n\n{TRAILER}{run_id}\n{rework.COMMAND_TRAILER}{int(command_id)}", cwd=cwd)
        git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=cwd)
    mine = rework.marker(command_id, url).split(" run=")[0]
    if not any((c.get("body") or "").startswith(mine) and config_login(c) in meta["automation"]
               for c in build_reader.read_comments(github, repo, pull)):
        github.request("POST", f"/repos/{repo}/issues/{pull}/comments", {"body": render_done(command_id, url, answer, paths)})
    if not details["draft"]:
        github.graphql(TO_DRAFT, {"id": details["node_id"]})   # a token push starts no review; marking ready does
    move_labels(github, f"/repos/{repo}/issues/{number}", details["state"])
    log(f"Pushed the rework to {branch}.")
    return "pass", f"rework of pull request #{pull}, comment {int(command_id)}; {len(paths)} file(s); tier {details['tier']}"


def config_login(comment):
    return ((comment.get("user") or {}).get("login") or "").lower()


def run(github, project_github, repo, pull, command_id, raw_result, packed, size, meta, cwd, refusal="", log=print):
    config = gatekeeper.load_config(github, repo)
    if refusal:
        # Only an approver is answered, so a stranger's comment cannot make the factory post anything.
        command = github.request("GET", f"/repos/{repo}/issues/comments/{int(command_id)}")
        if config.is_approver((command.get("user") or {}).get("login", "")):
            say_stopped(github, repo, pull, [refusal], None, meta["run_url"], log)
        return 0
    tiers = triage_reader.load_tiers(github, repo)
    try:
        result = json.loads(raw_result)
        if not isinstance(result, dict):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        result = {"is_error": True, "subtype": "bad_result"}
    usage = proposal.usage_from_result(result)
    head_ref = github.request("GET", f"/repos/{repo}/pulls/{int(pull)}")["head"]["ref"]
    number = rework.issue_number(head_ref)
    if number is None:
        log(f"#{pull} is not a factory pull request. Nothing done.")
        return 0
    meta = {**meta, "automation": {a.lower() for a in config.automation}}
    exit_state, note, failed, answer = "error", "", False, None
    try:
        answer = build.validate(proposal.answer_from_result(result))
    except proposal.ProposalError as error:
        note = f"Nothing reworked: {error}"
        say_stopped(github, repo, pull, [f"the run produced no usable answer (the worker or an earlier step failed): {error}"], None, meta["run_url"], log)
    if answer:
        run_id = meta["run_url"].split("/runs/")[1].split("/")[0]
        done = pushed_by(run_id, head_ref, meta.get("base_sha"), cwd)
        why, details = rework_reader.eligibility(github, repo, pull, command_id, config, pushed=done is not None)
        if not why and binding.issue_digest(details["title"], details["body"]) != meta.get("issue_sha"):
            why = "the issue text changed while the worker was running"
        if not why and done is None:
            head = git("rev-parse", "HEAD", cwd=cwd).decode().strip()
            if not head == meta.get("base_sha") == details["head"]:
                why = "the branch moved while the worker was running; post the command again"
        if why:
            note = f"Rework discarded: {why}."
            say_stopped(github, repo, pull, [why], None, meta["run_url"], log)
        else:
            try:
                exit_state, note = publish(github, repo, pull, command_id, answer, packed, size, details, tiers, meta,
                                           cwd, done, log)
            except (GitHubError, GitFailed) as error:
                failed, note = True, f"The rework may be only partly applied: {error}"
                log(f"::error::{note}")
    rec = triage_poster.build_record(repo, number, meta, exit_state, usage, note, station="build")
    code = runrecord.run(github, project_github, repo, rec, log)
    return 2 if failed else code


def main(env=os.environ):
    try:
        with open(env["GITHUB_EVENT_PATH"]) as f:
            event = json.load(f)
        api = env.get("GITHUB_API_URL") or "https://api.github.com"
        repo = env["GITHUB_REPOSITORY"]
        token = env.get("APIARY_PROJECT_TOKEN", "").strip()
        meta = {"run_url": triage_poster.run_url(repo, env), "issue_sha": env.get("APIARY_ISSUE_SHA", ""),
                "base_sha": env.get("APIARY_BASE_SHA", ""),
                "started": env.get("APIARY_STARTED") or triage_reader.now(),
                "ended": env.get("APIARY_ENDED") or triage_reader.now(), "model": env.get("APIARY_MODEL", ""),
                "billing": env.get("APIARY_BILLING", ""), "config": env.get("APIARY_FACTORY_VERSION", "")}
        return run(GitHub(env["GH_TOKEN"], api), GitHub(token, api) if token else None, repo, event["issue"]["number"],
                   event["comment"]["id"], env.get("APIARY_RESULT", ""), env.get("APIARY_PATCH", ""),
                   int(env.get("APIARY_PATCH_BYTES") or 0), meta, env.get("GITHUB_WORKSPACE") or os.getcwd(),
                   env.get("APIARY_REFUSAL", ""))
    except record.RecordError as error:
        print(f"::error::Apiary rework run record is not valid: {error}")
        return 2
    except (GitHubError, GitFailed, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary rework could not post: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
