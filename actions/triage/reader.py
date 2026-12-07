"""Triage, job 1 (the reader): decide whether to run the agent, then collect what it said.

This job holds the Claude credential and can only read. It never posts to GitHub. The poster
(poster.py) runs as a separate job that has write access and no credential, and it trusts nothing
this job outputs. Standard library only.

  reader.py prepare   check the issue is eligible and write the prompt
  reader.py finish    pass the agent's JSON result on as a job output

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, GITHUB_OUTPUT, APIARY_PROMPT_FILE,
APIARY_CLAUDE_OUT, APIARY_TRIAGE ("off" disables).
"""
import base64
import json
import os
import secrets
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "gatekeeper"))
sys.path.insert(0, os.path.join(HERE, "..", "runrecord"))

import gatekeeper  # noqa: E402
import proposal  # noqa: E402
import runrecord  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError
MAX_RESULT = 60_000  # also well under the operating system limit on one environment variable
RESULT_KEYS = ("type", "subtype", "is_error", "terminal_reason", "result", "structured_output", "num_turns", "duration_ms",
               "total_cost_usd", "usage")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_tiers(github, repo):
    reply = github.request("GET", f"/repos/{repo}/contents/{gatekeeper.CONFIG_PATH}", allow=(404,))
    if reply is None:
        raise GitHubError(f"{gatekeeper.CONFIG_PATH} is missing from the default branch of {repo}")
    try:
        raw = json.loads(base64.b64decode(reply["content"]).decode())
        return proposal.parse_tiers(raw.get("tiers"))
    except (KeyError, ValueError, TypeError, AttributeError, proposal.ProposalError) as error:
        raise GitHubError(f"{gatekeeper.CONFIG_PATH}: {error}") from error


def eligible(issue, config):
    """Why this issue should not be triaged, or None if it should."""
    if "pull_request" in issue:
        return "it is a pull request"
    if issue.get("state") != "open":
        return "it is closed"
    names = [l["name"] for l in issue.get("labels", []) if isinstance(l, dict) and "name" in l]
    states = [n for n in names if n.startswith("apiary:")]
    if states != ["apiary:detected"]:
        return "its state is " + (", ".join(states) or "not set") + ", not just apiary:detected"
    author = (issue.get("user") or {}).get("login", "")
    if not config.is_factory_or_approver(author):
        return f"{author or 'its author'} is not an approver or the factory, and this worker spends the owner's subscription"
    return None


def prepare(github, repo, number, switch="", prompt_file="", log=print):
    """Returns (run, outputs). Writes the prompt to prompt_file when it should run."""
    if switch.strip().lower() == "off":
        log("Triage is switched off (APIARY_TRIAGE=off). Nothing to do.")
        return False, {}
    config = gatekeeper.load_config(github, repo)
    tiers = load_tiers(github, repo)
    issue = github.request("GET", f"/repos/{repo}/issues/{number}")
    why = eligible(issue, config)
    if why:
        log(f"Skipping issue #{number}: {why}.")
        return False, {}
    comments = [(a, b) for a, b in runrecord.read_comments(github, repo, number)
                if config.is_factory_or_approver(a) and not b.startswith("<!--")]
    prompt = proposal.build_prompt(issue.get("title") or "", issue.get("body") or "", comments, tiers)
    with open(prompt_file, "w") as f:
        f.write(prompt)
    log(f"Issue #{number} will be triaged ({len(prompt)} characters of prompt).")
    return True, {"started": now()}


def finish(path, started, log=print):
    """The job outputs for the agent's run: a small, bounded JSON result, even if the run failed."""
    try:
        with open(path) as f:
            text = f.read(MAX_RESULT + 1)
        if len(text) > MAX_RESULT:
            raise ValueError("the result is too large")
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("the result is not an object")
        result = {k: raw[k] for k in RESULT_KEYS if k in raw}
    except (OSError, ValueError, RecursionError) as error:
        log(f"The agent produced no usable result: {error}")
        result = {"is_error": True, "subtype": "no_output"}
    return {"result": json.dumps(result), "started": started or now(), "ended": now()}


def write_outputs(outputs, env=os.environ):
    """Append to $GITHUB_OUTPUT, using a random delimiter so no value can end its own block."""
    with open(env["GITHUB_OUTPUT"], "a") as f:
        for key, value in outputs.items():
            if isinstance(value, bool):
                value = "true" if value else "false"
            delimiter = "APIARY_" + secrets.token_hex(16)
            f.write(f"{key}<<{delimiter}\n{value}\n{delimiter}\n")


def main(argv=None, env=os.environ):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv == ["prepare"]:
            with open(env["GITHUB_EVENT_PATH"]) as f:
                number = json.load(f)["issue"]["number"]
            github = GitHub(env["GH_TOKEN"], env.get("GITHUB_API_URL") or "https://api.github.com")
            run, outputs = prepare(github, env["GITHUB_REPOSITORY"], number, env.get("APIARY_TRIAGE", ""),
                                   env.get("APIARY_PROMPT_FILE", ""))
            write_outputs({"run": run, **outputs}, env)
            return 0
        if argv == ["finish"]:
            write_outputs(finish(env["APIARY_CLAUDE_OUT"], env.get("APIARY_STARTED", "")), env)
            return 0
        print("usage: reader.py prepare|finish")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary triage could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
