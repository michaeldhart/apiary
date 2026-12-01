"""Apiary gatekeeper rules: which state label may follow which, and who may apply it.

Pure functions only: no GitHub calls, no clock, no files. The adapter (gatekeeper.py) feeds
them an issue's label history and applies the result. See PLAN.md section 10.3.

The state is derived by replaying the whole label history, so missed, reordered or repeated
events cannot corrupt it, and running it twice changes nothing.
"""
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Set

PREFIX = "apiary:"

STATES = (
    "detected", "triaged", "needs-info", "needs-spec", "ready", "planned", "plan-approved",
    "building", "verifying", "awaiting-approval", "merged", "monitoring", "reverted", "blocked",
)

# Only an approver (a person) may apply these.
HUMAN_ONLY = ("ready", "plan-approved")

# Anyone may apply this one: issue forms apply it on behalf of whoever opens the issue.
OPEN_TO_ALL = ("detected",)

# new state -> states it may follow. None means "no state yet".
_BOUNCEABLE = {"detected", "triaged", "ready", "planned"}
ALLOWED_FROM = {
    "detected": {None},
    "triaged": {"detected", "needs-info", "needs-spec"},
    "needs-info": _BOUNCEABLE,
    "needs-spec": _BOUNCEABLE,
    "ready": {"triaged"},
    "planned": {"ready"},
    "plan-approved": {"planned"},
    "building": {"plan-approved", "verifying"},
    "verifying": {"building"},
    "awaiting-approval": {"verifying"},
    "merged": {"building", "verifying", "awaiting-approval"},
    "monitoring": {"merged"},
    "reverted": {"merged", "monitoring"},
    "blocked": set(STATES) - {"blocked"},
}

# Pull request evidence a state needs: one that closes this issue, open or merged at that moment.
EVIDENCE = {"verifying": "open", "awaiting-approval": "open", "merged": "merged"}

# Where an issue goes when an approver takes a gate back by removing its label.
WITHDRAW_TO = {"ready": "triaged", "plan-approved": "planned"}


def login(name: str) -> str:
    """GitHub's REST API says "github-actions[bot]"; GraphQL says "github-actions"."""
    name = (name or "").lower()
    return name[: -len("[bot]")] if name.endswith("[bot]") else name


@dataclass(frozen=True)
class Config:
    approvers: Sequence[str]
    automation: Sequence[str] = ()

    def is_approver(self, actor: str) -> bool:
        return login(actor) in {login(a) for a in self.approvers}

    def is_factory_or_approver(self, actor: str) -> bool:
        return self.is_approver(actor) or login(actor) in {login(a) for a in self.automation}


@dataclass(frozen=True)
class Event:
    time: str  # ISO 8601 UTC, so text order is time order
    added: bool
    state: str
    actor: str


@dataclass(frozen=True)
class PullRequest:
    """A pull request that closes the issue."""
    created: str
    closed: Optional[str] = None
    merged: Optional[str] = None


@dataclass(frozen=True)
class Rejection:
    state: str
    actor: str
    time: str
    reason: str


@dataclass
class Result:
    state: Optional[str] = None
    passed: Set[str] = field(default_factory=set)
    rejections: List[Rejection] = field(default_factory=list)


def has_evidence(kind: str, time: str, prs: Sequence[PullRequest]) -> bool:
    if kind == "merged":
        return any(p.merged and p.merged <= time for p in prs)
    return any(p.created <= time and (p.closed is None or p.closed > time) for p in prs)


def evaluate(current: Optional[str], passed: Set[str], event: Event,
             prs: Sequence[PullRequest], config: Config) -> Optional[str]:
    """Why adding event.state is not allowed, or None if it is."""
    new = event.state
    label = PREFIX + new
    if new in HUMAN_ONLY and not config.is_approver(event.actor):
        return f"only an approver can apply `{label}`"
    if new not in OPEN_TO_ALL and not config.is_factory_or_approver(event.actor):
        return f"only an approver or the factory can apply `{label}`"
    # An approver may always move an issue back to a state it has already been in.
    if config.is_approver(event.actor) and new in passed:
        return None
    if current not in ALLOWED_FROM[new]:
        now = f"`{PREFIX + current}`" if current else "no state yet"
        return f"`{label}` cannot follow {now}"
    kind = EVIDENCE.get(new)
    if kind and not has_evidence(kind, event.time, prs):
        return f"`{label}` needs {'a merged' if kind == 'merged' else 'an open'} pull request that closes this issue"
    return None


def ordered(events: Sequence[Event]) -> List[Event]:
    # Swapping labels records an add and a remove in the same second, in either order.
    # Treat the add first, so a swap is a move and not a removal followed by a jump.
    return sorted(events, key=lambda e: (e.time, 0 if e.added else 1))


def with_creation_label(events: Sequence[Event], labels: Sequence[str],
                        created: str, author: str) -> List[Event]:
    """A label present from the moment an issue was opened may have no "added" event."""
    if any(e.added and e.state == "detected" for e in events):
        return list(events)
    removed = any(e.state == "detected" and not e.added for e in events)
    if removed or PREFIX + "detected" in labels:
        return [Event(created, True, "detected", author)] + list(events)
    return list(events)


def history_matches(events: Sequence[Event], labels: Sequence[str]) -> bool:
    """Whether the label history explains the labels the issue has now.

    GitHub's history can lag behind the labels for a moment. Acting then would remove a label
    that was just applied correctly, so the adapter waits until this is true.
    """
    for state in STATES:
        mine = [e for e in events if e.state == state]
        present = PREFIX + state in labels
        if not mine:
            if present:
                return False
            continue
        latest = max(e.time for e in mine)
        # An add and a remove in the same second can have happened in either order.
        if present not in {e.added for e in mine if e.time == latest}:
            return False
    return True


def replay(events: Sequence[Event], prs: Sequence[PullRequest], config: Config) -> Result:
    result = Result()
    for event in ordered(events):
        if event.state not in STATES:
            continue
        if not event.added:
            # Removing a label does not move an issue, except an approver taking a gate back.
            if (event.state == result.state and event.state in WITHDRAW_TO
                    and config.is_approver(event.actor)):
                result.state = WITHDRAW_TO[event.state]
            continue
        if event.state == result.state:
            continue
        reason = evaluate(result.state, result.passed, event, prs, config)
        if reason:
            result.rejections.append(Rejection(event.state, event.actor, event.time, reason))
            continue
        result.state = event.state
        result.passed.add(event.state)
    return result


@dataclass(frozen=True)
class Changes:
    add: Sequence[str]
    remove: Sequence[str]
    comment: Optional[str]


COMMENT_MARKER = "<!-- apiary-gatekeeper -->"


def changes_for(result: Result, labels: Sequence[str]) -> Changes:
    """What to change so the issue carries exactly the replayed state, and what to say."""
    present = [s for s in STATES if PREFIX + s in labels]
    desired = [result.state] if result.state else []
    remove = [PREFIX + s for s in present if s not in desired]
    add = [PREFIX + s for s in desired if s not in present]

    # Explain only the labels being taken off because they were not allowed (latest reason each).
    reasons = {}
    for r in result.rejections:
        if PREFIX + r.state in remove:
            reasons[r.state] = r
    comment = None
    if reasons:
        now = f"`{PREFIX + result.state}`" if result.state else "no state"
        lines = [COMMENT_MARKER, "**Apiary gatekeeper** removed a state label that is not allowed here:", ""]
        lines += [f"- `{PREFIX + r.state}`: {r.reason}." for r in reasons.values()]
        lines += ["", f"The issue's state is {now}."]
        comment = "\n".join(lines)
    return Changes(add=add, remove=remove, comment=comment)
