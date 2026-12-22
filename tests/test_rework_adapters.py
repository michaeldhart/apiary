"""Tests for the rework jobs: a fake GitHub, and real git repositories in temporary folders."""
import json
import os
import tempfile
import unittest

from test_build_adapters import (BODY, HISTORY, ISSUE_SHA, REPO, FakeGitHub, Checkout, comment, issue, result, sh, answer,
                                 event, pr, RUN)
import build_reader  # noqa: E402
import rework  # noqa: E402
import rework_poster  # noqa: E402
import rework_reader  # noqa: E402

BRANCH = "apiary/issue-5-run-7"
BUILT = [event(5, "apiary:building", "github-actions[bot]"), event(5, "apiary:plan-approved", "github-actions[bot]", added=False),
         event(6, "apiary:verifying", "github-actions[bot]"), event(6, "apiary:building", "github-actions[bot]", added=False)]
LABELS = ("apiary:verifying", "risk:R1", "type:bug")
OPENED, ASKED = "2026-01-01T10:06:00Z", "2026-01-01T11:00:00Z"
COMMAND = "/apiary rework +README.md move the card"


class Fake(FakeGitHub):
    """The build fake, plus the pull request, its comments, its review comments and the comparison."""

    def __init__(self, head, command=None, labels=LABELS, talk=(), lines=(), changed=("assets/js/search.js",), draft=False,
                 history=None, pull=None, **kw):
        kw.setdefault("prs", [pr(repo=REPO, created=OPENED)])
        super().__init__(issue(labels=labels), history=history or HISTORY + BUILT, **kw)
        self.command = command or comment(COMMAND, user="owner", created=ASKED)
        self.command.setdefault("issue_url", f"https://api.github.com/repos/{REPO}/issues/12")
        self.talk, self.lines, self.changed, self.queries = list(talk), list(lines), changed, []
        self.head_message = "first build"
        self.pull = {"state": "open", "draft": draft, "node_id": "PR_x", "created_at": OPENED,
                     "user": {"login": "github-actions[bot]"},
                     "head": {"ref": BRANCH, "sha": head, "repo": {"full_name": REPO}},
                     "base": {"ref": "main", "repo": {"default_branch": "main"}}}
        self.pull.update(pull or {})

    def request(self, method, path, body=None, allow=()):
        if method == "GET" and "/issues/comments/" in path:
            return self.command
        if method == "GET" and "/issues/12/comments" in path:
            return self.talk
        if method == "GET" and "/pulls/12/comments" in path:
            return self.lines
        if method == "GET" and path.endswith("/pulls/12"):
            return self.pull
        if method == "GET" and "/commits/" in path:
            return {"commit": {"message": self.head_message}}
        if method == "GET" and "/compare/" in path:
            return {"files": [{"filename": f} for f in self.changed]}
        return super().request(method, path, body, allow)

    def graphql(self, query, variables):
        if "convertPullRequestToDraft" in query:
            self.queries.append(variables)
            return {}
        return super().graphql(query, variables)


def checkout(test):
    """A checkout sitting on the pull request's head: main plus one factory commit."""
    c = Checkout(test)
    c.write("assets/js/search.js", "a\nb\nfirst build\n")
    sh("commit", "-qam", "first build", cwd=c.work)
    sh("push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}", cwd=c.work)
    c.base = sh("rev-parse", "HEAD", cwd=c.work).decode().strip()
    return c


def good_edit(c):
    c.write("assets/js/search.js", "a\nb\nfirst build\nreworked\n")
    c.write("README.md", "hello\nagain\n")


def meta(c):
    return {"run_url": RUN, "issue_sha": ISSUE_SHA, "base_sha": c.base, "started": "2026-01-01T11:01:00Z",
            "ended": "2026-01-01T11:02:00Z", "model": "m", "billing": "subscription", "config": "x"}


class Eligibility(unittest.TestCase):
    HEAD = "h" * 40

    def why(self, fake):
        return rework_reader.eligibility(fake, REPO, 12, 99, rework_reader.gatekeeper.load_config(fake, REPO), wait=0)[0]

    def test_an_approved_unchanged_plan_and_an_approvers_command_are_eligible(self):
        why, details = rework_reader.eligibility(Fake(self.HEAD), REPO, 12, 99,
                                                 rework_reader.gatekeeper.load_config(Fake(self.HEAD), REPO), wait=0)
        self.assertIsNone(why)
        self.assertEqual((details["number"], details["extra"], details["feedback"], details["head"]),
                         (5, ("README.md",), "move the card", self.HEAD))

    def test_each_rule_stops_it(self):
        cases = {
            "only an approver": Fake(self.HEAD, command=comment(COMMAND, user="stranger", created=ASKED)),
            "edited after": Fake(self.HEAD, command=comment(COMMAND, user="owner", created=ASKED, updated="2026-01-01T12:00:00Z")),
            "not a comment on this": Fake(self.HEAD, command={**comment(COMMAND, user="owner", created=ASKED),
                                                              "issue_url": "https://x/issues/13"}),
            "not a rework command": Fake(self.HEAD, command=comment("looks good", user="owner", created=ASKED)),
            "cannot be read": Fake(self.HEAD, command=comment("/apiary rework +../x y", user="owner", created=ASKED)),
            "not open": Fake(self.HEAD, pull={"state": "closed"}),
            "do not match": Fake(self.HEAD, labels=LABELS + ("apiary:blocked",),
                                 history=HISTORY + BUILT + [event(7, "apiary:blocked", "stranger")]),
            "caught up": Fake(self.HEAD, labels=LABELS + ("apiary:blocked",)),
            "3 reworks": Fake(self.HEAD, talk=[comment(rework.marker(i, "u")) for i in (1, 2, 3)]),
            "no plan": Fake(self.HEAD, comments=[]),
            "dependency or configuration": Fake(self.HEAD, changed=(".claude/settings.json",)),
            "too many files": Fake(self.HEAD, changed=tuple(f"f{i}" for i in range(300))),
            "no feedback": Fake(self.HEAD, command=comment("/apiary rework", user="owner", created=ASKED)),
            "edited after it was approved": Fake(self.HEAD, edit={"repository": {"issue": {
                "title": "Search is broken", "body": BODY, "lastEditedAt": "2026-01-01T10:30:00Z",
                "timelineItems": {"pageInfo": {"hasNextPage": False}, "nodes": []}}}}),
        }
        for words, fake in cases.items():
            self.assertIn(words, self.why(fake) or "", words)

    def test_a_command_is_refused_before_the_issue_reaches_a_pull_request(self):
        fake = Fake(self.HEAD, labels=("apiary:plan-approved",), history=HISTORY, prs=[])
        self.assertIn("not apiary:verifying", self.why(fake))

    def test_line_comments_count_from_the_last_command_carried_out(self):
        line = {**comment("too wide", user="owner", created="2026-01-01T10:30:00Z"), "path": "a.js", "line": 3}
        fake = Fake(self.HEAD, command=comment("/apiary rework", user="owner", created=ASKED), lines=[line])
        self.assertIsNone(self.why(fake))
        earlier = {**comment("/apiary rework", user="owner", created="2026-01-01T10:20:00Z"), "id": 1}
        fake.talk = [earlier, comment(rework.marker(1, "u"), created="2026-01-01T10:45:00Z")]
        self.assertIsNone(self.why(fake))   # written while rework 1 ran, so still unread
        earlier["created_at"] = "2026-01-01T10:40:00Z"
        self.assertIn("no feedback", self.why(fake))

    def test_a_retry_after_the_push_still_sees_the_line_notes(self):
        line = {**comment("too wide", user="owner", created="2026-01-01T10:30:00Z"), "path": "a.js", "line": 3}
        own = {**comment("/apiary rework", user="owner", created=ASKED), "id": 99}
        fake = Fake(self.HEAD, command=own, lines=[line], talk=[own, comment(rework.marker(99, "u"), created="2026-01-01T11:05:00Z")])
        config = rework_reader.gatekeeper.load_config(fake, REPO)
        why, details = rework_reader.eligibility(fake, REPO, 12, 99, config, pushed=True, wait=0)
        self.assertIsNone(why)
        self.assertEqual(len(details["notes"]), 1)

    def test_a_command_whose_commit_is_on_the_branch_is_not_repeated(self):
        fake = Fake(self.HEAD)
        fake.head_message = "Rework #5: x\n\nApiary-Rework-Command: 99"
        self.assertIn("already on the branch", self.why(fake))


class Check(unittest.TestCase):
    def test_it_gives_the_head_to_check_out_or_the_reason(self):
        self.assertEqual(rework_reader.check(Fake("abc"), REPO, 12, 99, log=lambda *a: None), {"run": True, "head_sha": "abc"})
        out = rework_reader.check(Fake("abc", pull={"state": "closed"}), REPO, 12, 99, log=lambda *a: None)
        self.assertEqual(out["run"], False)
        self.assertIn("not open", out["refusal"])
        self.assertEqual(rework_reader.check(None, REPO, 12, 99, switch="off", log=lambda *a: None), {"run": False})

    def test_prepare_writes_a_prompt_only_on_the_pull_requests_head(self):
        c = checkout(self)
        with tempfile.NamedTemporaryFile("r") as f:
            ran, out = rework_reader.prepare(Fake(c.base), REPO, 12, 99, prompt_file=f.name, cwd=c.work, log=lambda *a: None)
            self.assertTrue(ran)
            self.assertEqual(out["base_sha"], c.base)
            self.assertIn("move the card", f.read())
        with self.assertRaises(rework_reader.GitHubError):
            rework_reader.prepare(Fake("0" * 40), REPO, 12, 99, cwd=c.work, log=lambda *a: None)


class Poster(unittest.TestCase):
    def go(self, fake, c, edit=good_edit, ans=None, patch=None, refusal="", m=None):
        data = patch if patch is not None else (c.patch_of(edit) if edit else b"")
        import build
        code = rework_poster.run(fake, None, REPO, 12, 99, result(ans), build.pack(data) if data else "", len(data),
                                 m or meta(c), c.work, refusal, log=lambda *a: None)
        return code

    def head(self, c):
        return sh("ls-remote", "origin", f"refs/heads/{BRANCH}", cwd=c.work).decode().split()[0]

    def test_a_good_rework_adds_one_commit_and_returns_the_pull_request_to_draft(self):
        c = checkout(self)
        fake = Fake(c.base)
        self.assertEqual(self.go(fake, c), 0)
        self.assertEqual(sh("rev-parse", self.head(c) + "^", cwd=c.work).decode().strip(), c.base)
        self.assertEqual(c.origin_show(BRANCH, "README.md"), "hello\nagain\n")
        self.assertEqual(fake.queries, [{"id": "PR_x"}])
        self.assertEqual(fake.labels_added(), ["apiary:building", "apiary:verifying"])
        self.assertEqual(fake.labels_removed(), ["apiary:building", "apiary:verifying", "apiary:verifying", "apiary:building"])
        self.assertTrue(any(b.startswith(rework.marker(99, RUN)) for b in fake.posted()))

    def test_a_file_the_approver_did_not_add_stops_it_and_changes_nothing(self):
        c = checkout(self)
        fake = Fake(c.base, command=comment("/apiary rework move it", user="owner", created=ASKED))
        self.assertEqual(self.go(fake, c), 0)
        self.assertEqual(self.head(c), c.base)
        self.assertEqual((fake.labels_added(), fake.labels_removed(), fake.queries), ([], [], []))
        self.assertTrue(any("nothing new was pushed" in b and "README.md" in b for b in fake.posted()))

    def test_a_branch_that_moved_is_not_written_over(self):
        c = checkout(self)
        data = c.patch_of(good_edit)
        other = sh("commit-tree", c.base + "^{tree}", "-p", c.base, "-m", "by hand", cwd=c.work).decode().strip()
        sh("push", "-q", "origin", f"{other}:refs/heads/{BRANCH}", cwd=c.work)
        fake = Fake(c.base)
        self.go(fake, c, patch=data)
        self.assertEqual(self.head(c), other)
        self.assertEqual(fake.labels_added(), [])
        self.assertTrue(any("moved" in b for b in fake.posted()))

    def test_a_command_edited_during_the_run_discards_the_work(self):
        c = checkout(self)
        fake = Fake(c.base, command=comment(COMMAND, user="owner", created=ASKED, updated="2026-01-01T11:01:30Z"))
        self.go(fake, c)
        self.assertEqual(self.head(c), c.base)
        self.assertTrue(any("edited" in b for b in fake.posted()))

    def test_a_retry_after_the_push_finishes_without_pushing_again(self):
        c = checkout(self)
        data = c.patch_of(good_edit)
        self.go(Fake(c.base), c, patch=data)
        pushed = self.head(c)
        sh("checkout", "-q", "--detach", c.base, cwd=c.work)
        again = Fake(pushed, draft=True, talk=[comment(rework.marker(99, RUN))])
        self.assertEqual(self.go(again, c, patch=data), 0)
        self.assertEqual(self.head(c), pushed)
        self.assertEqual(again.labels_added()[-1], "apiary:verifying")
        self.assertFalse(any(b.startswith("<!-- apiary-rework command") for b in again.posted()))

    def test_a_refusal_is_answered_for_an_approver_only(self):
        c = checkout(self)
        fake = Fake(c.base)
        self.go(fake, c, edit=None, refusal="the pull request is not open")
        self.assertTrue(any("not open" in b for b in fake.posted()))
        stranger = Fake(c.base, command=comment(COMMAND, user="stranger", created=ASKED))
        self.go(stranger, c, edit=None, refusal="only an approver can ask for a rework")
        self.assertEqual(stranger.writes, [])


class Labels(unittest.TestCase):
    """Replays what GitHub would record, so a half-finished attempt cannot leave the history behind the labels."""

    def final(self, state, present):
        labels, moves = {"apiary:" + p for p in present}, []

        class Hub:
            def request(self, method, path, body=None, allow=()):
                if method == "DELETE":
                    labels.discard(path.rsplit("/", 1)[1].replace("%3A", ":"))
                    return
                for name in body["labels"]:
                    if name not in labels:
                        labels.add(name)
                        moves.append(name[len("apiary:"):])

        rework_poster.move_labels(Hub(), "/x", state)
        return labels, (moves[-1] if moves else state)

    def test_every_half_finished_start_ends_in_verifying(self):
        for state, present in (("verifying", ["verifying"]), ("awaiting-approval", ["awaiting-approval"]),
                               ("building", ["building", "verifying"]), ("building", ["building"]),
                               ("verifying", ["verifying", "building"])):
            self.assertEqual(self.final(state, present), ({"apiary:verifying"}, "verifying"), (state, present))


class Gatekeeper(unittest.TestCase):
    def test_the_factory_goes_back_to_building_only_with_an_open_pull_request(self):
        rules = build_reader.rules
        config = rules.Config(approvers=["owner"], automation=["github-actions[bot]"])
        move = rules.Event("2026-01-02T00:00:00Z", True, "building", "github-actions[bot]")
        opened = rules.PullRequest("2026-01-01T00:00:00Z")
        self.assertIsNone(rules.evaluate("awaiting-approval", set(), move, [opened], config, {}))
        self.assertIn("open pull request", rules.evaluate("awaiting-approval", set(), move, [], config, {}))


if __name__ == "__main__":
    unittest.main()
