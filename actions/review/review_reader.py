"""Review, job 1 (the reader): decide whether to review a pull request, then collect what the worker said.

Holds the Claude credential and can only read. Never posts to GitHub; review_poster.py does that as a
separate job without the credential. The pull request is never checked out: its diff arrives through the
API and goes into the prompt as untrusted data (D26). Standard library only.

  review_reader.py prepare   check the pull request is eligible, write the prompt, output the commit reviewed
  review_reader.py finish    pass the worker's JSON result on as a job output

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, GITHUB_OUTPUT, APIARY_PROMPT_FILE,
APIARY_CLAUDE_OUT, APIARY_REVIEW ("off" disables).
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sibling in ("gatekeeper", "runrecord", "triage", "plan"):
    sys.path.insert(0, os.path.join(HERE, "..", sibling))

import gatekeeper  # noqa: E402
import review  # noqa: E402
import reader as triage_reader  # noqa: E402  (shared: tier rules, outputs, result trimming)
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError
FILE_PAGES = 3  # 300 files; more than that is said to be cut off
_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b", re.I)


def eligibility(github, repo, number, config):
    """(why not or None, the pull request). Open, not a draft, from this repository, by an approver or the factory."""
    pr = github.request("GET", f"/repos/{repo}/pulls/{number}")
    if pr.get("state") != "open" or pr.get("merged"):
        return "it is not open", None
    if pr.get("draft"):
        return "it is a draft", None
    head = pr.get("head") or {}
    if ((head.get("repo") or {}).get("full_name") or "").lower() != repo.lower():
        return "it comes from another repository", None
    base = pr.get("base") or {}
    if not base.get("ref") or base["ref"] != (base.get("repo") or {}).get("default_branch"):
        return "it does not target the default branch", None
    author = (pr.get("user") or {}).get("login", "")
    if not config.is_factory_or_approver(author):
        return f"{author or 'its author'} is not an approver or the factory", None
    if not isinstance(head.get("sha"), str) or not head["sha"]:
        return "it has no head commit", None
    return None, pr


def read_files(github, repo, number):
    """(changed files with patches, whether there were more than we read)."""
    files = []
    for page in range(1, FILE_PAGES + 1):
        batch = github.request("GET", f"/repos/{repo}/pulls/{number}/files?per_page=100&page={page}")
        files += [f for f in batch if isinstance(f, dict) and isinstance(f.get("filename"), str)]
        if len(batch) < 100:
            return files, False
    return files, True


def plan_text(github, repo, body, config):
    """The visible text of the plan comment on an issue the pull request says it closes, or ''."""
    for number in dict.fromkeys(int(n) for n in _CLOSES.findall(body or "")):
        comments = runrecord.read_comments(github, repo, number)
        plans = [b for a, b in comments if config.is_factory_or_approver(a) and b.startswith("<!-- apiary-plan run=")]
        if plans:
            return plans[-1].split("<!-- apiary-plan-data", 1)[0].split("\n", 1)[-1].strip()
    return ""


def prepare(github, repo, number, switch="", prompt_file="", log=print):
    if switch.strip().lower() == "off":
        log("Review is switched off (APIARY_REVIEW=off). Nothing to do.")
        return False, {}
    config = gatekeeper.load_config(github, repo)
    tiers = triage_reader.load_tiers(github, repo)
    why, pr = eligibility(github, repo, number, config)
    if why:
        log(f"Skipping pull request #{number}: {why}.")
        return False, {}
    files, more = read_files(github, repo, number)
    diff, cut = review.diff_text(files, more)
    prompt = review.build_prompt(pr.get("title"), pr.get("body"), plan_text(github, repo, pr.get("body"), config), diff,
                                 cut, [f["filename"] for f in files], tiers)
    with open(prompt_file, "w") as f:
        f.write(prompt)
    log(f"Pull request #{number} at {pr['head']['sha'][:12]} will be reviewed ({len(prompt)} characters of prompt"
        + ("; the diff is cut off" if cut else "") + ").")
    return True, {"started": triage_reader.now(), "head_sha": pr["head"]["sha"]}


def main(argv=None, env=os.environ):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv == ["prepare"]:
            with open(env["GITHUB_EVENT_PATH"]) as f:
                number = json.load(f)["pull_request"]["number"]
            github = GitHub(env["GH_TOKEN"], env.get("GITHUB_API_URL") or "https://api.github.com")
            run, outputs = prepare(github, env["GITHUB_REPOSITORY"], number, env.get("APIARY_REVIEW", ""),
                                   env.get("APIARY_PROMPT_FILE", ""))
            triage_reader.write_outputs({"run": run, **outputs}, env)
            return 0
        if argv == ["finish"]:
            triage_reader.write_outputs(triage_reader.finish(env["APIARY_CLAUDE_OUT"], env.get("APIARY_STARTED", "")), env)
            return 0
        print("usage: review_reader.py prepare|finish")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary review could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
