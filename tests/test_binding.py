"""Tests for binding an approval to the text that was approved."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("PLAN_DIR", os.path.join(HERE, "..", "actions", "plan")))

import binding  # noqa: E402

T0, T1, T2 = "2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z", "2026-01-01T10:10:00Z"


class Digests(unittest.TestCase):
    def test_the_same_words_give_the_same_digest(self):
        self.assertEqual(binding.issue_digest("t", "b"), binding.issue_digest("t", "b"))
        self.assertEqual(len(binding.issue_digest("t", "b")), 64)

    def test_any_change_to_either_part_changes_it(self):
        base = binding.issue_digest("title", "body")
        for other in (("title2", "body"), ("title", "body2"), ("title", "body "), ("", "titlebody")):
            self.assertNotEqual(binding.issue_digest(*other), base)

    def test_title_and_body_cannot_trade_text(self):
        self.assertNotEqual(binding.issue_digest("ab", "c"), binding.issue_digest("a", "bc"))
        self.assertNotEqual(binding.issue_digest("a", "b"), binding.issue_digest("b", "a"))

    def test_missing_text_is_empty_text(self):
        self.assertEqual(binding.issue_digest(None, None), binding.issue_digest("", ""))

    def test_plan_digest_ignores_key_order_but_not_content(self):
        self.assertEqual(binding.plan_digest({"a": 1, "b": [1, 2]}), binding.plan_digest({"b": [1, 2], "a": 1}))
        self.assertNotEqual(binding.plan_digest({"a": 1}), binding.plan_digest({"a": 2}))
        self.assertNotEqual(binding.plan_digest({"a": [1, 2]}), binding.plan_digest({"a": [2, 1]}))


class Unchanged(unittest.TestCase):
    def test_never_edited_is_unchanged(self):
        self.assertIsNone(binding.unchanged_since(T1, None, []))
        self.assertIsNone(binding.unchanged_since(T1, "", []))

    def test_edits_before_the_approval_are_fine(self):
        self.assertIsNone(binding.unchanged_since(T1, T0, [T0]))

    def test_an_edit_after_the_approval_voids_it(self):
        self.assertIn("edited", binding.unchanged_since(T1, T2, []))

    def test_an_edit_in_the_same_second_cannot_be_told_apart_so_it_counts(self):
        self.assertIn("edited", binding.unchanged_since(T1, T1, []))
        self.assertIn("title", binding.unchanged_since(T1, None, [T1]))

    def test_a_rename_after_the_approval_voids_it(self):
        self.assertIn("title", binding.unchanged_since(T1, None, [T0, T2]))

    def test_an_unknown_approval_time_or_too_many_renames_fail_closed(self):
        self.assertIn("unknown", binding.unchanged_since(None, None, []))
        self.assertIn("unknown", binding.unchanged_since("", None, []))
        self.assertIn("too many", binding.unchanged_since(T1, None, [], more_title_changes=True))


class Comments(unittest.TestCase):
    def test_only_a_never_edited_comment_counts(self):
        self.assertTrue(binding.comment_unedited(T0, T0))
        self.assertFalse(binding.comment_unedited(T0, T1))
        self.assertFalse(binding.comment_unedited("", ""))
        self.assertFalse(binding.comment_unedited(None, None))


class PlanApproval(unittest.TestCase):
    plan = {"summary": "do it", "files": ["a.py"]}

    def recorded(self, **changes):
        base = {"plan_sha256": binding.plan_digest(self.plan), "issue_sha256": binding.issue_digest("T", "B")}
        base.update(changes)
        return base

    def check(self, **changes):
        args = dict(recorded=self.recorded(), plan=self.plan, title="T", body="B", approved_at=T1,
                    last_edited_at=None, title_changes=[], comment_created=T0, comment_updated=T0, comment_by_trusted=True)
        args.update(changes)
        return binding.plan_still_approved(**args)

    def test_an_untouched_plan_and_issue_stay_approved(self):
        self.assertIsNone(self.check())

    def test_each_kind_of_change_voids_the_approval(self):
        cases = {
            "edited the plan comment": dict(comment_updated=T1),
            "plan text differs": dict(plan={"summary": "do something else", "files": ["a.py"]}),
            "issue body differs": dict(body="B changed"),
            "issue title differs": dict(title="T changed"),
            "issue edited later": dict(last_edited_at=T2),
            "title renamed later": dict(title_changes=[T2]),
            "no record": dict(recorded=None),
            "record is not a record": dict(recorded="text"),
            "digest missing": dict(recorded={}),
            "approval time unknown": dict(approved_at=None),
        }
        for name, change in cases.items():
            self.assertIsNotNone(self.check(**change), name)

    def test_the_reasons_say_what_changed(self):
        self.assertIn("plan comment was edited", self.check(comment_updated=T1))
        self.assertIn("plan no longer matches", self.check(plan={"x": 1}))
        self.assertIn("title or body", self.check(body="changed"))
        self.assertIn("edited after", self.check(last_edited_at=T2))


if __name__ == "__main__":
    unittest.main()


class PlanCommentOrigin(PlanApproval):
    def test_a_plan_comment_from_a_stranger_does_not_count(self):
        self.assertIn("not posted by", self.check(comment_by_trusted=False))

    def test_a_plan_comment_posted_after_the_approval_does_not_count(self):
        self.assertIn("at or after the approval", self.check(comment_created=T1, comment_updated=T1))
        self.assertIn("at or after the approval", self.check(approved_at=None))
