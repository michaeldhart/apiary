"""Binding an approval to what was approved. Pure functions: no GitHub calls, no clock, no files.

A person applies `apiary:ready` or `apiary:plan-approved` having read something. On a public
repository anyone can edit an issue's text afterwards, and an approval that survives that edit
approves something nobody read. These rules say when an approval still covers what is there now.
They fail closed: when it cannot be shown that nothing changed, the approval does not count.
See PLAN.md section 10.6.
"""
import hashlib
import json
from typing import Optional, Sequence


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def issue_digest(title: str, body: str) -> str:
    """One fingerprint of the issue's words, so title and body cannot trade text."""
    return digest(json.dumps([title or "", body or ""], ensure_ascii=True))


def plan_digest(plan: dict) -> str:
    return digest(json.dumps(plan, sort_keys=True, ensure_ascii=True, separators=(",", ":")))


def unchanged_since(approved_at: Optional[str], last_edited_at: Optional[str],
                    title_changes: Sequence[str], more_title_changes: bool = False) -> Optional[str]:
    """Why the issue's text cannot be trusted to be what was approved, or None if it can.

    Times are ISO 8601 UTC, so text order is time order. An edit in the same second as the
    approval cannot be told apart from one just after it, so that counts as changed.
    """
    if not approved_at:
        return "the approval time is unknown"
    if more_title_changes:
        return "the title was renamed too many times to check"
    if last_edited_at and last_edited_at >= approved_at:
        return "the issue text was edited after it was approved"
    if any(t >= approved_at for t in title_changes):
        return "the issue title was changed after it was approved"
    return None


def comment_unedited(created_at: str, updated_at: str) -> bool:
    """A comment's words are what was posted only if it was never edited."""
    return bool(created_at) and created_at == updated_at


def plan_still_approved(recorded: dict, plan: dict, title: str, body: str, approved_at: Optional[str],
                        last_edited_at: Optional[str], title_changes: Sequence[str],
                        comment_created: str, comment_updated: str, more_title_changes: bool = False,
                        comment_by_trusted: bool = False) -> Optional[str]:
    """Why a plan approval no longer covers what is there now, or None if it still does.

    `recorded` holds the digests the planner wrote beside its plan; `plan` is the plan as read from
    the comment now. Build must check this before it starts, and again on every restart. Build must also
    take exactly one plan comment and refuse if there are several.
    """
    if not isinstance(recorded, dict):
        return "the plan comment has no record of what was planned"
    if not comment_by_trusted:
        return "the plan comment was not posted by the factory or an approver"
    if not approved_at or comment_created >= approved_at:
        return "the plan comment was posted at or after the approval, so the approval cannot cover it"
    if not comment_unedited(comment_created, comment_updated):
        return "the plan comment was edited after it was posted"
    if recorded.get("plan_sha256") != plan_digest(plan):
        return "the plan no longer matches what the planner recorded"
    if recorded.get("issue_sha256") != issue_digest(title, body):
        return "the issue's title or body is not what the plan was written for"
    return unchanged_since(approved_at, last_edited_at, title_changes, more_title_changes)
