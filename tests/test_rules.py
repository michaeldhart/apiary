"""Tests for the gatekeeper rules. The expected table below is written out by hand from
PLAN.md section 10.3, on purpose: it must not be derived from the code under test."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("GATEKEEPER_DIR", os.path.join(HERE, "..", "actions", "gatekeeper")))

import rules  # noqa: E402
from rules import Config, Event, PullRequest  # noqa: E402

OWNER, BOT, STRANGER = "owner", "factory-bot[bot]", "stranger"
CONFIG = Config(approvers=[OWNER], automation=[BOT])

ALL = ["detected", "triaged", "needs-info", "needs-spec", "ready", "planned", "plan-approved",
       "building", "verifying", "awaiting-approval", "merged", "monitoring", "reverted", "blocked"]

# new state -> states it may follow (None = no state yet)
EXPECTED = {
    "detected": [None],
    "triaged": ["detected", "needs-info", "needs-spec"],
    "needs-info": ["detected", "triaged", "ready", "planned"],
    "needs-spec": ["detected", "triaged", "ready", "planned"],
    "ready": ["triaged"],
    "planned": ["ready"],
    "plan-approved": ["planned"],
    "building": ["plan-approved", "verifying"],
    "verifying": ["building"],
    "awaiting-approval": ["verifying"],
    "merged": ["building", "verifying", "awaiting-approval"],
    "monitoring": ["merged"],
    "reverted": ["merged", "monitoring"],
    "blocked": [s for s in ALL if s != "blocked"],
}

T = "2026-01-02T00:00:00Z"
OPEN_PR = [PullRequest(created="2026-01-01T00:00:00Z")]
MERGED_PR = [PullRequest(created="2026-01-01T00:00:00Z", closed="2026-01-01T12:00:00Z",
                         merged="2026-01-01T12:00:00Z")]


def decide(current, new, actor=OWNER, prs=None, passed=()):
    if prs is None:
        prs = OPEN_PR + MERGED_PR
    return rules.evaluate(current, set(passed), Event(T, True, new, actor), prs, CONFIG)


def at(minute, state, actor=OWNER, added=True):
    return Event(f"2026-01-01T10:{minute:02d}:00Z", added, state, actor)


def state_of(*events, prs=()):
    return rules.replay(list(events), list(prs), CONFIG).state


class Table(unittest.TestCase):
    def test_the_state_list(self):
        self.assertEqual(sorted(rules.STATES), sorted(ALL))
        self.assertEqual(sorted(EXPECTED), sorted(ALL))

    def test_every_transition_is_accepted_or_rejected_as_written(self):
        for new in ALL:
            for current in [None] + ALL:
                if current == new:
                    continue
                with self.subTest(current=current, new=new):
                    reason = decide(current, new)
                    if current in EXPECTED[new]:
                        self.assertIsNone(reason)
                    else:
                        self.assertIsNotNone(reason)

    def test_human_only_gates(self):
        for new, current in (("ready", "triaged"), ("plan-approved", "planned")):
            for actor in (BOT, STRANGER, "factory-bot"):
                with self.subTest(new=new, actor=actor):
                    self.assertIn("only an approver", decide(current, new, actor))
            self.assertIsNone(decide(current, new, OWNER))

    def test_factory_may_apply_the_other_states_but_a_stranger_may_not(self):
        self.assertIsNone(decide("detected", "triaged", BOT))
        self.assertIsNone(decide("detected", "triaged", "factory-bot"))  # GraphQL login form
        self.assertIn("approver or the factory", decide("detected", "triaged", STRANGER))

    def test_anyone_may_apply_detected_to_a_new_issue(self):
        self.assertIsNone(decide(None, "detected", STRANGER))

    def test_logins_ignore_case(self):
        self.assertIsNone(decide("triaged", "ready", "Owner"))


class Evidence(unittest.TestCase):
    def test_states_needing_a_pull_request(self):
        self.assertIn("open pull request", decide("building", "verifying", prs=[]))
        self.assertIn("open pull request", decide("verifying", "awaiting-approval", prs=[]))
        self.assertIn("merged pull request", decide("verifying", "merged", prs=OPEN_PR))
        self.assertIsNone(decide("building", "verifying", prs=OPEN_PR))
        self.assertIsNone(decide("verifying", "awaiting-approval", prs=OPEN_PR))
        self.assertIsNone(decide("verifying", "merged", prs=MERGED_PR))

    def test_evidence_is_judged_at_the_time_of_the_label(self):
        later = [PullRequest(created="2026-01-03T00:00:00Z")]
        self.assertIsNotNone(decide("building", "verifying", prs=later))
        self.assertIsNotNone(decide("building", "verifying", prs=MERGED_PR))  # already closed by then
        merged_later = [PullRequest(created=T, closed="2026-01-03T00:00:00Z", merged="2026-01-03T00:00:00Z")]
        self.assertIsNotNone(decide("verifying", "merged", prs=merged_later))
        # A PR that is merged now was open when `verifying` was applied: replay must not change.
        was_open = [PullRequest(created="2026-01-01T00:00:00Z", closed="2026-01-05T00:00:00Z",
                                merged="2026-01-05T00:00:00Z")]
        self.assertIsNone(decide("building", "verifying", prs=was_open))


class MovingBackAndWithdrawing(unittest.TestCase):
    def test_an_approver_may_return_to_a_state_already_passed(self):
        self.assertIsNone(decide("building", "planned", passed=["planned", "building"]))
        self.assertIsNotNone(decide("building", "planned", passed=["building"]))
        self.assertIsNotNone(decide("building", "planned", BOT, passed=["planned", "building"]))

    def test_only_a_blocked_issue_leaves_blocked_by_an_approver_moving_back(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "blocked", BOT)]
        self.assertEqual(state_of(*events, at(3, "triaged", BOT)), "blocked")
        self.assertEqual(state_of(*events, at(3, "triaged")), "triaged")

    def test_an_approver_removing_a_gate_takes_it_back(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready")]
        self.assertEqual(state_of(*events, at(3, "ready", added=False)), "triaged")
        events += [at(3, "planned"), at(4, "plan-approved")]
        self.assertEqual(state_of(*events, at(5, "plan-approved", added=False)), "planned")

    def test_after_withdrawal_the_factory_cannot_carry_on(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "ready", added=False),
                  at(4, "planned", BOT)]
        self.assertEqual(state_of(*events), "triaged")

    def test_removing_a_gate_by_someone_else_changes_nothing(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready")]
        self.assertEqual(state_of(*events, at(3, "ready", BOT, added=False)), "ready")

    def test_removing_an_ordinary_state_changes_nothing(self):
        events = [at(0, "detected"), at(1, "triaged")]
        self.assertEqual(state_of(*events, at(2, "triaged", added=False)), "triaged")

    def test_a_bot_re_adding_a_withdrawn_gate_is_rejected(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "ready", added=False),
                  at(4, "ready", BOT)]
        self.assertEqual(state_of(*events), "triaged")


class Ordering(unittest.TestCase):
    def test_a_swap_in_one_second_is_a_move_in_either_recorded_order(self):
        base = [at(0, "detected"), at(1, "triaged"), at(2, "ready")]
        remove, add = at(3, "ready", added=False), at(3, "planned", BOT)
        self.assertEqual(state_of(*base, remove, add), "planned")
        self.assertEqual(state_of(*base, add, remove), "planned")

    def test_events_are_replayed_in_time_order(self):
        self.assertEqual(state_of(at(2, "ready"), at(0, "detected"), at(1, "triaged")), "ready")

    def test_replaying_the_gatekeepers_own_corrections_changes_nothing(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "awaiting-approval")]
        first = rules.replay(events, [], CONFIG)
        corrected = events + [at(3, "awaiting-approval", "github-actions", added=False),
                              at(3, "triaged", "github-actions")]
        second = rules.replay(corrected, [], CONFIG)
        self.assertEqual((first.state, second.state), ("triaged", "triaged"))
        self.assertEqual(len(second.rejections), 1)

    def test_unknown_state_names_are_ignored(self):
        self.assertEqual(state_of(at(0, "detected"), at(1, "nonsense")), "detected")


class CreationLabel(unittest.TestCase):
    def test_a_label_present_from_creation_counts_even_without_an_event(self):
        made = "2026-01-01T09:00:00Z"
        events = rules.with_creation_label([], ["apiary:detected"], made, STRANGER)
        self.assertEqual(state_of(*events), "detected")
        events = rules.with_creation_label([at(0, "detected", added=False), at(0, "triaged")], [], made, STRANGER)
        self.assertEqual(state_of(*events), "triaged")
        self.assertEqual(rules.with_creation_label([], ["bug"], made, STRANGER), [])
        existing = [at(0, "detected")]
        self.assertEqual(rules.with_creation_label(existing, ["apiary:detected"], made, STRANGER), existing)


class HistoryMatches(unittest.TestCase):
    def test_labels_explained_by_the_history(self):
        events = [at(0, "detected"), at(1, "detected", added=False), at(1, "triaged")]
        self.assertTrue(rules.history_matches(events, ["apiary:triaged", "type:bug"]))
        self.assertTrue(rules.history_matches([], ["type:bug"]))

    def test_a_label_the_history_has_not_caught_up_with(self):
        events = [at(0, "detected"), at(1, "triaged")]
        self.assertFalse(rules.history_matches(events, ["apiary:detected", "apiary:triaged", "apiary:ready"]))
        # a removal not yet in the history
        self.assertFalse(rules.history_matches(events, ["apiary:triaged"]))
        # a re-add not yet in the history
        events = [at(0, "ready"), at(1, "ready", added=False)]
        self.assertFalse(rules.history_matches(events, ["apiary:ready"]))

    def test_add_and_remove_in_the_same_second_may_be_either(self):
        events = [at(0, "ready"), at(0, "ready", added=False)]
        self.assertTrue(rules.history_matches(events, ["apiary:ready"]))
        self.assertTrue(rules.history_matches(events, []))


class Changes(unittest.TestCase):
    def test_only_the_new_state_is_kept(self):
        result = rules.replay([at(0, "detected"), at(1, "triaged"), at(2, "ready")], [], CONFIG)
        changes = rules.changes_for(result, ["apiary:triaged", "apiary:ready", "risk:R2", "type:bug"])
        self.assertEqual((changes.add, changes.remove, changes.comment), ([], ["apiary:triaged"], None))

    def test_a_rejected_label_is_removed_and_explained(self):
        result = rules.replay([at(0, "detected"), at(1, "triaged"), at(2, "awaiting-approval")], [], CONFIG)
        changes = rules.changes_for(result, ["apiary:awaiting-approval"])
        self.assertEqual(changes.add, ["apiary:triaged"])
        self.assertEqual(changes.remove, ["apiary:awaiting-approval"])
        self.assertIn("cannot follow `apiary:triaged`", changes.comment)
        self.assertIn(rules.COMMENT_MARKER, changes.comment)

    def test_old_rejections_are_not_repeated_once_the_label_is_gone(self):
        result = rules.replay([at(0, "detected"), at(1, "ready"), at(2, "triaged")], [], CONFIG)
        changes = rules.changes_for(result, ["apiary:triaged"])
        self.assertEqual((changes.add, changes.remove, changes.comment), ([], [], None))

    def test_a_label_with_no_valid_state_is_removed(self):
        result = rules.replay([at(0, "ready", STRANGER)], [], CONFIG)
        changes = rules.changes_for(result, ["apiary:ready"])
        self.assertEqual((changes.add, changes.remove), ([], ["apiary:ready"]))
        self.assertIn("only an approver", changes.comment)


def load_history(number):
    """The real label history of an issue from the hand-run factory tasks."""
    with open(os.path.join(HERE, "fixtures", f"hawkeye-issue-{number}.json")) as f:
        issue = json.load(f)["data"]["repository"]["issue"]
    events = [Event(e["createdAt"], e["__typename"] == "LabeledEvent", e["label"]["name"][len(rules.PREFIX):],
                    e["actor"]["login"])
              for e in issue["timelineItems"]["nodes"] if e["label"]["name"].startswith(rules.PREFIX)]
    prs = [PullRequest(p["createdAt"], p["closedAt"], p["mergedAt"])
           for p in issue["closedByPullRequestsReferences"]["nodes"]]
    return events, prs


class RealHistories(unittest.TestCase):
    config = Config(approvers=["michaeldhart"], automation=["github-actions[bot]"])

    def test_run_1_issue_4_was_clean(self):
        events, prs = load_history(4)
        result = rules.replay(events, prs, self.config)
        self.assertEqual([(r.state, r.reason) for r in result.rejections], [])
        self.assertEqual(result.state, "merged")

    def test_run_2_issue_7_had_a_mislabel_a_premature_build_and_a_skipped_step(self):
        events, prs = load_history(7)
        result = rules.replay(events, prs, self.config)
        self.assertEqual([(r.state, r.time) for r in result.rejections], [
            ("awaiting-approval", "2026-11-20T21:10:57Z"),  # the mislabelled plan approval
            ("building", "2026-11-20T21:12:44Z"),           # claimed before checking the gate
            ("awaiting-approval", "2026-12-01T00:22:52Z"),  # hand run skipped `verifying`
        ])
        self.assertEqual(result.state, "merged")


if __name__ == "__main__":
    unittest.main()
