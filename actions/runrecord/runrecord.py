"""Store one run record on its issue and write the issue's totals to the project board.

The issue comment is the receipt and the source of truth: totals are recomputed from the trusted
run record comments already on the issue, so there is no other store. The board is only a view,
so a board failure is a warning, while a missing receipt is an error. Standard library only.

Environment: GH_TOKEN, GITHUB_REPOSITORY, APIARY_RECORD (path to the record JSON), and optionally
APIARY_PROJECT_TOKEN (a token that can write the project board; the default Actions token cannot).
"""
import base64
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "gatekeeper"))

import gatekeeper  # noqa: E402
import record  # noqa: E402
import rules  # noqa: E402

GitHub, GitHubError = gatekeeper.GitHub, gatekeeper.GitHubError

ISSUE_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) { id } }
}
"""

PROJECT_QUERY = """
query($owner: String!, $number: Int!) {
  repositoryOwner(login: $owner) {
    ... on ProjectV2Owner {
      projectV2(number: $number) { id fields(first: 50) { nodes { ... on ProjectV2FieldCommon { id name dataType } } } }
    }
  }
}
"""

ADD_ITEM = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}
"""

SET_FIELD = """
mutation($project: ID!, $item: ID!, $field: ID!, $value: ProjectV2FieldValue!) {
  updateProjectV2ItemFieldValue(input: {projectId: $project, itemId: $item, fieldId: $field, value: $value}) {
    projectV2Item { id }
  }
}
"""

# Board field -> its type. These are the fields PLAN.md section 3 says runs write.
BOARD_FIELDS = {"Cost": "NUMBER", "Runs": "NUMBER", "Run link": "TEXT"}


def load_project(github, repo):
    """The board named in .apiary/hive.json on the default branch, or None if there is none."""
    reply = github.request("GET", f"/repos/{repo}/contents/{gatekeeper.CONFIG_PATH}", allow=(404,))
    if reply is None:
        return None
    try:
        project = json.loads(base64.b64decode(reply["content"]).decode()).get("project")
    except (KeyError, ValueError, TypeError, AttributeError) as error:
        raise GitHubError(f"{gatekeeper.CONFIG_PATH} is not valid: {error!r}") from error
    if project is None:
        return None
    number = project.get("number") if isinstance(project, dict) else None
    owner = project.get("owner") if isinstance(project, dict) else None
    if not isinstance(owner, str) or not owner or isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise GitHubError(f'{gatekeeper.CONFIG_PATH}: "project" must be {{"owner": "login", "number": 1}}')
    return {"owner": owner, "number": number}


def read_comments(github, repo, number):
    """Every comment on the issue as (author login, body)."""
    found, page = [], 1
    while True:
        batch = github.request("GET", f"/repos/{repo}/issues/{number}/comments?per_page=100&page={page}")
        found += [((c.get("user") or {}).get("login", ""), c.get("body") or "") for c in batch]
        if len(batch) < 100:
            return found
        page += 1


def trusted_records(comments, config, repo, number):
    """Records posted by an approver or the factory for this issue. Anyone else's are ignored."""
    found = []
    for author, body in comments:
        if not config.is_factory_or_approver(author):
            continue
        parsed = record.parse_comment(body)
        if parsed and parsed.hive.lower() == repo.lower() and parsed.issue == number:
            found.append(parsed)
    return found


def untrusted_records(comments, config, repo, number):
    """Valid-looking records for this issue from authors who are not trusted (so they are not counted)."""
    return [1 for author, body in comments
            if not config.is_factory_or_approver(author) and (p := record.parse_comment(body))
            and p.hive.lower() == repo.lower() and p.issue == number]


def update_board(github, project_github, project, repo, number, totals, log):
    """Write Cost, Runs and Run link for the issue. Returns whether the board was updated."""
    owner, name = repo.split("/", 1)
    try:
        issue_id = github.graphql(ISSUE_QUERY, {"owner": owner, "name": name, "number": number}
                                  )["repository"]["issue"]["id"]
        data = project_github.graphql(PROJECT_QUERY, {"owner": project["owner"], "number": project["number"]})
        board = (data.get("repositoryOwner") or {}).get("projectV2")
        if not board:
            raise GitHubError(f"project {project['owner']}/{project['number']} was not found or is not readable")
        fields = {f["name"]: f for f in board["fields"]["nodes"] if f and "name" in f}
        wanted = {"Runs": totals.runs, "Run link": totals.last_run_url}
        if totals.cost_usd is not None:
            wanted["Cost"] = totals.cost_usd
        for field_name, kind in BOARD_FIELDS.items():
            if field_name in wanted and (field_name not in fields or fields[field_name]["dataType"] != kind):
                raise GitHubError(f'the board needs a {kind.lower()} field named "{field_name}"')
        item = project_github.graphql(ADD_ITEM, {"project": board["id"], "content": issue_id}
                                      )["addProjectV2ItemById"]["item"]["id"]
        for field_name, value in wanted.items():
            payload = {"text": value} if BOARD_FIELDS[field_name] == "TEXT" else {"number": value}
            project_github.graphql(SET_FIELD, {"project": board["id"], "item": item,
                                               "field": fields[field_name]["id"], "value": payload})
    except (GitHubError, KeyError, TypeError, AttributeError) as error:
        log(f"::warning::The run record is saved, but the board was not updated: {error}")
        return False
    log("Board updated: " + ", ".join(f"{k} = {v}" for k, v in wanted.items()))
    return True


def run(github, project_github, repo, new, log=print, board=True):
    if new.hive.lower() != repo.lower():
        log(f"::error::This record is for {new.hive}, not {repo}.")
        return 2
    number = new.issue
    config = gatekeeper.load_config(github, repo)
    comments = read_comments(github, repo, number)
    existing = trusted_records(comments, config, repo, number)
    ignored = len(untrusted_records(comments, config, repo, number))
    if ignored:
        log(f"::warning::{ignored} run record comment(s) on issue #{number} were posted by someone who is not an "
            "approver or in \"automation\" in .apiary/hive.json, so they are ignored. Is the identity that posts "
            "run records (github-actions[bot]) listed there?")
    already = {r.key: r for r in existing}.get(new.key) == new  # the latest report of this run wins
    combined = record.merge(existing, new)
    issue_totals = record.totals(combined)
    if already:
        log(f"Issue #{number} already has this run record. Not posting it again.")
    else:
        github.request("POST", f"/repos/{repo}/issues/{number}/comments",
                       {"body": record.render(new, issue_totals)})
        log(f"Posted the run record on issue #{number}: {issue_totals.runs} run(s) so far.")
    if not board:
        log("The board is per issue, so it was not updated for this record.")
        return 0
    try:
        project = load_project(github, repo)
    except GitHubError as error:
        log(f"::warning::The run record is saved, but the board was not updated: {error}")
        return 0
    if project is None:
        log("No board is configured in .apiary/hive.json. The board was not updated.")
    elif project_github is None:
        log("::warning::The run record is saved, but the board was not updated: no project token was given.")
    else:
        update_board(github, project_github, project, repo, number, issue_totals, log)
    return 0


def main(env=os.environ):
    try:
        with open(env["APIARY_RECORD"]) as f:
            new = record.validate(json.load(f))
        api = env.get("GITHUB_API_URL") or "https://api.github.com"
        token = env.get("APIARY_PROJECT_TOKEN", "").strip()
        return run(GitHub(env["GH_TOKEN"], api), GitHub(token, api) if token else None,
                   env["GITHUB_REPOSITORY"], new)
    except record.RecordError as error:
        print(f"::error::Apiary run record is not valid: {error}")
        return 2
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary run record could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
