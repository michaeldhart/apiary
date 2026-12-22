"""Apiary rework: who may send a pull request back to Build, and what that run may change.

Pure functions only: no GitHub calls, no git, no clock. Nothing calls these yet; the reader and
poster come next. See PLAN.md section 10.9.
"""
import dataclasses
import re
from typing import List, Optional, Sequence, Tuple

import build
import proposal

COMMAND = "/apiary rework"
LIMIT = 3               # reworks that pushed something, per pull request
MAX_EXTRA = 5           # files an approver may add in one command
MAX_NOTES = 20          # review comments passed to the worker
NOTE_CLIP, FEEDBACK_CLIP = 1000, 4000
STATES = ("verifying", "awaiting-approval")
_BRANCH = re.compile(r"apiary/issue-(\d+)-run-\d+")
_MARKER = re.compile(r"<!-- apiary-rework command=(\d+) ")
_DEPENDENCY = re.compile(
    r"gemfile(\.lock)?|gems\.(rb|locked)|.*\.gemspec|makefile"
    r"|package(-lock)?\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|\.pnpmfile\.cjs"
    r"|requirements[^/]*\.txt|pyproject\.toml|setup\.(py|cfg)|poetry\.lock|uv\.lock|pipfile(\.lock)?"
    r"|go\.(mod|sum)|cargo\.(toml|lock)|composer\.(json|lock)", re.IGNORECASE)
# Not dependency lists, but they change what setup installs or what the worker's tool loads.
_LOADED = re.compile(r"(.*/)?(\.npmrc|\.yarnrc(\.yml)?|\.mcp\.json|claude\.local\.md|\.(ruby|node|python)-version|\.nvmrc"
                     r"|\.tool-versions)|(.*/)?\.(bundle|yarn)/.*", re.IGNORECASE)


# ---------------------------------------------------------------- the command

def parse_command(body: str) -> Optional[Tuple[Tuple[str, ...], str]]:
    """(extra files, feedback) for a rework command, or None if the comment is not one.

    The command starts the first line. `+path` words count only directly after it, so a "+1" in the
    feedback is just text. A bad path raises: a half-understood command is not carried out.
    """
    first, _, rest = (body or "").replace("\r\n", "\n").partition("\n")
    first = first.rstrip()
    if first != COMMAND and not first.startswith(COMMAND + " "):
        return None
    words = first[len(COMMAND):].split()
    extra = []
    while words and words[0].startswith("+"):
        extra.append(proposal._path(words.pop(0)[1:]))
    if len(extra) > MAX_EXTRA:
        raise build.BuildError(f"a rework command may add at most {MAX_EXTRA} files")
    return tuple(dict.fromkeys(extra)), "\n".join([" ".join(words), rest]).strip()


# ---------------------------------------------------------------- may it run?

def command_problem(comment: dict, config) -> Optional[str]:
    """Why this comment may not start a rework, or None."""
    if not config.is_approver((comment.get("user") or {}).get("login", "")):
        return "only an approver can ask for a rework"
    created = comment.get("created_at") or ""
    if not created or created != (comment.get("updated_at") or ""):
        return "the command was edited after it was posted; post it again"
    return None


def issue_number(branch: str) -> Optional[int]:
    match = _BRANCH.fullmatch(branch or "")
    return int(match.group(1)) if match else None


def pull_request_problem(pull: dict, repo: str, config) -> Optional[str]:
    """Why this pull request cannot be reworked: it must be an open one the factory opened from this repository."""
    head, base = pull.get("head") or {}, pull.get("base") or {}
    if pull.get("state") != "open":
        return "the pull request is not open"
    home = (head.get("repo") or {}).get("full_name", "")
    if home.lower() != repo.lower():
        return "the pull request comes from another repository"
    if base.get("ref") != (base.get("repo") or {}).get("default_branch"):
        return "the pull request does not target the default branch"
    author = ((pull.get("user") or {}).get("login") or "").lower()
    if author not in {a.lower() for a in config.automation} or issue_number(head.get("ref")) is None:
        return "the factory did not open this pull request"
    return None


def state_problem(state: Optional[str]) -> Optional[str]:
    if state not in STATES:
        return f"the issue is {'apiary:' + state if state else 'in no state'}, not " + " or ".join("apiary:" + s for s in STATES)
    return None


def marker(command_id: int, run_url: str) -> str:
    """Starts the factory's comment for a rework that pushed something."""
    return f"<!-- apiary-rework command={int(command_id)} run={run_url} -->"


def done_commands(comments: Sequence[dict], config) -> set:
    """The command comments already carried out. Only the factory's own comments are believed."""
    automation = {a.lower() for a in config.automation}
    found = set()
    for c in comments:
        match = _MARKER.match(c.get("body") or "")
        if match and ((c.get("user") or {}).get("login") or "").lower() in automation:
            found.add(int(match.group(1)))
    return found


COMMAND_TRAILER = "Apiary-Rework-Command: "


def already_pushed(message: str, command_id: int) -> bool:
    """Whether a commit message says it carried out this command, even if the factory's comment never got posted."""
    return COMMAND_TRAILER + str(int(command_id)) in (message or "").splitlines()


def notes_since(comments: Sequence[dict], opened: str, command_id: int, config) -> str:
    """When the last command that was carried out was posted: line comments after that are still unread.

    This command is left out, so a retry after its own push sees the same notes.
    """
    done = done_commands(comments, config) - {command_id}
    return max([opened] + [c.get("created_at") or "" for c in comments if c.get("id") in done])


def limit_problem(comments: Sequence[dict], command_id: int, config) -> Optional[str]:
    done = done_commands(comments, config)
    if command_id in done:
        return "this command was already carried out"
    if len(done) >= LIMIT:
        return f"this pull request has had {LIMIT} reworks; take it over by hand or plan again"
    return None


def dependency_problem(changed: Sequence[str]) -> Optional[str]:
    """`changed` is every path the branch changes against the default branch. The job runs setup from the branch."""
    hit = [p for p in changed if _DEPENDENCY.fullmatch(p.rsplit("/", 1)[-1]) or _LOADED.fullmatch(p) or proposal.protected(p)]
    if hit:
        return ("the branch changes dependency or configuration files, which the rework job would install or load: "
                + ", ".join(f"`{p}`" for p in hit[:5]))
    return None


# ---------------------------------------------------------------- what the worker gets, and may change

def review_notes(comments: Sequence[dict], since: str, command_at: str, config) -> List[Tuple[str, int, str]]:
    """(path, line, text) for approvers' review comments made after `since` and unchanged since the command."""
    notes = []
    for c in comments:
        if not config.is_approver((c.get("user") or {}).get("login", "")):
            continue
        created, updated = c.get("created_at") or "", c.get("updated_at") or ""
        if not (since < created <= command_at and updated and updated <= command_at):
            continue
        notes.append((c.get("path") or "", c.get("line") or c.get("original_line") or 0,
                      build._clip(c.get("body"), NOTE_CLIP)))
    return notes[-MAX_NOTES:]


def widened(plan, extra: Sequence[str]):
    """The approved plan with the approver's extra files added. Gate, R3 and tier rules still apply to them."""
    have = {p for p, _ in plan.files}
    more = tuple((p, "added by the approver for this rework") for p in extra if p not in have)
    return dataclasses.replace(plan, files=plan.files + more)


def prompt(title, body, plan, commands: Sequence[str], extra: Sequence[str], feedback: str,
           notes: Sequence[Tuple[str, int, str]]) -> str:
    """The build prompt for the widened plan, with the approver's feedback after the plan."""
    if not feedback and not notes:
        raise build.BuildError("the rework command has no feedback: say what to change")
    lines = ["", "THIS IS A REWORK. The checkout already holds an earlier attempt at this plan, possibly with changes a person",
             "made since. The approver read it and asks for the changes below. Make those changes and keep the rest.",
             "Feedback from the approver:", build._clip(feedback, FEEDBACK_CLIP) or "(see the line comments)"]
    lines += [f"- {path}:{line}: {text}" for path, line, text in notes]
    base = build.build_prompt(title, body, widened(plan, extra), commands)
    head, found, tail = base.partition("\nWhen you are done, answer with")
    if not found:
        raise build.BuildError("the build prompt has no place for feedback")
    return head + "\n".join(lines) + "\n" + found + tail
