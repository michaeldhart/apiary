"""Build, job 2 (the poster): check the worker's patch, and only then push it as a draft pull request.

Has write access and no Claude credential, and trusts nothing the worker or its job said. The patch is
data: it is checked by rules against the approved plan before and after `git apply` (git's own list of
what changed is the one that counts), applied to a fresh checkout of the commit the worker started from,
and committed with hooks off. Standard library only.

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, APIARY_RESULT, APIARY_PATCH, APIARY_PATCH_BYTES,
APIARY_BASE_SHA, APIARY_ISSUE_SHA, APIARY_STARTED, APIARY_ENDED, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT,
GITHUB_WORKSPACE, and optionally APIARY_CI_WORKFLOW, APIARY_MODEL, APIARY_BILLING, APIARY_FACTORY_VERSION,
APIARY_PROJECT_TOKEN. The working directory is a checkout of APIARY_BASE_SHA with push credentials.
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage", "plan"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import binding  # noqa: E402
import build  # noqa: E402
import build_reader  # noqa: E402
import gatekeeper  # noqa: E402
import poster as triage_poster  # noqa: E402  (shared: run link, run record)
import proposal  # noqa: E402
import reader as triage_reader  # noqa: E402
import record  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError
IDENTITY = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


class GitFailed(Exception):
    pass


def git(*args, cwd, stdin=None):
    """Run git with hooks off and no prompts. Returns stdout bytes, or raises GitFailed with git's message."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args], cwd=cwd,
                          input=stdin, capture_output=True, env=env)
    if done.returncode:
        raise GitFailed(f"git {args[0]} failed: " + done.stderr.decode("utf-8", "replace").strip()[:200])
    return done.stdout


def refusals(answer, packed, size, details, tiers):
    """(reasons the change cannot become a pull request, or [], the patch text or None). Pure apart from reading `answer`."""
    if answer.outcome == "blocked":
        return ["the worker stopped without finishing"], None
    if size < 0:
        return ["the worker's changes could not be collected"], None
    if size == 0:
        return ["the worker changed nothing"], None
    if not packed:
        return [f"the patch is {size} bytes, over the limit of {build.MAX_PATCH}; split the plan into smaller cells"], None
    try:
        text = build.unpack(packed).decode("utf-8")
    except (build.BuildError, UnicodeDecodeError) as error:
        return [f"the patch cannot be used: {error}"], None
    if build.added_secrets(text):
        return ["an added line looks like it holds a credential"], None
    try:
        changes = build.parse_patch(text)
    except build.BuildError as error:
        return [f"the patch cannot be used: {error}"], None
    problems = build.check_changes(changes, [p for p, _ in details["plan"].files], tiers, details["tier"])
    return problems, text


def stage(text, tiers, details, branch, cwd):
    """Apply the checked patch on a new branch. Returns (reasons it must not be committed, or [], the paths it changes)."""
    git("checkout", "-q", "-b", branch, cwd=cwd)
    with tempfile.NamedTemporaryFile("w", suffix=".patch", delete=False, encoding="utf-8") as f:
        f.write(text)
        name = f.name
    try:
        git("apply", "--index", "--whitespace=nowarn", name, cwd=cwd)
    except GitFailed as error:
        return [f"the patch does not apply to the commit the worker started from ({error})"], []
    finally:
        os.unlink(name)
    try:
        actual = build.parse_raw(git("diff", "--cached", "--raw", "-z", "--no-renames", "HEAD", cwd=cwd))
    except build.BuildError as error:
        return [str(error)], []
    return (build.check_changes(actual, [p for p, _ in details["plan"].files], tiers, details["tier"]),
            list(dict.fromkeys(c.path for c in actual)))


def remote_has(branch, cwd):
    try:
        return bool(git("ls-remote", "--heads", "origin", branch, cwd=cwd).strip())
    except GitFailed:
        return False


def commit_and_push(answer, number, branch, cwd):
    git("-c", f"user.name={IDENTITY[0]}", "-c", f"user.email={IDENTITY[1]}", "commit", "-q", "-m",
        build.pr_title(number, answer) + f"\n\nCloses #{number}", cwd=cwd)
    git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=cwd)


def swap(github, base, add, remove):
    github.request("POST", f"{base}/labels", {"labels": [add]})
    github.request("DELETE", f"{base}/labels/{urllib.parse.quote(remove, safe='')}", allow=(404,))


def block(github, repo, number, reasons, answer, url, comments, config, log):
    base = f"/repos/{repo}/issues/{number}"
    if any(config.is_factory_or_approver(a) and build.same_run(b, url) for a, b in comments):
        log("This run's explanation is already on the issue. Not posting it again.")
    else:
        github.request("POST", f"{base}/comments", {"body": build.render_blocked(number, reasons, answer, url)})
    swap(github, base, "apiary:blocked", "apiary:plan-approved")
    log("Build stopped: " + "; ".join(reasons))


def open_pull_request(github, repo, number, branch, details, answer, paths, url, log):
    """The pull request for this run's branch: the one that already exists, or a new draft."""
    owner = repo.split("/", 1)[0]
    found = github.request("GET", f"/repos/{repo}/pulls?head={urllib.parse.quote(owner + ':' + branch, safe=':')}&state=all")
    if found:
        log(f"Pull request #{found[0]['number']} already exists for {branch}.")
        return found[0]["number"], False
    default = github.request("GET", f"/repos/{repo}")["default_branch"]
    made = github.request("POST", f"/repos/{repo}/pulls", {
        "title": build.pr_title(number, answer), "head": branch, "base": default, "draft": True,
        "body": build.render_pull_request(number, details["plan"], details["tier"], answer, paths, url)})
    return made["number"], True


def run(github, project_github, repo, number, raw_result, packed, size, meta, cwd, log=print):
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
        log(f"#{number} is a pull request. Nothing done.")
        return 0
    exit_state, note, failed = "error", "", False
    answer, problem = None, None
    try:
        answer = build.validate(proposal.answer_from_result(result))
    except proposal.ProposalError as error:
        problem = str(error)
    if problem:
        note = f"Nothing built: {problem}"
        log(f"::warning::{note}")
    else:
        resume = bool(github.request("GET", f"/repos/{repo}/pulls?head=" + urllib.parse.quote(
            repo.split("/", 1)[0] + ":" + build.branch_name(number, meta["run_url"].split("/runs/")[1].split("/")[0]), safe=":") + "&state=open"))
        why, details = build_reader.eligibility(github, repo, number, config, resume=resume)
        if not why and binding.issue_digest(details["title"], details["body"]) != meta.get("issue_sha"):
            why = "the issue text changed while the worker was running"
        if not why:
            head = git("rev-parse", "HEAD", cwd=cwd).decode().strip()
            if head != meta.get("base_sha"):
                why = "this checkout is not the commit the worker started from"
        if why:
            note = f"Build discarded: {why}."
            log(f"::warning::{note}")
        else:
            try:
                exit_state, note, failed = publish(github, repo, number, answer, packed, size, details, tiers, config, meta, cwd, log)
            except (GitHubError, GitFailed) as error:
                failed = True
                note = f"The build may be only partly applied: {error}"
                log(f"::error::{note}")
    rec = triage_poster.build_record(repo, number, meta, exit_state, usage, note, station="build")
    code = runrecord.run(github, project_github, repo, rec, log)
    return 2 if failed else code


def publish(github, repo, number, answer, packed, size, details, tiers, config, meta, cwd, log):
    """Returns (exit, note, failed). Checks the patch, then pushes and opens the draft pull request, or blocks the issue."""
    url = meta["run_url"]
    run_id = url.split("/runs/")[1].split("/")[0]
    branch = build.branch_name(number, run_id)
    comments = runrecord.read_comments(github, repo, number)
    base = f"/repos/{repo}/issues/{number}"
    reuse = remote_has(branch, cwd)  # a retry of this run already pushed
    paths, reasons = [p for p, _ in details["plan"].files], []
    if not reuse:
        reasons, text = refusals(answer, packed, size, details, tiers)
        if not reasons:
            reasons, paths = stage(text, tiers, details, branch, cwd)
    if reasons:
        block(github, repo, number, reasons, answer, url, comments, config, log)
        return "blocked", "Stopped: " + "; ".join(reasons), False
    if not reuse:
        commit_and_push(answer, number, branch, cwd)
    pull, _ = open_pull_request(github, repo, number, branch, details, answer, paths, url, log)
    swap(github, base, "apiary:building", "apiary:plan-approved")
    swap(github, base, "apiary:verifying", "apiary:building")
    # On a retry the first attempt may have stopped before CI was dispatched; a second run is harmless.
    started = start_ci(github, repo, branch, meta.get("ci_workflow") or "ci.yml", log)
    if not started:
        github.request("POST", f"/repos/{repo}/issues/{pull}/comments", {"body": "\n".join([
            build.marker(url), "**Apiary build:** the hive's CI could not be started on this branch "
            f"(workflow `{meta.get('ci_workflow') or 'ci.yml'}` needs a `workflow_dispatch` trigger). "
            "Close and reopen the pull request, or push to the branch, to start it."])})
    log(f"Opened draft pull request #{pull} from {branch}.")
    return "pass", f"draft pull request #{pull}; {len(paths)} file(s); tier {details['tier']}", False


def start_ci(github, repo, branch, workflow, log):
    """Dispatch the hive's CI on the branch: a push with the default token starts no run. True if it started."""
    try:
        github.request("POST", f"/repos/{repo}/actions/workflows/{urllib.parse.quote(workflow, safe='')}/dispatches", {"ref": branch})
        return True
    except GitHubError as error:
        log(f"::warning::CI was not started: {error}")
        return False


def main(env=os.environ):
    try:
        with open(env["GITHUB_EVENT_PATH"]) as f:
            number = json.load(f)["issue"]["number"]
        api = env.get("GITHUB_API_URL") or "https://api.github.com"
        repo = env["GITHUB_REPOSITORY"]
        token = env.get("APIARY_PROJECT_TOKEN", "").strip()
        meta = {"run_url": triage_poster.run_url(repo, env), "issue_sha": env.get("APIARY_ISSUE_SHA", ""),
                "base_sha": env.get("APIARY_BASE_SHA", ""), "ci_workflow": env.get("APIARY_CI_WORKFLOW", ""),
                "started": env.get("APIARY_STARTED") or triage_reader.now(),
                "ended": env.get("APIARY_ENDED") or triage_reader.now(), "model": env.get("APIARY_MODEL", ""),
                "billing": env.get("APIARY_BILLING", ""), "config": env.get("APIARY_FACTORY_VERSION", "")}
        return run(GitHub(env["GH_TOKEN"], api), GitHub(token, api) if token else None, repo, number,
                   env.get("APIARY_RESULT", ""), env.get("APIARY_PATCH", ""), int(env.get("APIARY_PATCH_BYTES") or 0), meta,
                   env.get("GITHUB_WORKSPACE") or os.getcwd())
    except record.RecordError as error:
        print(f"::error::Apiary build run record is not valid: {error}")
        return 2
    except (GitHubError, GitFailed, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary build could not post: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
