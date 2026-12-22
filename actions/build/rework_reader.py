"""Rework, job 1: decide whether an approver's comment may send a pull request back to Build (PLAN.md 10.9).

  rework_reader.py check     before anything is checked out or installed: may this run at all?
  rework_reader.py prepare   in a checkout of the pull request's head: check again, write the prompt

The workflow runs `check` first because its setup steps execute files from the branch. The worker's answer
and patch are then collected by build_reader.py, as for a first build. Standard library only.

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, GITHUB_OUTPUT, APIARY_PROMPT_FILE,
APIARY_COMMANDS, APIARY_BUILD ("off" disables).
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage", "plan"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import binding  # noqa: E402
import build  # noqa: E402
import build_reader  # noqa: E402
import gatekeeper  # noqa: E402
import proposal  # noqa: E402
import reader as triage_reader  # noqa: E402
import rework  # noqa: E402
import rules  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError
MAX_COMPARED = 300   # GitHub lists no more changed files than this in a comparison


def review_comments(github, repo, pull):
    comments, page = [], 1
    while True:
        batch = github.request("GET", f"/repos/{repo}/pulls/{pull}/comments?per_page=100&page={page}")
        comments += [c for c in batch if isinstance(c, dict)]
        if len(batch) < 100:
            return comments
        page += 1


def changed_paths(github, repo, base, head):
    """(why not or None, every path the branch changes), old names of renames included."""
    files = github.request("GET", f"/repos/{repo}/compare/{base}...{head}").get("files")
    if not isinstance(files, list) or len(files) >= MAX_COMPARED:
        return "the branch changes too many files to check", []
    return None, [f[k] for f in files for k in ("filename", "previous_filename") if f.get(k)]


def eligibility(github, repo, pull_number, comment_id, config, pushed=False, wait=3.0):
    """(why not or None, details). Everything fails closed.

    `pushed` is for the poster retrying a run that already pushed: the labels may be half moved, and the
    command may already be recorded as carried out.
    """
    command = github.request("GET", f"/repos/{repo}/issues/comments/{int(comment_id)}")
    if not str(command.get("issue_url", "")).endswith(f"/issues/{int(pull_number)}"):
        return "the command is not a comment on this pull request", None
    why = rework.command_problem(command, config)
    if why:
        return why, None
    try:
        parsed = rework.parse_command(command.get("body"))
    except proposal.ProposalError as error:
        return f"the command cannot be read: {error}", None
    if parsed is None:
        return "the comment is not a rework command", None
    extra, feedback = parsed
    pull = github.request("GET", f"/repos/{repo}/pulls/{int(pull_number)}")
    why = rework.pull_request_problem(pull, repo, config)
    if why:
        return why, None
    number = rework.issue_number(pull["head"]["ref"])
    issue = github.request("GET", f"/repos/{repo}/issues/{number}")
    if "pull_request" in issue or issue.get("state") != "open":
        return f"issue #{number} is not an open issue", None
    seen = gatekeeper.read_settled(github, repo, number, gate=None, wait=wait)
    if seen is None:
        return "the issue's label history has not caught up with its labels", None
    events, labels, prs, gate_changed = seen
    result = rules.replay(events, prs, config, gate_changed)
    states = [l for l in labels if l.startswith(rules.PREFIX)]
    if pushed:
        ok = set(states) <= {rules.PREFIX + s for s in rework.STATES + ("building",)}
        why = None if ok else "the issue has moved on since the push"
    else:
        why = rework.state_problem(result.state)
        if not why and states != [rules.PREFIX + result.state]:
            why = f"its labels ({', '.join(states) or 'none'}) do not match its state"
    if why:
        return why, None
    talk = build_reader.read_comments(github, repo, pull_number)
    if not pushed:
        why = rework.limit_problem(talk, int(comment_id), config)
        if why:
            return why, None
    head = pull["head"]["sha"]
    message = github.request("GET", f"/repos/{repo}/commits/{head}").get("commit", {}).get("message", "")
    if not pushed and rework.already_pushed(message, int(comment_id)):
        return "this command's commit is already on the branch; check the labels and draft state by hand", None
    why, details = build_reader.approved_plan(github, repo, number, config, result.accepted_at.get("plan-approved"))
    if why:
        return why, None
    why, changed = changed_paths(github, repo, pull["base"]["ref"], head)
    why = why or rework.dependency_problem(changed)
    if why:
        return why, None
    since = rework.notes_since(talk, pull.get("created_at") or "", int(comment_id), config)
    notes = rework.review_notes(review_comments(github, repo, pull_number), since, command["created_at"], config)
    if not feedback and not notes:
        return "the command has no feedback: say what to change", None
    return None, {**details, "number": number, "extra": extra, "feedback": feedback, "notes": notes, "head": head,
                  "branch": pull["head"]["ref"], "state": result.state, "draft": bool(pull.get("draft")),
                  "node_id": pull.get("node_id")}


def check(github, repo, pull_number, comment_id, switch="", log=print):
    """Outputs for the workflow: whether to go on, the commit to check out, and why not."""
    if switch.strip().lower() == "off":
        log("Build is switched off (APIARY_BUILD=off). Nothing to do.")
        return {"run": False}
    config = gatekeeper.load_config(github, repo)
    why, details = eligibility(github, repo, pull_number, comment_id, config)
    if why:
        log(f"Not reworking #{pull_number}: {why}.")
        return {"run": False, "refusal": why}
    return {"run": True, "head_sha": details["head"]}


def prepare(github, repo, pull_number, comment_id, switch="", prompt_file="", commands="", cwd=None, log=print):
    if switch.strip().lower() == "off":
        return False, {}
    config = gatekeeper.load_config(github, repo)
    why, details = eligibility(github, repo, pull_number, comment_id, config)
    if why:
        log(f"Not reworking #{pull_number}: {why}.")
        return False, {}
    head = build_reader.git("rev-parse", "HEAD", cwd=cwd).stdout.decode().strip()
    if head != details["head"]:
        raise GitHubError("the checkout is not the pull request's head")
    if build_reader.git("status", "--porcelain", cwd=cwd).stdout.strip():
        raise GitHubError("the checkout has changes before the worker started; a setup step must leave it clean")
    prompt = rework.prompt(details["title"], details["body"], details["plan"], build_reader.commands_from(commands),
                           details["extra"], details["feedback"], details["notes"])
    with open(prompt_file, "w") as f:
        f.write(prompt)
    turns = build.turns_for(details["plan"].budget_turns)
    log(f"Pull request #{pull_number} will be reworked from {head[:12]} ({turns} turns at most).")
    return True, {"started": triage_reader.now(), "issue_sha": binding.issue_digest(details["title"], details["body"]),
                  "base_sha": head, "max_turns": turns}


def main(argv=None, env=os.environ):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv not in (["check"], ["prepare"]):
            print("usage: rework_reader.py check|prepare")
            return 2
        with open(env["GITHUB_EVENT_PATH"]) as f:
            event = json.load(f)
        pull, comment = event["issue"]["number"], event["comment"]["id"]
        github = GitHub(env["GH_TOKEN"], env.get("GITHUB_API_URL") or "https://api.github.com")
        if argv == ["check"]:
            outputs = check(github, env["GITHUB_REPOSITORY"], pull, comment, env.get("APIARY_BUILD", ""))
        else:
            run, more = prepare(github, env["GITHUB_REPOSITORY"], pull, comment, env.get("APIARY_BUILD", ""),
                                env.get("APIARY_PROMPT_FILE", ""), env.get("APIARY_COMMANDS", ""))
            outputs = {"run": run, **more}
        triage_reader.write_outputs(outputs, env)
        return 0
    except (GitHubError, KeyError, TypeError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"::error::Apiary rework could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
