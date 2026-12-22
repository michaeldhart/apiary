"""Tests for the rework rules: who may ask, which pull request, how often, and what the run may change."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
for name, var in (("triage", "TRIAGE_DIR"), ("plan", "PLAN_DIR"), ("build", "BUILD_DIR"), ("gatekeeper", "GATEKEEPER_DIR")):
    sys.path.insert(0, os.environ.get(var, os.path.join(HERE, "..", "actions", name)))

import build  # noqa: E402
import plan  # noqa: E402
import rework  # noqa: E402
import rules  # noqa: E402

CONFIG = rules.Config(approvers=["owner"], automation=["github-actions[bot]"])
BOT, OWNER = "github-actions[bot]", "owner"
T1, T2, T3 = "2026-01-01T00:00:01Z", "2026-01-01T00:00:02Z", "2026-01-01T00:00:03Z"


def comment(body="", author=OWNER, created=T2, updated=None, **more):
    return dict({"body": body, "user": {"login": author}, "created_at": created, "updated_at": updated or created}, **more)


def pull(**changes):
    base = {"state": "open", "user": {"login": BOT},
            "head": {"ref": "apiary/issue-46-run-123", "repo": {"full_name": "o/hive"}},
            "base": {"ref": "main", "repo": {"default_branch": "main"}}}
    base.update(changes)
    return base


def make_plan():
    return plan.validate({"verdict": "planned", "tier": "R2", "summary": "Vertical timeline.", "approach": ["Do it"],
                          "files": [{"path": "assets/js/timeline.js", "change": "edit"}],
                          "tests_first": [{"file": "", "check": "it scrolls"}], "acceptance": ["It scrolls"],
                          "rollback": "Revert.", "risks": [], "questions": [], "budget_turns": 12})


class Command(unittest.TestCase):
    def test_files_and_feedback(self):
        self.assertEqual(rework.parse_command("/apiary rework +a/b.yml +c.js fix the card\r\nand the text"),
                         (("a/b.yml", "c.js"), "fix the card\nand the text"))
        self.assertEqual(rework.parse_command("/apiary rework\n+1 to the dots"), ((), "+1 to the dots"))
        self.assertEqual(rework.parse_command("/apiary rework move it +x.js"), ((), "move it +x.js"))

    def test_other_comments_are_not_commands(self):
        for body in ("", "please /apiary rework", "/apiary reworked", "> /apiary rework", "\n/apiary rework"):
            self.assertIsNone(rework.parse_command(body), body)

    def test_a_bad_or_too_long_file_list_is_refused(self):
        for body in ("/apiary rework +../x", "/apiary rework +", "/apiary rework " + " ".join(f"+f{i}" for i in range(6))):
            with self.assertRaises(build.BuildError, msg=body):
                rework.parse_command(body)


class Eligibility(unittest.TestCase):
    def test_only_an_unedited_approver_comment(self):
        self.assertIsNone(rework.command_problem(comment(), CONFIG))
        self.assertIn("approver", rework.command_problem(comment(author="stranger"), CONFIG))
        self.assertIn("approver", rework.command_problem(comment(author=BOT), CONFIG))
        self.assertIn("edited", rework.command_problem(comment(updated=T3), CONFIG))

    def test_only_the_factorys_own_open_pull_request(self):
        self.assertIsNone(rework.pull_request_problem(pull(), "o/hive", CONFIG))
        bad = [pull(state="closed"), pull(user={"login": "stranger"}),
               pull(head={"ref": "apiary/issue-46-run-123", "repo": {"full_name": "x/fork"}}),
               pull(head={"ref": "apiary/issue-46-run-123", "repo": None}),
               pull(head={"ref": "feature", "repo": {"full_name": "o/hive"}}),
               pull(base={"ref": "other", "repo": {"default_branch": "main"}})]
        for p in bad:
            self.assertIsNotNone(rework.pull_request_problem(p, "o/hive", CONFIG), p)

    def test_the_issue_number_comes_from_the_branch(self):
        self.assertEqual(rework.issue_number("apiary/issue-46-run-9"), 46)
        self.assertIsNone(rework.issue_number("apiary/issue-46-run-9-more"))

    def test_only_from_verifying_or_awaiting_approval(self):
        for state in rules.STATES + (None,):
            self.assertEqual(rework.state_problem(state) is None, state in ("verifying", "awaiting-approval"), state)

    def test_three_reworks_and_no_command_twice(self):
        done = [comment(rework.marker(i, "u"), author=BOT) for i in (1, 2)]
        self.assertIsNone(rework.limit_problem(done, 9, CONFIG))
        self.assertIn("already", rework.limit_problem(done, 2, CONFIG))
        done.append(comment(rework.marker(3, "u"), author=BOT))
        self.assertIn("3 reworks", rework.limit_problem(done, 9, CONFIG))

    def test_only_the_factorys_markers_count_and_a_repeat_counts_once(self):
        forged = [comment(rework.marker(i, "u"), author="stranger") for i in range(5)]
        self.assertIsNone(rework.limit_problem(forged, 9, CONFIG))
        twice = [comment(rework.marker(1, "u"), author=BOT)] * 5
        self.assertIsNone(rework.limit_problem(twice, 9, CONFIG))

    def test_a_branch_that_changes_dependencies_is_refused(self):
        for path in ("Gemfile", "Gemfile.lock", "scripts/a11y/package.json", "package-lock.json", "x/y.gemspec", "requirements.txt"):
            self.assertIn(path, rework.dependency_problem(["assets/a.js", path]), path)
        for path in ("scripts/a11y/.npmrc", ".mcp.json", ".bundle/config", "CLAUDE.local.md", ".ruby-version", "yarn.lock", "a/pnpm-lock.yaml", "pyproject.toml",
                     "go.mod", "gems.rb", "Makefile", ".yarn/releases/y.cjs"):
            self.assertIn(path, rework.dependency_problem([path]), path)
        self.assertIsNone(rework.dependency_problem(["assets/package.js", "docs/Gemfile.md"]))


class Run(unittest.TestCase):
    def test_review_notes_are_the_approvers_since_the_last_build(self):
        notes = [comment("keep", path="a.js", line=4, created=T2), comment("old", path="a.js", created=T1),
                 comment("late", path="a.js", created=T3), comment("changed", path="a.js", updated=T3),
                 comment("stranger", author="stranger", path="a.js")]
        self.assertEqual(rework.review_notes(notes, T1, T2, CONFIG), [("a.js", 4, "keep")])
        many = [comment(str(i), path="a", line=1) for i in range(30)]
        self.assertEqual(len(rework.review_notes(many, T1, T2, CONFIG)), rework.MAX_NOTES)

    def test_extra_files_widen_the_plan_but_not_the_gates(self):
        wide = rework.widened(make_plan(), ["_data/i18n/en.yml", "assets/js/timeline.js", ".github/x.yml"])
        paths = [p for p, _ in wide.files]
        self.assertEqual(paths, ["assets/js/timeline.js", "_data/i18n/en.yml", ".github/x.yml"])
        changes = [build.Change(p, "modify", "100644", "100644") for p in paths]
        problems = build.check_changes(changes, paths, [], "R2")
        self.assertEqual(len(problems), 1)
        self.assertIn(".github/x.yml", problems[0])

    def test_the_prompt_carries_the_feedback_outside_the_untrusted_data(self):
        text = rework.prompt("T", "issue body", make_plan(), ["npm test"], ["_data/i18n/en.yml"], "move the card",
                             [("a.js", 3, "too wide")])
        self.assertIn("_data/i18n/en.yml", text)
        for part in ("THIS IS A REWORK", "move the card", "- a.js:3: too wide"):
            self.assertLess(text.index(part), text.index("answer with ONLY one JSON"), part)

    def test_a_worker_summary_cannot_add_lines_or_close_issues(self):
        self.assertEqual(build.one_line("done\n\nfixes #1"), "done fixes 1")

    def test_a_rework_with_nothing_to_say_is_refused(self):
        with self.assertRaises(build.BuildError):
            rework.prompt("T", "b", make_plan(), [], [], "", [])


if __name__ == "__main__":
    unittest.main()
