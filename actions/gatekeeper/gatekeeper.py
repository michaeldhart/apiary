"""Apply the gatekeeper rules to the issue that triggered the workflow.

Reads the issue's labels, label history and closing pull requests, replays them with rules.py,
then adds and removes state labels and comments. Standard library only. Issue text is never
read, so nothing an issue author writes can reach this program.

Environment: GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_PATH, APIARY_GATEKEEPER ("off" disables).
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import rules

CONFIG_PATH = ".apiary/hive.json"

QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    ready: label(name: "apiary:ready") { updatedAt }
    approved: label(name: "apiary:plan-approved") { updatedAt }
    issue(number: $number) {
      createdAt
      author { __typename login }
      labels(first: 100) { nodes { name } }
      timelineItems(first: 100, after: $after, itemTypes: [LABELED_EVENT, UNLABELED_EVENT]) {
        pageInfo { hasNextPage endCursor }
        nodes {
          __typename
          ... on LabeledEvent { createdAt actor { __typename login } label { name } }
          ... on UnlabeledEvent { createdAt actor { __typename login } label { name } }
        }
      }
    }
  }
}
"""

PR_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      closedByPullRequestsReferences(first: 50, after: $after, includeClosedPrs: true) {
        pageInfo { hasNextPage endCursor }
        nodes { createdAt closedAt mergedAt isCrossRepository repository { nameWithOwner } }
      }
    }
  }
}
"""


class GitHubError(Exception):
    pass


class GitHub:
    def __init__(self, token, api="https://api.github.com"):
        self.token = token
        self.api = api.rstrip("/")

    def request(self, method, path, body=None, allow=()):
        """Return the decoded response, or None for a status listed in `allow`."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.api + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "apiary-gatekeeper",
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                text = response.read().decode()
                return json.loads(text) if text else {}
        except urllib.error.HTTPError as error:
            if error.code in allow:
                return None
            raise GitHubError(f"{method} {path} returned {error.code}") from error
        except urllib.error.URLError as error:
            raise GitHubError(f"{method} {path} failed: {error.reason}") from error

    def graphql(self, query, variables):
        reply = self.request("POST", "/graphql", {"query": query, "variables": variables})
        if reply.get("errors"):
            raise GitHubError("GraphQL: " + "; ".join(e.get("message", "?") for e in reply["errors"]))
        return reply["data"]


def load_config(github, repo):
    """Read .apiary/hive.json from the default branch, so a pull request cannot change it."""
    reply = github.request("GET", f"/repos/{repo}/contents/{CONFIG_PATH}", allow=(404,))
    if reply is None:
        raise GitHubError(f"{CONFIG_PATH} is missing from the default branch of {repo}")
    try:
        raw = json.loads(base64.b64decode(reply["content"]).decode())
        approvers, automation = raw["approvers"], raw.get("automation", [])
    except (KeyError, ValueError, TypeError) as error:
        raise GitHubError(f"{CONFIG_PATH} is not valid: {error!r}") from error
    for key, value in (("approvers", approvers), ("automation", automation)):
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise GitHubError(f"{CONFIG_PATH}: \"{key}\" must be a list of logins")
    if not approvers:
        raise GitHubError(f"{CONFIG_PATH}: \"approvers\" must not be empty")
    return rules.Config(approvers=approvers, automation=automation)


def read_pull_requests(github, repo, number):
    """Pull requests that close the issue AND come from a branch of the hive itself.

    A pull request from a fork, or in another repository, can be opened by anyone, so it is
    never evidence.
    """
    owner, name = repo.split("/", 1)
    prs, after = [], None
    while True:
        data = github.graphql(PR_QUERY, {"owner": owner, "name": name, "number": number, "after": after})
        page = data["repository"]["issue"]["closedByPullRequestsReferences"]
        for p in page["nodes"]:
            if p["repository"]["nameWithOwner"].lower() == repo.lower() and not p["isCrossRepository"]:
                prs.append(rules.PullRequest(p["createdAt"], p["closedAt"], p["mergedAt"]))
        if not page["pageInfo"]["hasNextPage"]:
            return prs
        after = page["pageInfo"]["endCursor"]


COMPLETED_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) { state stateReason }
  }
}
"""


def read_completed(github, repo, number):
    """Whether the issue is closed as completed, which is how a merged pull request closes it."""
    owner, name = repo.split("/", 1)
    data = github.graphql(COMPLETED_QUERY, {"owner": owner, "name": name, "number": number})
    issue = data["repository"]["issue"]
    return issue["state"] == "CLOSED" and issue["stateReason"] == "COMPLETED"


def actor_login(actor):
    """The login as REST writes it. GraphQL leaves "[bot]" off a bot's, which could then pass for a person's."""
    actor = actor or {}
    name = actor.get("login", "")
    return name + "[bot]" if name and actor.get("__typename") == "Bot" else name


def read_issue(github, repo, number):
    owner, name = repo.split("/", 1)
    events, after = [], None
    while True:
        data = github.graphql(QUERY, {"owner": owner, "name": name, "number": number, "after": after})
        issue = data["repository"]["issue"]
        page = issue["timelineItems"]
        for node in page["nodes"]:
            label = node["label"]["name"]
            if label.startswith(rules.PREFIX):
                actor = actor_login(node.get("actor"))
                events.append(rules.Event(node["createdAt"], node["__typename"] == "LabeledEvent",
                                          label[len(rules.PREFIX):], actor))
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    labels = [n["name"] for n in issue["labels"]["nodes"]]
    repository = data["repository"]
    gate_changed = {state: (repository.get(alias) or {}).get("updatedAt")
                    for state, alias in (("ready", "ready"), ("plan-approved", "approved"))}
    prs = read_pull_requests(github, repo, number)
    author = actor_login(issue.get("author"))
    events = rules.with_creation_label(events, labels, issue["createdAt"], author)
    return events, labels, prs, gate_changed


SETTLE_TRIES = 20


def read_settled(github, repo, number, gate=None, wait=3.0):
    """read_issue once it can be judged, or None if the label history never caught up with the labels.

    A worker starts on the gate label itself, and the gatekeeper takes the previous state label off a
    few seconds later. So while `gate` sits beside another state label, wait for that one to go.
    """
    lagging, settling = 0, 0
    while True:
        seen = read_issue(github, repo, number)
        events, labels = seen[0], seen[1]
        if rules.history_matches(events, labels):
            states = [l for l in labels if l.startswith(rules.PREFIX)]
            if gate and rules.PREFIX + gate in states and len(states) > 1 and settling < SETTLE_TRIES:
                settling += 1
                time.sleep(wait)
                continue
            return seen
        lagging += 1
        if lagging >= 4:
            return None
        time.sleep(wait)


def removal_note(event, result, events, config):
    """A comment, if the event is an approver removing a gate too late to withdraw it."""
    if not event or event.get("action") != "unlabeled":
        return None
    name = (event.get("label") or {}).get("name", "")
    if not name.startswith(rules.PREFIX):
        return None
    state = name[len(rules.PREFIX):]
    sender = (event.get("sender") or {}).get("login", "")
    if rules.ineffective_withdrawal(result, events, state, sender, config):
        return rules.withdrawal_note(state, result.state)
    return None


def finish(github, repo, number, result, prs, attempts, wait, log):
    """Move an issue that a merged pull request closed to `merged`; see rules.finish_if_merged."""
    if result.state not in rules.ALLOWED_FROM["merged"]:
        return result
    completed = read_completed(github, repo, number)
    for attempt in range(1, attempts):
        if not rules.awaiting_merge_record(result, completed, prs):
            break
        log(f"The issue is closed but no merged pull request shows yet (attempt {attempt} of {attempts - 1}).")
        time.sleep(wait)
        prs = read_pull_requests(github, repo, number)
    return rules.finish_if_merged(result, completed, prs)


def run(github, repo, number, switch="", event=None, attempts=4, wait=3.0, log=print):
    if switch.strip().lower() == "off":
        log("Gatekeeper is switched off (APIARY_GATEKEEPER=off). Nothing changed.")
        return 0
    config = load_config(github, repo)

    for attempt in range(1, attempts + 1):
        events, labels, prs, gate_changed = read_issue(github, repo, number)
        if rules.history_matches(events, labels):
            break
        log(f"Label history has not caught up with the labels (attempt {attempt} of {attempts}).")
        if attempt < attempts:
            time.sleep(wait)
    else:
        unexplained = ", ".join(rules.unexplained(events, labels))
        log(f"::error::The label history does not explain: {unexplained}. Nothing changed. If this stays, remove "
            "a named label the issue has. For one it lacks, apply it and remove it again, but note that applying "
            f"{' or '.join(rules.PREFIX + s for s in rules.HUMAN_ONLY)} is an approval and starts a worker.")
        return 1

    result = rules.replay(events, prs, config, gate_changed)
    voided = rules.voided_by_gate_change(result, events, prs, config)
    if voided:
        log(f"::error::Apiary gatekeeper changed nothing on issue #{number}: {voided}")
        return 1
    result = finish(github, repo, number, result, prs, attempts, wait, log)
    note = removal_note(event, result, events, config)
    changes = rules.changes_for(result, labels)
    log(f"Issue #{number}: state is {result.state or 'none'}.")
    if note:
        github.request("POST", f"/repos/{repo}/issues/{number}/comments", {"body": note})
        log("Commented: removing that label did not withdraw the approval.")
    if not changes.add and not changes.remove:
        log("Labels already match. Nothing changed.")
        return 0

    base = f"/repos/{repo}/issues/{number}"
    if changes.add:
        github.request("POST", f"{base}/labels", {"labels": list(changes.add)})
        log("Added: " + ", ".join(changes.add))
    for label in changes.remove:
        # 404: someone else removed it first, which is the outcome we wanted.
        github.request("DELETE", f"{base}/labels/{urllib.parse.quote(label, safe='')}", allow=(404,))
        log("Removed: " + label)
    if changes.comment:
        github.request("POST", f"{base}/comments", {"body": changes.comment})
        log("Commented with the reason.")
    return 0


def main(env=os.environ):
    try:
        with open(env["GITHUB_EVENT_PATH"]) as f:
            event = json.load(f)
        number = event["issue"]["number"]
        github = GitHub(env["GH_TOKEN"], env.get("GITHUB_API_URL") or "https://api.github.com")
        return run(github, env["GITHUB_REPOSITORY"], number, env.get("APIARY_GATEKEEPER", ""), event)
    except (GitHubError, KeyError, TypeError, OSError, ValueError) as error:
        print(f"::error::Apiary gatekeeper could not run: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
