"""Tests for the review adapters (reader and poster), with a fake GitHub."""
import base64
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for name, var in (("gatekeeper", "GATEKEEPER_DIR"), ("runrecord", "RUNRECORD_DIR"), ("triage", "TRIAGE_DIR"),
                  ("plan", "PLAN_DIR"), ("review", "REVIEW_DIR")):
    sys.path.insert(0, os.environ.get(var, os.path.join(HERE, "..", "actions", name)))

import review  # noqa: E402
import review_poster  # noqa: E402
import review_reader  # noqa: E402
from gatekeeper import GitHubError  # noqa: E402

REPO = "owner/hive"
SHA = "b" * 40
TIERS = [{"path": ".github/workflows/**", "tier": "R3"}, {"path": "assets/js/**", "tier": "R1"}]
CONFIG = {"approvers": ["owner"], "automation": ["github-actions[bot]"], "tiers": TIERS}
CFG = review_reader.gatekeeper.rules.Config(approvers=["owner"], automation=["github-actions[bot]"])
META = {"run_url": f"https://github.com/{REPO}/actions/runs/9", "started": "2026-01-01T11:00:00Z",
        "ended": "2026-01-01T11:01:00Z", "model": "claude-sonnet-5-5", "billing": "subscription", "config": "abc",
        "head_sha": SHA}


def pr(user="owner", state="open", draft=False, head_repo=REPO, sha=SHA, body="Closes #5", merged=False, base="main"):
    return {"number": 7, "title": "Index surnames", "body": body, "state": state, "draft": draft, "merged": merged,
            "user": {"login": user}, "head": {"sha": sha, "repo": {"full_name": head_repo} if head_repo else None},
            "base": {"ref": base, "repo": {"default_branch": "main"}}}


def changed(name="assets/js/search.js", **extra):
    return {"filename": name, "status": "modified", "additions": 2, "deletions": 1, "changes": 3,
            "patch": "@@ -1 +1 @@\n-a\n+b", **extra}


def answer(**changes):
    base = {"verdict": "approve", "summary": "Looks right.", "findings": [], "checked": ["Acceptance 1"], "not_checked": []}
    base.update(changes)
    return base


def result(ans=None, **changes):
    base = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 5, "total_cost_usd": 0.04,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
            "result": json.dumps(answer() if ans is None else ans)}
    base.update(changes)
    return json.dumps(base)


class FakeGitHub:
    def __init__(self, pr_=None, files=None, comments=None, config=CONFIG, moved_to=None, fail_status=False):
        self.pr, self.config = pr_ or pr(), config
        self.files = [changed()] if files is None else files
        self.comments = {5: [], 7: []} if comments is None else comments
        self.moved_to, self.fail_status, self.writes, self.reads = moved_to, fail_status, [], []

    def request(self, method, path, body=None, allow=()):
        if method == "GET" and path.endswith("/contents/.apiary/hive.json"):
            return {"content": base64.b64encode(json.dumps(self.config).encode()).decode()}
        if method == "GET" and "/comments" in path:
            return self.comments.get(int(path.split("/issues/")[1].split("/")[0]), [])
        if method == "GET" and "/pulls/7/files" in path:
            page = int(path.split("&page=")[1])
            self.reads.append(page)
            return self.files[(page - 1) * 100:page * 100]
        if method == "GET" and path.endswith("/pulls/7"):
            if self.moved_to and self.reads:  # the pull request gets a new commit while the worker runs
                return {**self.pr, "head": {**self.pr["head"], "sha": self.moved_to}}
            return self.pr
        if self.fail_status and "/statuses/" in path:
            raise GitHubError("POST status returned 403")
        self.writes.append((method, path, body))
        return {}

    def posted(self):
        return [b["body"] for m, p, b in self.writes if p.endswith("/comments")]

    def reviews(self):
        return [b for b in self.posted() if b.startswith("<!-- apiary-review")]

    def statuses(self):
        return [(p, b) for m, p, b in self.writes if "/statuses/" in p]

    def labels_touched(self):
        return [w for w in self.writes if "/labels" in w[1]]


def read(path):
    with open(path) as f:
        return f.read()


class Eligibility(unittest.TestCase):
    def why(self, fake):
        return review_reader.eligibility(fake, REPO, 7, CFG)[0]

    def test_an_open_ready_pr_from_an_approver_is_reviewed(self):
        self.assertIsNone(self.why(FakeGitHub()))
        self.assertIsNone(self.why(FakeGitHub(pr(user="github-actions[bot]"))))

    def test_other_pull_requests_are_skipped(self):
        cases = {"not open": pr(state="closed"), "draft": pr(draft=True), "another repository": pr(head_repo="fork/hive"),
                 "not an approver": pr(user="stranger"), "merged": pr(merged=True)}
        for name, pull in cases.items():
            self.assertIsNotNone(self.why(FakeGitHub(pull)), name)

    def test_a_deleted_fork_is_skipped(self):
        self.assertIn("another repository", self.why(FakeGitHub(pr(head_repo=None))))

    def test_the_repository_name_is_compared_without_case(self):
        self.assertIsNone(self.why(FakeGitHub(pr(head_repo="Owner/Hive"))))

    def test_only_pull_requests_into_the_default_branch_are_reviewed(self):
        self.assertIn("default branch", self.why(FakeGitHub(pr(base="release"))))
        self.assertIn("default branch", self.why(FakeGitHub({**pr(), "base": {}})))

    def test_a_head_commit_is_required(self):
        self.assertIn("head commit", self.why(FakeGitHub(pr(sha=""))))


class Files(unittest.TestCase):
    def test_pages_are_read_until_a_short_one(self):
        fake = FakeGitHub(files=[changed(f"f{i}") for i in range(150)])
        files, more = review_reader.read_files(fake, REPO, 7)
        self.assertEqual((len(files), more, fake.reads), (150, False, [1, 2]))

    def test_three_full_pages_mean_there_may_be_more(self):
        fake = FakeGitHub(files=[changed(f"f{i}") for i in range(300)])
        files, more = review_reader.read_files(fake, REPO, 7)
        self.assertEqual((len(files), more, fake.reads), (300, True, [1, 2, 3]))


class Prepare(unittest.TestCase):
    def go(self, fake, switch=""):
        path = os.path.join(tempfile.mkdtemp(), "prompt.txt")
        lines = []
        run, out = review_reader.prepare(fake, REPO, 7, switch, path, lines.append)
        return run, out, path, lines

    def plan_comment(self, author="github-actions[bot]"):
        return [{"user": {"login": author}, "body": "<!-- apiary-plan run=x -->\n**Apiary plan**: planned\n\nAdd surnames.\n\n<!-- apiary-plan-data {\"x\": 1} -->"}]

    def test_an_eligible_pr_gets_a_prompt_with_its_diff_and_the_commit(self):
        run, out, path, _ = self.go(FakeGitHub(comments={5: self.plan_comment(), 7: []}))
        self.assertTrue(run)
        self.assertEqual(out["head_sha"], SHA)
        text = read(path)
        for part in ("Index surnames", "=== assets/js/search.js", "+b", "Add surnames.", ".github/workflows/**: at least R3"):
            self.assertIn(part, text)
        self.assertNotIn("apiary-plan-data", text)

    def test_a_plan_from_a_stranger_is_not_shown_to_the_worker(self):
        _, _, path, _ = self.go(FakeGitHub(comments={5: self.plan_comment("stranger"), 7: []}))
        self.assertNotIn("Add surnames.", read(path))

    def test_no_closing_reference_means_no_plan(self):
        run, _, path, _ = self.go(FakeGitHub(pr(body="no link"), comments={5: self.plan_comment(), 7: []}))
        self.assertTrue(run)
        self.assertNotIn("Add surnames.", read(path))

    def test_ineligible_prs_write_no_prompt(self):
        for fake in (FakeGitHub(pr(draft=True)), FakeGitHub(pr(user="stranger")), FakeGitHub(pr(head_repo="fork/hive"))):
            run, _, path, lines = self.go(fake)
            self.assertFalse(run)
            self.assertFalse(os.path.exists(path))
            self.assertIn("Skipping", lines[0])

    def test_the_off_switch_reads_nothing(self):
        fake = FakeGitHub()
        fake.request = lambda *a, **k: self.fail("switched off")
        run, _, _, lines = self.go(fake, switch=" Off")
        self.assertFalse(run)
        self.assertIn("switched off", lines[0])

    def test_a_cut_off_diff_is_flagged_in_the_prompt(self):
        _, _, path, _ = self.go(FakeGitHub(files=[changed(patch=None)]))
        self.assertIn("CUT OFF", read(path))

    def test_bad_tier_rules_stop_the_run(self):
        with self.assertRaises(GitHubError):
            self.go(FakeGitHub(config={**CONFIG, "tiers": [{"path": "a", "tier": "R9"}]}))


def post(fake, raw_result, meta=META):
    lines = []
    code = review_poster.run(fake, REPO, 7, raw_result, meta, lines.append)
    return code, "\n".join(lines)


def records(fake):
    return [b for b in fake.posted() if b.startswith("<!-- apiary-run-record")]


class Poster(unittest.TestCase):
    def test_a_good_review_posts_a_comment_and_a_status_and_nothing_else(self):
        fake = FakeGitHub()
        code, _ = post(fake, result())
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.reviews()), 1)
        self.assertIn("**approve**", fake.reviews()[0])
        (path, body), = fake.statuses()
        self.assertTrue(path.endswith(f"/statuses/{SHA}"))
        self.assertEqual((body["state"], body["context"]), ("success", "apiary/review"))
        self.assertEqual(body["target_url"], META["run_url"])
        self.assertEqual(fake.labels_touched(), [])
        self.assertEqual({m for m, _, _ in fake.writes}, {"POST"})

    def test_the_run_is_recorded_as_a_review_on_the_pull_request(self):
        fake = FakeGitHub()
        post(fake, result())
        record_text, = records(fake)
        self.assertIn("`review` run ended **pass**", record_text)
        self.assertTrue(any(p.endswith("/issues/7/comments") for m, p, b in fake.writes))

    def test_a_blocker_fails_the_status_and_bounces_the_record(self):
        fake = FakeGitHub()
        post(fake, result(answer(verdict="approve", findings=[{"severity": "blocker", "path": "assets/js/search.js", "line": 2, "text": "Breaks search."}])))
        self.assertEqual(fake.statuses()[0][1]["state"], "failure")
        self.assertIn("**request-changes**", fake.reviews()[0])
        self.assertIn("**bounce**", records(fake)[0])

    def test_a_bad_answer_posts_no_review_and_no_status_but_records_the_cost(self):
        for raw in (result(answer(verdict="lgtm")), "not json", result(is_error=True), result(ans={"verdict": "approve"})):
            fake = FakeGitHub()
            code, _ = post(fake, raw)
            self.assertEqual((fake.reviews(), fake.statuses()), ([], []), raw[:30])
            self.assertIn("**error**", records(fake)[0])
            self.assertEqual(code, 0)

    def test_new_commits_while_the_worker_ran_discard_the_review(self):
        fake = FakeGitHub(moved_to="c" * 40)
        fake.reads.append(0)  # the worker has run: the pull request is now at a new commit
        post(fake, result())
        self.assertEqual((fake.reviews(), fake.statuses()), ([], []))
        self.assertIn("new commits", records(fake)[0])

    def test_a_pr_that_is_no_longer_eligible_is_not_reviewed(self):
        fake = FakeGitHub(pr(draft=True))
        post(fake, result())
        self.assertEqual((fake.reviews(), fake.statuses()), ([], []))
        self.assertIn("draft", records(fake)[0])

    def test_findings_about_unchanged_files_are_dropped_by_the_poster(self):
        fake = FakeGitHub()
        post(fake, result(answer(findings=[{"severity": "blocker", "path": "other.py", "line": 1, "text": "Wrong."}])))
        self.assertEqual(fake.statuses()[0][1]["state"], "success")
        self.assertIn("1 finding(s)", fake.reviews()[0])

    def test_changes_suggested_is_never_a_green_status(self):
        fake = FakeGitHub()
        post(fake, result(answer(verdict="approve-with-changes", findings=[{"severity": "should-fix", "path": "assets/js/search.js", "line": 1, "text": "Handle empty."}])))
        self.assertEqual(fake.statuses()[0][1]["state"], "pending")

    def test_a_pr_that_cannot_be_read_is_recorded_not_a_crash(self):
        fake = FakeGitHub()
        original = fake.request
        def flaky(method, path, body=None, allow=()):
            if method == "GET" and path.endswith("/pulls/7"):
                raise GitHubError("GET pulls returned 403")
            return original(method, path, body, allow)
        fake.request = flaky
        code, log = post(fake, result())
        self.assertEqual((fake.reviews(), fake.statuses()), ([], []))
        self.assertIn("could not be read", records(fake)[0])

    def test_a_blocker_on_a_renamed_files_old_name_counts(self):
        fake = FakeGitHub(files=[changed("new.js", status="renamed", previous_filename="old.js")])
        post(fake, result(answer(findings=[{"severity": "blocker", "path": "old.js", "line": 1, "text": "Lost a check."}])))
        self.assertEqual(fake.statuses()[0][1]["state"], "failure")

    def test_a_cut_off_diff_cannot_be_approved(self):
        fake = FakeGitHub(files=[changed(patch=None)])
        post(fake, result())
        self.assertIn("**approve-with-changes**", fake.reviews()[0])
        self.assertIn("Part of the diff was not shown", fake.reviews()[0])
        self.assertEqual(fake.statuses()[0][1]["state"], "pending")

    def test_a_retry_does_not_post_the_review_twice_even_on_a_later_attempt(self):
        fake = FakeGitHub()
        post(fake, result())
        first = fake.reviews()[0]
        for url in (META["run_url"], META["run_url"] + "/attempts/2"):
            retry = FakeGitHub(comments={5: [], 7: [{"user": {"login": "github-actions[bot]"}, "body": first}]})
            post(retry, result(), dict(META, run_url=url))
            self.assertEqual(retry.reviews(), [])
            self.assertEqual(len(retry.statuses()), 1)  # the status is set again, harmlessly

    def test_another_run_or_commit_does_not_count_as_this_one(self):
        other = lambda marker: {"user": {"login": "github-actions[bot]"}, "body": marker}
        for marker in (f"<!-- apiary-review run=https://github.com/{REPO}/actions/runs/95 head={SHA} -->",
                       f"<!-- apiary-review run={META['run_url']} head={'c' * 40} -->"):
            fake = FakeGitHub(comments={5: [], 7: [other(marker)]})
            post(fake, result())
            self.assertEqual(len(fake.reviews()), 1, marker)

    def test_a_strangers_copy_of_the_marker_does_not_block_posting(self):
        forged = {"user": {"login": "stranger"}, "body": f"<!-- apiary-review run={META['run_url']} head={SHA} -->"}
        fake = FakeGitHub(comments={5: [], 7: [forged]})
        post(fake, result())
        self.assertEqual(len(fake.reviews()), 1)

    def test_a_failed_status_is_an_error_but_the_run_is_still_recorded(self):
        fake = FakeGitHub(fail_status=True)
        code, log = post(fake, result())
        self.assertEqual(code, 2)
        self.assertIn("partly posted", log)
        self.assertIn("**error**", records(fake)[0])

    def test_the_board_is_left_alone(self):
        fake = FakeGitHub()
        _, log = post(fake, result())
        self.assertIn("per issue", log)
        self.assertNotIn("Board updated", log)


class Main(unittest.TestCase):
    def env(self, number=7):
        path = os.path.join(tempfile.mkdtemp(), "event.json")
        with open(path, "w") as f:
            json.dump({"pull_request": {"number": number}}, f)
        return {"GITHUB_EVENT_PATH": path, "GITHUB_REPOSITORY": REPO, "GH_TOKEN": "t", "GITHUB_RUN_ID": "9",
                "GITHUB_RUN_ATTEMPT": "2", "APIARY_RESULT": "x"}

    def test_the_run_link_names_the_attempt(self):
        self.assertTrue(review_poster.review_reader.GitHub)  # imported for the real jobs
        self.assertEqual(review_poster.triage_poster.run_url(REPO, self.env()), META["run_url"] + "/attempts/2")

    def test_a_missing_event_is_a_clean_error(self):
        self.assertEqual(review_poster.main({"GITHUB_EVENT_PATH": "/nonexistent"}), 2)
        self.assertEqual(review_reader.main(["prepare"], {"GITHUB_EVENT_PATH": "/nonexistent"}), 2)
        self.assertEqual(review_reader.main(["nope"], {}), 2)


if __name__ == "__main__":
    unittest.main()
