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
    "building": ["plan-approved", "verifying", "awaiting-approval"],
    "verifying": ["building"],
    "awaiting-approval": ["verifying"],
    "merged": ["building", "verifying", "awaiting-approval"],
    "monitoring": ["merged"],
    "reverted": ["merged", "monitoring"],
    "blocked": [s for s in ALL if s != "blocked"],
}

T = "2026-01-02T00:00:00Z"
# The gate labels last changed long before any event in these tests.
UNCHANGED = {"ready": "2000-01-01T00:00:00Z", "plan-approved": "2000-01-01T00:00:00Z"}
OPEN_PR = [PullRequest(created="2026-01-01T00:00:00Z")]
MERGED_PR = [PullRequest(created="2026-01-01T00:00:00Z", closed="2026-01-01T12:00:00Z",
                         merged="2026-01-01T12:00:00Z")]


def decide(current, new, actor=OWNER, prs=None, passed=()):
    if prs is None:
        prs = OPEN_PR + MERGED_PR
    return rules.evaluate(current, set(passed), Event(T, True, new, actor), prs, CONFIG, UNCHANGED)


def at(minute, state, actor=OWNER, added=True):
    return Event(f"2026-01-01T10:{minute:02d}:00Z", added, state, actor)


def replay(events, prs=(), config=CONFIG, gate_changed=UNCHANGED):
    return rules.replay(list(events), list(prs), config, gate_changed)


def state_of(*events, prs=()):
    return replay(events, prs).state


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
        self.assertIn("approver or the factory", decide("detected", "triaged", "factory-bot"))  # a person with the bot's name
        self.assertIn("approver or the factory", decide("detected", "triaged", STRANGER))

    def test_anyone_may_apply_detected_to_a_new_issue(self):
        self.assertIsNone(decide(None, "detected", STRANGER))

    def test_a_bot_named_like_an_approver_is_not_that_person(self):
        self.assertIn("only an approver", decide("triaged", "ready", OWNER + "[bot]"))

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
        first = replay(events)
        corrected = events + [at(3, "awaiting-approval", "github-actions", added=False),
                              at(3, "triaged", "github-actions")]
        second = replay(corrected)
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


class TamperedGateLabels(unittest.TestCase):
    history = [at(0, "detected"), at(1, "triaged"), at(2, "ready")]

    def test_a_gate_label_changed_after_the_approval_voids_it(self):
        result = replay(self.history, gate_changed={"ready": "2026-01-01T10:03:00Z"})
        self.assertEqual(result.state, "triaged")
        self.assertIn("renamed or edited", result.rejections[0].reason)

    def test_an_approval_after_the_change_counts(self):
        for changed in ("2026-01-01T10:00:00Z", "2026-01-01T10:02:00Z"):
            self.assertEqual(replay(self.history, gate_changed={"ready": changed}).state, "ready")

    def test_a_missing_gate_label_trusts_nothing(self):
        self.assertEqual(replay(self.history, gate_changed={}).state, "triaged")
        self.assertEqual(replay(self.history, gate_changed={"ready": None}).state, "triaged")

    def test_both_gates_and_moving_back_are_covered(self):
        history = self.history + [at(3, "planned"), at(4, "plan-approved")]
        changed = {"ready": UNCHANGED["ready"], "plan-approved": "2026-01-01T10:05:00Z"}
        self.assertEqual(replay(history, gate_changed=changed).state, "planned")
        back = [at(5, "ready")]
        self.assertEqual(replay(history + back, gate_changed={"ready": "2026-01-01T10:06:00Z"}).state, "triaged")


class VoidedByGateChange(unittest.TestCase):
    edited = {"ready": "2026-01-01T11:00:00Z", "plan-approved": UNCHANGED["plan-approved"]}
    finished = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "planned"), at(4, "plan-approved"),
                at(5, "building", BOT)]

    def voided(self, events, gates):
        return rules.voided_by_gate_change(replay(events, gate_changed=gates), events, [], CONFIG)

    def test_an_edit_that_would_rewrite_finished_work_is_reported(self):
        message = self.voided(self.finished, self.edited)
        for text in ("cannot be trusted", "`building`", "`triaged`", "apply the gate label"):
            self.assertIn(text, message)

    def test_nothing_to_report_when_the_outcome_is_the_same(self):
        self.assertIsNone(self.voided(self.finished, UNCHANGED))
        self.assertIsNone(self.voided([at(0, "detected"), at(1, "triaged"), at(2, "ready", BOT)], self.edited))

    def test_applying_the_gate_again_resumes_normal_handling(self):
        again = self.finished + [Event("2026-01-01T11:05:00Z", True, "ready", OWNER)]
        self.assertIsNone(self.voided(again, self.edited))
        self.assertEqual(replay(again, gate_changed=self.edited).state, "ready")


class LateWithdrawal(unittest.TestCase):
    moved_on = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "planned"), at(4, "plan-approved"),
                at(5, "building", BOT)]

    def note_for(self, events, state, actor=OWNER):
        return rules.ineffective_withdrawal(replay(events), events, state, actor, CONFIG)

    def test_removing_a_gate_after_moving_on_is_reported(self):
        self.assertTrue(self.note_for(self.moved_on + [at(6, "plan-approved", added=False)], "plan-approved"))
        self.assertTrue(self.note_for(self.moved_on + [at(6, "ready", added=False)], "ready"))

    def test_no_report_when_it_is_not_news(self):
        removal = [at(6, "plan-approved", added=False)]
        self.assertFalse(self.note_for(self.moved_on + removal, "plan-approved", BOT))
        swap = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "planned"), at(3, "ready", added=False)]
        self.assertFalse(self.note_for(swap, "ready"))
        working = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "ready", added=False)]
        self.assertFalse(self.note_for(working, "ready"))  # it did withdraw
        never = [at(0, "detected"), at(1, "triaged"), at(2, "ready", added=False)]
        self.assertFalse(self.note_for(never, "ready"))
        self.assertFalse(self.note_for(self.moved_on + [at(6, "planned", added=False)], "planned"))

    def test_only_the_latest_removal_of_that_label_counts(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "planned"),
                  at(3, "ready", "github-actions", added=False),  # an earlier removal, part of a swap
                  at(4, "plan-approved"), at(6, "ready", BOT), at(8, "ready", added=False),
                  at(9, "building", BOT), at(9, "plan-approved", "github-actions", added=False)]
        self.assertTrue(self.note_for(events, "ready"))

    def test_the_note_says_how_to_stop(self):
        note = rules.withdrawal_note("ready", "building")
        for text in ("did not withdraw", "apiary:blocked", "apiary:triaged", rules.COMMENT_MARKER):
            self.assertIn(text, note)


class Changes(unittest.TestCase):
    def test_a_rejection_replaced_by_a_valid_one_is_not_explained(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready", BOT), at(3, "ready"), at(4, "planned")]
        changes = rules.changes_for(replay(events), ["apiary:ready", "apiary:planned"])
        self.assertEqual((changes.remove, changes.comment), (["apiary:ready"], None))

    def test_a_rejection_after_a_valid_one_is_explained(self):
        events = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "planned"), at(4, "ready", BOT)]
        changes = rules.changes_for(replay(events), ["apiary:planned", "apiary:ready"])
        self.assertIn("only an approver", changes.comment)

    def test_only_the_new_state_is_kept(self):
        result = replay([at(0, "detected"), at(1, "triaged"), at(2, "ready")])
        changes = rules.changes_for(result, ["apiary:triaged", "apiary:ready", "risk:R2", "type:bug"])
        self.assertEqual((changes.add, changes.remove, changes.comment), ([], ["apiary:triaged"], None))

    def test_a_rejected_label_is_removed_and_explained(self):
        result = replay([at(0, "detected"), at(1, "triaged"), at(2, "awaiting-approval")])
        changes = rules.changes_for(result, ["apiary:awaiting-approval"])
        self.assertEqual(changes.add, ["apiary:triaged"])
        self.assertEqual(changes.remove, ["apiary:awaiting-approval"])
        self.assertIn("cannot follow `apiary:triaged`", changes.comment)
        self.assertIn(rules.COMMENT_MARKER, changes.comment)

    def test_old_rejections_are_not_repeated_once_the_label_is_gone(self):
        result = replay([at(0, "detected"), at(1, "ready"), at(2, "triaged")])
        changes = rules.changes_for(result, ["apiary:triaged"])
        self.assertEqual((changes.add, changes.remove, changes.comment), ([], [], None))

    def test_a_label_with_no_valid_state_is_removed(self):
        result = replay([at(0, "ready", STRANGER)])
        changes = rules.changes_for(result, ["apiary:ready"])
        self.assertEqual((changes.add, changes.remove), ([], ["apiary:ready"]))
        self.assertIn("only an approver", changes.comment)


class FinishedIssues(unittest.TestCase):
    """An issue a merged pull request closed becomes `merged`; nothing else does."""
    UP_TO_VERIFYING = [at(0, "detected"), at(1, "triaged"), at(2, "ready"), at(3, "planned"),
                       at(4, "plan-approved"), at(5, "building"), at(6, "verifying")]
    # Open while `verifying` was applied (10:06), merged half a minute later.
    MERGED_LATER = [PullRequest(created="2026-01-01T00:00:00Z", closed="2026-01-01T10:06:30Z",
                                merged="2026-01-01T10:06:30Z")]
    CLOSED_UNMERGED = [PullRequest(created="2026-01-01T00:00:00Z", closed="2026-01-01T10:06:30Z")]

    def finish(self, events, completed=True, prs=MERGED_LATER):
        result = replay(events, prs)
        return rules.finish_if_merged(result, completed, prs)

    def test_a_merged_pull_request_that_closed_the_issue_makes_it_merged(self):
        self.assertEqual(self.finish(self.UP_TO_VERIFYING).state, "merged")

    def test_every_state_a_pull_request_can_close_from_becomes_merged(self):
        for stop in ("building", "verifying", "awaiting-approval"):
            events = self.UP_TO_VERIFYING[:5] + [at(5, "building")]
            if stop != "building":
                events.append(at(6, "verifying"))
            if stop == "awaiting-approval":
                events.append(at(7, "awaiting-approval"))
            self.assertEqual(self.finish(events).state, "merged", stop)

    def test_the_new_state_counts_as_passed(self):
        self.assertIn("merged", self.finish(self.UP_TO_VERIFYING).passed)

    def test_an_issue_not_closed_as_completed_is_left_alone(self):
        self.assertEqual(self.finish(self.UP_TO_VERIFYING, completed=False).state, "verifying")

    def test_a_pull_request_that_was_not_merged_is_not_enough(self):
        for prs in (OPEN_PR, self.CLOSED_UNMERGED):
            self.assertEqual(self.finish(self.UP_TO_VERIFYING, prs=prs).state, "verifying")
        self.assertNotEqual(self.finish(self.UP_TO_VERIFYING, prs=[]).state, "merged")

    def test_blocked_stays_blocked(self):
        events = self.UP_TO_VERIFYING + [at(7, "blocked")]
        self.assertEqual(self.finish(events).state, "blocked")

    def test_an_issue_that_has_not_reached_a_pull_request_is_left_alone(self):
        for events in ([at(0, "detected"), at(1, "triaged"), at(2, "ready")], self.UP_TO_VERIFYING[:4]):
            self.assertNotEqual(self.finish(events).state, "merged")

    def test_a_later_state_is_not_pulled_back_to_merged(self):
        events = self.UP_TO_VERIFYING + [at(7, "merged", BOT), at(8, "monitoring", BOT)]
        self.assertEqual(self.finish(events).state, "monitoring")
        self.assertEqual(replay(events, self.MERGED_LATER).rejections, [])

    def test_waiting_for_the_record_only_while_it_could_still_arrive(self):
        verifying = replay(self.UP_TO_VERIFYING, [])
        self.assertTrue(rules.awaiting_merge_record(verifying, True, []))
        self.assertTrue(rules.awaiting_merge_record(verifying, True, OPEN_PR))
        self.assertTrue(rules.awaiting_merge_record(verifying, True, self.CLOSED_UNMERGED))
        self.assertFalse(rules.awaiting_merge_record(verifying, True, self.MERGED_LATER))
        self.assertFalse(rules.awaiting_merge_record(verifying, False, []))
        self.assertFalse(rules.awaiting_merge_record(replay(self.UP_TO_VERIFYING[:3], []), True, []))

    def test_the_label_it_applies_survives_a_replay(self):
        """Once the factory has applied the label, replaying the history gives `merged` with no help."""
        events = self.UP_TO_VERIFYING + [at(7, "merged", BOT), at(7, "verifying", BOT, added=False)]
        result = replay(events, self.MERGED_LATER)
        self.assertEqual((result.state, result.rejections), ("merged", []))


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
    # When the hive's two gate labels were created (and last changed).
    gates = {"ready": "2026-11-13T21:34:00Z", "plan-approved": "2026-11-13T21:34:01Z"}

    def test_no_late_withdrawal_notes_on_real_hand_runs(self):
        for number in (4, 7):
            events, prs = load_history(number)
            result = rules.replay(events, prs, self.config, self.gates)
            for removal in (e for e in events if not e.added):
                with self.subTest(number=number, removal=removal):
                    self.assertFalse(rules.ineffective_withdrawal(result, events, removal.state, removal.actor,
                                                                  self.config))

    def test_run_1_issue_4_was_clean(self):
        events, prs = load_history(4)
        result = rules.replay(events, prs, self.config, self.gates)
        self.assertEqual([(r.state, r.reason) for r in result.rejections], [])
        self.assertEqual(result.state, "merged")

    def test_run_2_issue_7_had_a_mislabel_a_premature_build_and_a_skipped_step(self):
        events, prs = load_history(7)
        result = rules.replay(events, prs, self.config, self.gates)
        self.assertEqual([(r.state, r.time) for r in result.rejections], [
            ("awaiting-approval", "2026-11-20T21:10:57Z"),  # the mislabelled plan approval
            ("building", "2026-11-20T21:12:44Z"),           # claimed before checking the gate
            ("awaiting-approval", "2026-12-01T00:22:52Z"),  # hand run skipped `verifying`
        ])
        self.assertEqual(result.state, "merged")


if __name__ == "__main__":
    unittest.main()
