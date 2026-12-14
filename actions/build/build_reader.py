"""Build, job 1 (the reader): decide whether to build, run no code itself, and collect what the worker changed.

Holds the Claude credential and no write token. The worker edits a checkout of the default branch; this
job turns the result into one patch and hands it, untrusted, to build_poster.py, which runs as a separate
job without the credential. Standard library only.

  build_reader.py prepare   check the issue still carries a valid, unchanged approval; write the prompt
  build_reader.py finish    collect the worker's answer and the patch it left in the working tree

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, GITHUB_OUTPUT, APIARY_PROMPT_FILE,
APIARY_CLAUDE_OUT, APIARY_COMMANDS (one allowed Bash pattern per line), APIARY_BUILD ("off" disables).
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage", "plan"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import binding  # noqa: E402
import build  # noqa: E402
import gatekeeper  # noqa: E402
import plan as planning  # noqa: E402
import plan_reader  # noqa: E402
import proposal  # noqa: E402
import reader as triage_reader  # noqa: E402  (shared: tier rules, outputs, result trimming)
import rules  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError
PLAN_MARKER = "<!-- apiary-plan"


def read_comments(github, repo, number):
    """Every comment on the issue with its author and times, oldest first."""
    comments, page = [], 1
    while True:
        batch = github.request("GET", f"/repos/{repo}/issues/{number}/comments?per_page=100&page={page}")
        comments += [c for c in batch if isinstance(c, dict)]
        if len(batch) < 100:
            return comments
        page += 1


def find_plan(comments, config):
    """(why not or None, the one plan comment). Only the factory's and approvers' comments count.

    A plan that bounced the issue (`needs-spec`, `needs-info`) is not a plan to build; a comment that
    looks like a plan but cannot be read counts, so it can never be skipped to reach another one.
    """
    found = []
    for c in comments:
        body, author = c.get("body"), (c.get("user") or {}).get("login", "")
        if not isinstance(body, str) or not body.startswith(PLAN_MARKER) or not config.is_factory_or_approver(author):
            continue
        recorded = planning.parse_recorded(body)
        if recorded is not None and (recorded["plan"].get("verdict") != "planned"):
            continue
        found.append((c, recorded))
    if not found:
        return "the issue has no plan from the factory or an approver", None
    if len(found) > 1:
        return "the issue has several plan comments, and Build needs exactly one: delete the old ones", None
    comment, recorded = found[0]
    if recorded is None:
        return "the plan comment cannot be read", None
    return None, (comment, recorded)


SETTLE_TRIES = 20


def eligibility(github, repo, number, config, wait=3.0, resume=False):
    """(why not or None, details). The issue must carry a valid, unchanged approval of one plan, and no pull request yet.

    `resume` is for the poster retrying a run whose own pull request is already open: that pull request is
    expected, and the issue may already carry `apiary:building` beside `apiary:plan-approved` if the labels
    were only half moved.
    """
    import time
    issue = github.request("GET", f"/repos/{repo}/issues/{number}")
    if "pull_request" in issue:
        return "it is a pull request", None
    if issue.get("state") != "open":
        return "it is closed", None
    lagging, settling = 0, 0
    while True:
        events, labels, prs, gate_changed = gatekeeper.read_issue(github, repo, number)
        if rules.history_matches(events, labels):
            # The gatekeeper takes the old `apiary:planned` off a few seconds after the owner approves, and
            # this run starts on the approval itself, so wait for that label to go (a live check hit this).
            if (rules.PREFIX + "planned" in labels and rules.PREFIX + "plan-approved" in labels
                    and settling < SETTLE_TRIES):
                settling += 1
                time.sleep(wait)
                continue
            break
        lagging += 1  # GitHub's label history can lag behind the labels for a moment
        if lagging >= 4:
            return "its label history has not caught up with its labels", None
        time.sleep(wait)
    result = rules.replay(events, prs, config, gate_changed)
    states = [l for l in labels if l.startswith(rules.PREFIX)]
    wanted = ("plan-approved", "building") if resume else ("plan-approved",)
    if result.state not in wanted or not states or not set(states) <= {rules.PREFIX + s for s in wanted}:
        return f"its state is {result.state or 'none'} with labels {', '.join(states) or 'none'}, not a valid apiary:plan-approved", None
    if not resume and any(p.closed is None for p in prs):
        return "a pull request already closes it", None
    approved_at = result.accepted_at.get("plan-approved")
    why, found = find_plan(read_comments(github, repo, number), config)
    if why:
        return why, None
    comment, recorded = found
    title, body, edited, renames, more = plan_reader.read_edits(github, repo, number)
    why = binding.plan_still_approved(
        recorded, recorded["plan"], title, body, approved_at, edited, renames, comment.get("created_at") or "",
        comment.get("updated_at") or "", more_title_changes=more, comment_by_trusted=True)
    if why:
        return f"{why}; plan again and approve the new plan", None
    try:
        plan = planning.validate(recorded["plan"])
    except proposal.ProposalError as error:
        return f"the recorded plan is not valid: {error}", None
    if plan.verdict != "planned":
        return "the plan is not a plan to build", None
    return None, {"title": title, "body": body, "labels": labels, "plan": plan, "tier": recorded["tier"],
                  "approved_at": approved_at}


def commands_from(text):
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def git(*args, cwd=None, check=True):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", *args], cwd=cwd,
                          capture_output=True, check=check, env=env)


def prepare(github, repo, number, switch="", prompt_file="", commands="", cwd=None, log=print):
    if switch.strip().lower() == "off":
        log("Build is switched off (APIARY_BUILD=off). Nothing to do.")
        return False, {}
    config = gatekeeper.load_config(github, repo)
    why, details = eligibility(github, repo, number, config)
    if why:
        log(f"Skipping issue #{number}: {why}.")
        return False, {}
    head = git("rev-parse", "HEAD", cwd=cwd).stdout.decode().strip()
    if git("status", "--porcelain", cwd=cwd).stdout.strip():
        raise GitHubError("the checkout has changes before the worker started; a setup step must leave it clean")
    prompt = build.build_prompt(details["title"], details["body"], details["plan"], commands_from(commands))
    with open(prompt_file, "w") as f:
        f.write(prompt)
    turns = build.turns_for(details["plan"].budget_turns)
    log(f"Issue #{number} will be built at {head[:12]} ({turns} turns at most, {len(prompt)} characters of prompt).")
    return True, {"started": triage_reader.now(), "issue_sha": binding.issue_digest(details["title"], details["body"]),
                  "base_sha": head, "max_turns": turns}


SAFE_CONFIG = "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n"


def sanitize_git(cwd=None):
    """Reset what the worker could have changed in git's own folder, so reading its work runs nothing of its making.

    The worker may have written .git/config (filters, fsmonitor, external diff drivers), hooks or attribute files
    with its file tools. A plain config and no hooks leave git nothing to run.
    """
    gitdir = os.path.join(cwd or ".", ".git")
    with open(os.path.join(gitdir, "config"), "w") as f:
        f.write(SAFE_CONFIG)
    for sub in ("hooks", os.path.join("info", "attributes")):
        target = os.path.join(gitdir, sub)
        if os.path.isdir(target):
            shutil.rmtree(target)
        elif os.path.exists(target):
            os.remove(target)


def make_patch(cwd=None):
    """The working tree's changes since HEAD as one patch (bytes), new files included, no renames or binary hunks."""
    sanitize_git(cwd)
    git("add", "--all", cwd=cwd)
    return git("diff", "--cached", "--binary", "--no-renames", "--no-ext-diff", "HEAD", cwd=cwd).stdout


def finish(path, started, cwd=None, log=print):
    """The job outputs: the worker's bounded result and the packed patch. An oversized patch is reported, not sent."""
    outputs = triage_reader.finish(path, started, log)
    patch, size = b"", 0
    try:
        patch = make_patch(cwd)
        size = len(patch)
        if size > build.MAX_PATCH or len(build.pack(patch)) > build.MAX_PACKED:
            log(f"The patch is {size} bytes, over the limit. It is not handed over.")
            patch = b""
    except (OSError, subprocess.CalledProcessError) as error:
        log(f"Could not collect the worker's changes: {error}")
        size = -1
    return {**outputs, "patch": build.pack(patch) if patch else "", "patch_bytes": size}


def main(argv=None, env=os.environ):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv == ["prepare"]:
            with open(env["GITHUB_EVENT_PATH"]) as f:
                number = json.load(f)["issue"]["number"]
            github = GitHub(env["GH_TOKEN"], env.get("GITHUB_API_URL") or "https://api.github.com")
            run, outputs = prepare(github, env["GITHUB_REPOSITORY"], number, env.get("APIARY_BUILD", ""),
                                   env.get("APIARY_PROMPT_FILE", ""), env.get("APIARY_COMMANDS", ""))
            triage_reader.write_outputs({"run": run, **outputs}, env)
            return 0
        if argv == ["finish"]:
            triage_reader.write_outputs(finish(env["APIARY_CLAUDE_OUT"], env.get("APIARY_STARTED", "")), env)
            return 0
        print("usage: build_reader.py prepare|finish")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"::error::Apiary build could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
