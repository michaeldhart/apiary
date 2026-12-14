"""Tests for the run record adapter, with a fake GitHub that records what would be changed."""
import base64
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("GATEKEEPER_DIR", os.path.join(HERE, "..", "actions", "gatekeeper")))
sys.path.insert(0, os.environ.get("RUNRECORD_DIR", os.path.join(HERE, "..", "actions", "runrecord")))

import record  # noqa: E402
import runrecord  # noqa: E402
from gatekeeper import GitHubError  # noqa: E402

REPO = "owner/hive"
PROJECT = {"owner": "owner", "number": 1}
CONFIG = {"approvers": ["owner"], "automation": ["github-actions[bot]"], "project": PROJECT}
FIELDS = [{"id": "F_cost", "name": "Cost", "dataType": "NUMBER"}, {"id": "F_runs", "name": "Runs", "dataType": "NUMBER"},
          {"id": "F_link", "name": "Run link", "dataType": "TEXT"}, {"id": "F_t", "name": "Title", "dataType": "TITLE"},
          {}]


def run_url(n):
    return f"https://github.com/{REPO}/actions/runs/{n}"


def make(n=100, **changes):
    raw = {"schema": 1, "hive": REPO, "issue": 5, "station": "triage", "run_url": run_url(n),
           "started": "2026-01-01T10:00:00Z", "ended": "2026-01-01T10:02:00Z", "exit": "pass", "billing": "api",
           "model": "m", "config": "c", "turns": 3,
           "tokens": {"input": 10, "output": 20, "cache_read": 0, "cache_write": 0}, "cost_usd": 0.25, "note": None}
    raw.update(changes)
    return record.validate(raw)


def comment_of(rec, author="github-actions[bot]"):
    return {"user": {"login": author}, "body": record.render(rec, record.totals([rec]))}


class FakeGitHub:
    def __init__(self, comments=(), config=CONFIG, fields=FIELDS, project=True, fail_on=None, kind="repo"):
        self.comments, self.config, self.fields, self.has_project = list(comments), config, fields, project
        self.fail_on, self.kind = fail_on, kind
        self.posts, self.calls, self.comment_pages = [], [], []

    def request(self, method, path, body=None, allow=()):
        if method == "GET" and path.endswith("/contents/.apiary/hive.json"):
            if self.config is None:
                return None
            text = self.config if isinstance(self.config, str) else json.dumps(self.config)
            return {"content": base64.b64encode(text.encode()).decode()}
        if method == "GET" and "/comments" in path:
            self.comment_pages.append(path)
            page = int(path.rsplit("page=", 1)[1])
            return self.comments[(page - 1) * 100: page * 100]
        if self.fail_on == "post":
            raise GitHubError("POST failed")
        self.posts.append((method, path, body))
        return {}

    def graphql(self, query, variables):
        self.calls.append((query, variables))
        if self.fail_on == "graphql":
            raise GitHubError("GraphQL: boom")
        if "repository(owner" in query:
            return {"repository": {"issue": {"id": "ISSUE_ID"}}}
        if "projectV2(number" in query:
            return {"repositoryOwner": {"projectV2": {"id": "PROJECT_ID", "fields": {"nodes": self.fields}}}
                    if self.has_project else {"projectV2": None}}
        if "addProjectV2ItemById" in query:
            return {"addProjectV2ItemById": {"item": {"id": "ITEM_ID"}}}
        return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": "ITEM_ID"}}}

    def sets(self):
        return {v["field"]: v["value"] for q, v in self.calls if "updateProjectV2ItemFieldValue" in q}


def run(fake, rec=None, board="default", **kw):
    lines = []
    project = (FakeGitHub(**kw) if board == "default" else board)
    code = runrecord.run(fake, project, REPO, rec or make(), log=lines.append)
    return code, "\n".join(lines), project


class Posting(unittest.TestCase):
    def test_a_new_record_is_posted_as_a_comment_on_its_issue(self):
        fake = FakeGitHub()
        code, _, _ = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual([(m, p) for m, p, _ in fake.posts], [("POST", "/repos/owner/hive/issues/5/comments")])
        self.assertEqual(record.parse_comment(fake.posts[0][2]["body"]), make())

    def test_the_posted_comment_counts_earlier_runs_on_the_issue(self):
        fake = FakeGitHub([comment_of(make(1, cost_usd=1.0))])
        run(fake, make(2, cost_usd=0.5))
        self.assertIn("This issue so far: 2 runs, $1.50", fake.posts[0][2]["body"])

    def test_the_same_record_is_not_posted_twice(self):
        rec = make()
        fake = FakeGitHub([comment_of(rec)])
        code, out, board = run(fake, rec)
        self.assertEqual(code, 0)
        self.assertEqual(fake.posts, [])
        self.assertIn("already has", out)
        self.assertEqual(board.sets()["F_runs"], {"number": 1})  # the board is still brought up to date

    def test_a_changed_report_of_the_same_run_is_posted_and_replaces_it(self):
        fake = FakeGitHub([comment_of(make(cost_usd=1.0))])
        _, _, board = run(fake, make(cost_usd=2.0))
        self.assertEqual(len(fake.posts), 1)
        self.assertEqual(board.sets()["F_runs"], {"number": 1})
        self.assertEqual(board.sets()["F_cost"], {"number": 2.0})

    def test_an_older_version_reported_again_is_posted_so_the_latest_comment_matches_the_totals(self):
        a, a2 = make(cost_usd=1.0), make(cost_usd=2.0)
        fake = FakeGitHub([comment_of(a), comment_of(a2)])
        _, _, board = run(fake, a)
        self.assertEqual(len(fake.posts), 1)
        self.assertEqual(board.sets()["F_cost"], {"number": 1.0})

    def test_the_latest_version_reported_again_is_not_posted(self):
        a, a2 = make(cost_usd=1.0), make(cost_usd=2.0)
        fake = FakeGitHub([comment_of(a), comment_of(a2)])
        run(fake, a2)
        self.assertEqual(fake.posts, [])

    def test_comments_after_the_first_page_are_read(self):
        filler = [{"user": {"login": "someone"}, "body": "hi"}] * 100
        fake = FakeGitHub(filler + [comment_of(make(1, cost_usd=1.0))])
        run(fake, make(2, cost_usd=0.5))
        self.assertEqual(len(fake.comment_pages), 2)
        self.assertIn("2 runs, $1.50", fake.posts[0][2]["body"])

    def test_a_record_for_another_hive_is_refused(self):
        fake = FakeGitHub()
        lines = []
        code = runrecord.run(fake, None, "owner/other", make(), log=lines.append)
        self.assertEqual(code, 2)
        self.assertEqual(fake.posts, [])

    def test_a_failed_post_is_an_error(self):
        with self.assertRaises(GitHubError):
            run(FakeGitHub(fail_on="post"))


class Trust(unittest.TestCase):
    def test_records_from_strangers_are_ignored(self):
        fake = FakeGitHub([comment_of(make(1, cost_usd=99.0), author="stranger")])
        _, _, board = run(fake, make(2, cost_usd=0.5))
        self.assertIn("1 run, $0.50", fake.posts[0][2]["body"])
        self.assertEqual(board.sets()["F_cost"], {"number": 0.5})

    def test_ignored_records_are_reported_so_a_misconfigured_identity_is_noticed(self):
        fake = FakeGitHub([comment_of(make(1), author="github-actions[bot]-not-listed")])
        _, out, _ = run(fake)
        self.assertIn("::warning::1 run record comment(s)", out)
        _, quiet, _ = run(FakeGitHub([comment_of(make(1))]), make(2))
        self.assertNotIn("ignored", quiet)

    def test_a_stranger_cannot_suppress_a_record_by_posting_a_copy(self):
        rec = make()
        fake = FakeGitHub([comment_of(rec, author="stranger")])
        run(fake, rec)
        self.assertEqual(len(fake.posts), 1)

    def test_records_from_the_approver_and_the_factory_count(self):
        fake = FakeGitHub([comment_of(make(1, cost_usd=1.0), "owner"), comment_of(make(2, cost_usd=1.0), "github-actions[bot]")])
        run(fake, make(3, cost_usd=1.0))
        self.assertIn("3 runs, $3.00", fake.posts[0][2]["body"])

    def test_records_for_another_issue_or_hive_are_ignored(self):
        other_issue = make(1, issue=6, cost_usd=50.0)
        other_hive = record.validate({**json.loads(json.dumps(make(2).to_json())), "hive": "owner/other",
                                      "run_url": "https://github.com/owner/other/actions/runs/2"})
        fake = FakeGitHub([comment_of(other_issue), comment_of(other_hive)])
        run(fake, make(3, cost_usd=1.0))
        self.assertIn("1 run, $1.00", fake.posts[0][2]["body"])

    def test_a_comment_that_only_looks_like_a_record_is_ignored(self):
        fake = FakeGitHub([{"user": {"login": "owner"}, "body": record.COMMENT_MARKER + "\nno data here"},
                           {"user": None, "body": None}])
        code, _, _ = run(fake)
        self.assertEqual(code, 0)
        self.assertIn("1 run,", fake.posts[0][2]["body"])


class Board(unittest.TestCase):
    def test_the_board_gets_cost_runs_and_the_latest_run_link(self):
        fake = FakeGitHub([comment_of(make(1, cost_usd=1.0))])
        _, out, board = run(fake, make(2, cost_usd=0.5, ended="2026-01-01T11:00:00Z"))
        self.assertEqual(board.sets(), {"F_cost": {"number": 1.5}, "F_runs": {"number": 2},
                                        "F_link": {"text": run_url(2)}})
        self.assertIn("Board updated", out)

    def test_the_board_item_is_added_for_the_issue_in_the_configured_project(self):
        _, _, board = run(FakeGitHub())
        added = [v for q, v in board.calls if "addProjectV2ItemById" in q]
        self.assertEqual(added, [{"project": "PROJECT_ID", "content": "ISSUE_ID"}])
        looked_up = [v for q, v in board.calls if "projectV2(number" in q]
        self.assertEqual(looked_up, [{"owner": "owner", "number": 1}])
        updates = [v for q, v in board.calls if "updateProjectV2ItemFieldValue" in q]
        self.assertTrue(all(v["project"] == "PROJECT_ID" and v["item"] == "ITEM_ID" for v in updates))

    def test_the_project_number_comes_from_the_config(self):
        fake = FakeGitHub(config={**CONFIG, "project": {"owner": "elsewhere", "number": 7}})
        _, _, board = run(fake)
        self.assertEqual([v for q, v in board.calls if "projectV2(number" in q], [{"owner": "elsewhere", "number": 7}])

    def test_issue_ids_come_from_the_repository_token_and_the_board_from_the_project_token(self):
        fake = FakeGitHub()
        _, _, board = run(fake)
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("repository(owner", fake.calls[0][0])
        self.assertFalse(any("repository(owner" in q for q, _ in board.calls))

    def test_cost_is_left_alone_when_no_run_reported_one(self):
        _, _, board = run(FakeGitHub(), make(cost_usd=None))
        self.assertNotIn("F_cost", board.sets())
        self.assertEqual(board.sets()["F_runs"], {"number": 1})

    def test_a_missing_token_is_a_warning_and_the_record_is_still_saved(self):
        fake = FakeGitHub()
        code, out, _ = run(fake, board=None)
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.posts), 1)
        self.assertIn("::warning::", out)
        self.assertIn("no project token", out)

    def test_a_record_that_says_no_board_writes_none_and_does_not_even_read_the_config_for_it(self):
        fake, project = FakeGitHub(), FakeGitHub()
        lines = []
        code = runrecord.run(fake, project, REPO, make(), log=lines.append, board=False)
        self.assertEqual((code, project.calls, len(fake.posts)), (0, [], 1))
        self.assertIn("per issue", "\n".join(lines))

    def test_no_project_in_the_config_means_no_board_calls(self):
        fake = FakeGitHub(config={"approvers": ["owner"], "automation": ["github-actions[bot]"]})
        code, out, board = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual(board.calls, [])
        self.assertEqual(len(fake.posts), 1)

    def test_a_board_failure_is_a_warning_not_a_failure(self):
        fake = FakeGitHub()
        code, out, _ = run(fake, fail_on="graphql")
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.posts), 1)
        self.assertIn("::warning::The run record is saved, but the board was not updated", out)

    def test_a_bad_board_entry_in_the_config_is_a_warning_after_the_record_is_saved(self):
        fake = FakeGitHub(config={**CONFIG, "project": {"owner": 1, "number": 1}})
        code, out, _ = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.posts), 1)
        self.assertIn("::warning::The run record is saved", out)

    def test_an_odd_reply_from_the_board_is_a_warning(self):
        class Odd(FakeGitHub):
            def graphql(self, query, variables):
                return None if "projectV2(number" in query else super().graphql(query, variables)
        code, out, _ = run(FakeGitHub(), board=Odd())
        self.assertEqual(code, 0)
        self.assertIn("::warning::The run record is saved", out)

    def test_a_missing_board_is_a_warning(self):
        code, out, _ = run(FakeGitHub(), project=False)
        self.assertEqual(code, 0)
        self.assertIn("not found", out)

    def test_a_missing_or_mistyped_field_is_a_warning_and_nothing_is_written(self):
        for fields in ([f for f in FIELDS if f.get("name") != "Runs"],
                       [{**f, "dataType": "TEXT"} if f.get("name") == "Cost" else f for f in FIELDS]):
            _, out, board = run(FakeGitHub(), fields=fields)
            self.assertIn("::warning::", out)
            self.assertEqual(board.sets(), {})

    def test_an_unneeded_cost_field_does_not_block_the_board(self):
        fields = [f for f in FIELDS if f.get("name") != "Cost"]
        _, out, board = run(FakeGitHub(), make(cost_usd=None), fields=fields)
        self.assertEqual(board.sets()["F_runs"], {"number": 1})

    def test_project_config_is_checked(self):
        for bad in ({"owner": "o"}, {"owner": "o", "number": 0}, {"owner": "o", "number": True},
                    {"owner": "", "number": 1}, "board", 7):
            fake = FakeGitHub(config={"approvers": ["owner"], "project": bad})
            with self.assertRaises(GitHubError, msg=str(bad)):
                runrecord.load_project(fake, REPO)
        self.assertIsNone(runrecord.load_project(FakeGitHub(config=None), REPO))
        with self.assertRaises(GitHubError):
            runrecord.load_project(FakeGitHub(config="{not json"), REPO)


class Main(unittest.TestCase):
    def env(self, data, **extra):
        path = os.path.join(tempfile.mkdtemp(), "record.json")
        with open(path, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return {"APIARY_RECORD": path, "GH_TOKEN": "t", "GITHUB_REPOSITORY": REPO, **extra}

    def test_an_invalid_record_file_is_an_error(self):
        for data in (json.dumps({**make().to_json(), "cost_usd": -1}), "{not json", "[]"):
            self.assertEqual(runrecord.main(self.env(data)), 2)

    def test_a_missing_record_file_or_token_is_an_error(self):
        self.assertEqual(runrecord.main({"APIARY_RECORD": "/nonexistent", "GH_TOKEN": "t", "GITHUB_REPOSITORY": REPO}), 2)
        env = self.env(make().to_json())
        del env["GH_TOKEN"]
        self.assertEqual(runrecord.main(env), 2)

    def test_main_uses_a_separate_client_for_the_project_token(self):
        made = []
        original = runrecord.GitHub

        class Spy:
            def __init__(self, token, api):
                made.append(token)

            def request(self, *a, **k):
                raise GitHubError("stop here")

        runrecord.GitHub = Spy
        try:
            code = runrecord.main(self.env(make().to_json(), APIARY_PROJECT_TOKEN="proj"))
            self.assertEqual((code, made), (2, ["t", "proj"]))
            made.clear()
            runrecord.main(self.env(make().to_json()))
            self.assertEqual(made, ["t"])
        finally:
            runrecord.GitHub = original


if __name__ == "__main__":
    unittest.main()
