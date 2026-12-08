"""Plan, job 1 (the reader): decide whether to run the planning worker, then collect what it said.

Holds the Claude credential and can only read. Never posts to GitHub; plan_poster.py does that as
a separate job without the credential. Standard library only.

  plan_reader.py prepare   check the issue is eligible, write the prompt, output the issue's digest
  plan_reader.py finish    pass the worker's JSON result on as a job output

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, GITHUB_OUTPUT, APIARY_PROMPT_FILE,
APIARY_CLAUDE_OUT, APIARY_PLAN ("off" disables).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import binding  # noqa: E402
import gatekeeper  # noqa: E402
import plan  # noqa: E402
import reader as triage_reader  # noqa: E402  (shared: tier rules, outputs, result trimming)
import rules  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError

EDIT_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      title body lastEditedAt
      timelineItems(first: 100, itemTypes: [RENAMED_TITLE_EVENT]) {
        pageInfo { hasNextPage }
        nodes { ... on RenamedTitleEvent { createdAt } }
      }
    }
  }
}
"""


def read_edits(github, repo, number):
    """The issue's words and when they last changed: (title, body, last_edited_at, title_changes, more)."""
    owner, name = repo.split("/", 1)
    issue = github.graphql(EDIT_QUERY, {"owner": owner, "name": name, "number": number})["repository"]["issue"]
    items = issue["timelineItems"]
    return (issue["title"] or "", issue["body"] or "", issue.get("lastEditedAt"),
            [n["createdAt"] for n in items["nodes"] if n], bool(items["pageInfo"]["hasNextPage"]))


def eligibility(github, repo, number, config, wait=3.0):
    """(why not or None, details). The issue must be validly `apiary:ready`, open, and unedited since."""
    issue = github.request("GET", f"/repos/{repo}/issues/{number}")
    if "pull_request" in issue:
        return "it is a pull request", None
    if issue.get("state") != "open":
        return "it is closed", None
    for attempt in range(4):  # GitHub's label history can lag behind the labels for a moment
        events, labels, prs, gate_changed = gatekeeper.read_issue(github, repo, number)
        if rules.history_matches(events, labels):
            break
        time.sleep(wait)
    else:
        return "its label history has not caught up with its labels", None
    result = rules.replay(events, prs, config, gate_changed)
    states = [l for l in labels if l.startswith(rules.PREFIX)]
    if result.state != "ready" or states != ["apiary:ready"]:
        return f"its state is {result.state or 'none'} with labels {', '.join(states) or 'none'}, not a valid apiary:ready", None
    approved_at = result.accepted_at.get("ready")
    title, body, edited, renames, more = read_edits(github, repo, number)
    why = binding.unchanged_since(approved_at, edited, renames, more)
    if why:
        return f"{why}; remove and re-apply apiary:ready to approve the text as it is now", None
    return None, {"title": title, "body": body, "labels": labels, "approved_at": approved_at}


def prepare(github, repo, number, switch="", prompt_file="", log=print):
    if switch.strip().lower() == "off":
        log("Planning is switched off (APIARY_PLAN=off). Nothing to do.")
        return False, {}
    config = gatekeeper.load_config(github, repo)
    tiers = triage_reader.load_tiers(github, repo)
    why, details = eligibility(github, repo, number, config)
    if why:
        log(f"Skipping issue #{number}: {why}.")
        return False, {}
    comments = runrecord.read_comments(github, repo, number)
    trusted = [(a, b) for a, b in comments if config.is_factory_or_approver(a)]
    triage = next((b for a, b in reversed(trusted) if b.startswith("<!-- apiary-triage")), "")
    people = [(a, b) for a, b in trusted if not b.startswith("<!--")]
    prompt = plan.build_prompt(details["title"], details["body"], triage.split("\n", 1)[-1], people, tiers)
    with open(prompt_file, "w") as f:
        f.write(prompt)
    log(f"Issue #{number} will be planned ({len(prompt)} characters of prompt).")
    return True, {"started": triage_reader.now(), "issue_sha": binding.issue_digest(details["title"], details["body"])}


def main(argv=None, env=os.environ):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv == ["prepare"]:
            with open(env["GITHUB_EVENT_PATH"]) as f:
                number = json.load(f)["issue"]["number"]
            github = GitHub(env["GH_TOKEN"], env.get("GITHUB_API_URL") or "https://api.github.com")
            run, outputs = prepare(github, env["GITHUB_REPOSITORY"], number, env.get("APIARY_PLAN", ""),
                                   env.get("APIARY_PROMPT_FILE", ""))
            triage_reader.write_outputs({"run": run, **outputs}, env)
            return 0
        if argv == ["finish"]:
            triage_reader.write_outputs(triage_reader.finish(env["APIARY_CLAUDE_OUT"], env.get("APIARY_STARTED", "")), env)
            return 0
        print("usage: plan_reader.py prepare|finish")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary plan could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
