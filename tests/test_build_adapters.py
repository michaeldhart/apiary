"""Tests for the build adapters (reader and poster): a fake GitHub, and real git repositories in temporary folders."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for name, var in (("gatekeeper", "GATEKEEPER_DIR"), ("runrecord", "RUNRECORD_DIR"), ("triage", "TRIAGE_DIR"),
                  ("plan", "PLAN_DIR"), ("build", "BUILD_DIR")):
    sys.path.insert(0, os.environ.get(var, os.path.join(HERE, "..", "actions", name)))

import binding  # noqa: E402
import build  # noqa: E402
import build_poster  # noqa: E402
import build_reader  # noqa: E402
import plan  # noqa: E402
import record  # noqa: E402
from gatekeeper import GitHubError  # noqa: E402
from test_adapter import event, page, pr, pr_page  # noqa: E402

REPO = "owner/hive"
TIERS = [{"path": "_documents/**", "tier": "R3"}, {"path": "assets/js/**", "tier": "R1"}, {"path": ".github/workflows/**", "tier": "R3"}]
CONFIG = {"approvers": ["owner"], "automation": ["github-actions[bot]"], "tiers": TIERS}
CFG = build_reader.gatekeeper.rules.Config(approvers=["owner"], automation=["github-actions[bot]"])
build_reader.time = type("T", (), {"sleep": staticmethod(lambda s: None)})  # label history never needs waiting for in tests
PLAN_RUN = f"https://github.com/{REPO}/actions/runs/3"
RUN = f"https://github.com/{REPO}/actions/runs/9"
APPROVED_AT = "2026-01-01T10:04:00Z"
PLAN_AT = "2026-01-01T10:03:30Z"
HISTORY = [event(0, "apiary:detected", "owner"), event(1, "apiary:triaged", "github-actions[bot]"),
           event(1, "apiary:detected", "github-actions[bot]", added=False),
           event(2, "apiary:ready", "owner"), event(2, "apiary:triaged", "owner", added=False),
           event(3, "apiary:planned", "github-actions[bot]"), event(3, "apiary:ready", "github-actions[bot]", added=False),
           event(4, "apiary:plan-approved", "owner"), event(4, "apiary:planned", "owner", added=False)]
TITLE, BODY = "Search is broken", "It finds nothing."
ISSUE_SHA = binding.issue_digest(TITLE, BODY)
FILES = {"assets/js/search.js": "a\nb\n", "tests/search.test.js": None, "README.md": "hello\n"}


def issue(labels=("apiary:plan-approved", "risk:R1", "type:bug"), state="open", **extra):
    return {"number": 5, "title": TITLE, "body": BODY, "state": state, "user": {"login": "owner"},
            "labels": [{"name": n} for n in labels], **extra}


def edits(last_edited=None, renames=(), more=False, title=TITLE, body=BODY):
    return {"repository": {"issue": {"title": title, "body": body, "lastEditedAt": last_edited,
                                     "timelineItems": {"pageInfo": {"hasNextPage": more},
                                                       "nodes": [{"createdAt": r} for r in renames]}}}}


def plan_raw(**changes):
    base = {"verdict": "planned", "tier": "R1", "summary": "Index surnames.", "approach": ["Add surnames"],
            "files": [{"path": "assets/js/search.js", "change": "index surnames"},
                      {"path": "tests/search.test.js", "change": "new test"}],
            "tests_first": [{"file": "", "check": "Searching Parsons finds the person"}], "acceptance": ["A last name finds the person"],
            "rollback": "Revert.", "risks": [], "questions": [], "budget_turns": 10}
    base.update(changes)
    return base


def plan_body(raw=None, verdict_plan=None):
    decision = plan.decide(plan.validate(raw or plan_raw()), TIERS, "R1")
    return plan.render(decision, PLAN_RUN, ISSUE_SHA, binding.plan_digest(decision.plan.to_json()))


def comment(body, user="github-actions[bot]", created=PLAN_AT, updated=None):
    return {"user": {"login": user}, "body": body, "created_at": created, "updated_at": updated or created}


def answer(**changes):
    base = {"outcome": "done", "summary": "Indexed surnames.", "notes": ["One new test"], "ran": ["npm test: ok"],
            "acceptance": [{"item": "A last name finds the person", "evidence": "new test passes"}]}
    base.update(changes)
    return base


def result(ans=None, **changes):
    base = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 14, "total_cost_usd": 0.31,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
            "result": json.dumps(answer() if ans is None else ans)}
    base.update(changes)
    return json.dumps(base)


class FakeGitHub:
    def __init__(self, issue_=None, history=None, edit=None, comments=None, prs=None, pulls=None, config=CONFIG,
                 fail_on=(), lag=False):
        self.issue = issue_ or issue()
        names = [l["name"] for l in self.issue["labels"]]
        self.timeline = page(HISTORY[:3] if lag else (history if history is not None else HISTORY), names)
        self.edit, self.config, self.prs, self.pulls, self.fail_on = edit or edits(), config, prs or [], pulls or [], fail_on
        self.comments = [comment(plan_body())] if comments is None else list(comments)
        self.writes = []

    def request(self, method, path, body=None, allow=()):
        if method == "GET" and path.endswith("/contents/.apiary/hive.json"):
            return {"content": base64.b64encode(json.dumps(self.config).encode()).decode()}
        if method == "GET" and "/comments" in path:
            return self.comments
        if method == "GET" and "/pulls?head=" in path:
            return self.pulls
        if method == "GET" and path == f"/repos/{REPO}":
            return {"default_branch": "main"}
        if method == "GET" and "/issues/" in path:
            return self.issue
        for needle in self.fail_on:
            if needle in path:
                raise GitHubError(f"{method} {path} returned 403")
        self.writes.append((method, path, body))
        return {"number": 12} if path.endswith("/pulls") else {}

    def graphql(self, query, variables):
        if "RENAMED_TITLE_EVENT" in query:
            return self.edit
        if "closedByPullRequestsReferences" in query:
            return pr_page(self.prs)
        return self.timeline

    def posted(self, path_end="/comments"):
        return [b["body"] for m, p, b in self.writes if p.endswith(path_end) and m == "POST"]

    def labels_added(self):
        return [l for m, p, b in self.writes if p.endswith("/labels") and m == "POST" for l in b["labels"]]

    def labels_removed(self):
        return [p.rsplit("/", 1)[1].replace("%3A", ":") for m, p, b in self.writes if m == "DELETE"]

    def calls(self, needle):
        return [(m, p, b) for m, p, b in self.writes if needle in p]


# ---------------------------------------------------------------- real git

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def sh(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=ENV).stdout


_TEMPLATE = {}


def template():
    """An origin and a clone of it at one commit, built once per run and copied for each test (git is the slow part)."""
    if not _TEMPLATE:
        root = tempfile.mkdtemp()
        origin, work = os.path.join(root, "origin.git"), os.path.join(root, "work")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True, env=ENV)
        subprocess.run(["git", "clone", "-q", origin, work], check=True, capture_output=True, env=ENV)
        for path, text in FILES.items():
            if text is not None:
                os.makedirs(os.path.dirname(os.path.join(work, path)) or work, exist_ok=True)
                with open(os.path.join(work, path), "w") as f:
                    f.write(text)
        sh("add", "--all", cwd=work)
        sh("commit", "-q", "-m", "start", cwd=work)
        sh("push", "-q", "origin", "HEAD:main", cwd=work)
        _TEMPLATE.update(root=root, base=sh("rev-parse", "HEAD", cwd=work).decode().strip())
        unittest.addModuleCleanup(shutil.rmtree, root, True)
        unittest.addModuleCleanup(_TEMPLATE.clear)   # another test module builds its own, not one already deleted
    return _TEMPLATE


class Checkout:
    """An origin and a working clone of it at one commit, in a temporary folder."""

    def __init__(self, test):
        self.root = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.root, True)
        source = template()
        self.origin, self.work = os.path.join(self.root, "origin.git"), os.path.join(self.root, "work")
        shutil.copytree(os.path.join(source["root"], "origin.git"), self.origin)
        shutil.copytree(os.path.join(source["root"], "work"), self.work)
        sh("remote", "set-url", "origin", self.origin, cwd=self.work)
        self.base = source["base"]

    def write(self, path, text):
        full = os.path.join(self.work, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    def patch_of(self, edit):
        """The patch the reader would hand over after `edit(checkout)` changes the working tree; the tree is then reset."""
        edit(self)
        config = os.path.join(self.work, ".git", "config")
        saved = open(config).read()  # make_patch resets git's config, as it should in the reader's own job
        patch = build_reader.make_patch(self.work)
        with open(config, "w") as f:
            f.write(saved)
        sh("reset", "-q", "--hard", self.base, cwd=self.work)
        sh("clean", "-q", "-fd", cwd=self.work)
        return patch

    def origin_branches(self):
        return sh("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=self.origin).decode().split()

    def origin_show(self, branch, path):
        return sh("show", f"{branch}:{path}", cwd=self.origin).decode()


def good_edit(c):
    c.write("assets/js/search.js", "a\nb\nsurnames\n")
    c.write("tests/search.test.js", "test(surnames)\n")


def meta(c, **extra):
    return {"run_url": RUN, "started": "2026-01-01T11:00:00Z", "ended": "2026-01-01T11:01:00Z", "model": "claude-sonnet-5-5",
            "billing": "subscription", "config": "abc", "issue_sha": ISSUE_SHA, "base_sha": c.base, **extra}


class Eligibility(unittest.TestCase):
    def why(self, fake):
        return build_reader.eligibility(fake, REPO, 5, CFG, wait=0)

    def test_a_validly_approved_unchanged_plan_is_eligible(self):
        why, details = self.why(FakeGitHub())
        self.assertIsNone(why)
        self.assertEqual((details["tier"], details["approved_at"], details["plan"].budget_turns), ("R1", APPROVED_AT, 10))

    def test_other_states_are_not_built(self):
        moved = HISTORY + [event(5, "apiary:building", "github-actions[bot]"), event(5, "apiary:plan-approved", "github-actions[bot]", added=False)]
        blocked = HISTORY + [event(5, "apiary:blocked", "owner")]
        for labels, hist in ((("apiary:planned",), HISTORY[:7]), (("apiary:building",), moved),
                             (("apiary:plan-approved", "apiary:blocked"), blocked)):
            self.assertIn("not a valid apiary:plan-approved", self.why(FakeGitHub(issue(labels), history=hist))[0], labels)

    def test_another_state_label_beside_the_approval_blocks_the_build(self):
        hist = HISTORY + [event(5, "apiary:verifying", "stranger")]  # rejected by the replay, but still on the issue
        why = self.why(FakeGitHub(issue(("apiary:plan-approved", "apiary:verifying")), history=hist))[0]
        self.assertIn("not a valid apiary:plan-approved", why)

    def test_an_approval_from_a_stranger_is_not_valid(self):
        hist = HISTORY[:7] + [event(4, "apiary:plan-approved", "stranger"), event(4, "apiary:planned", "stranger", added=False)]
        self.assertIn("not a valid", self.why(FakeGitHub(history=hist))[0])

    def test_it_waits_for_the_gatekeeper_to_take_the_old_planned_label_off(self):
        # A live check: this run starts on the approval, and the gatekeeper removes `apiary:planned` a few seconds later.
        class Settling(FakeGitHub):
            reads = 0

            def graphql(self, query, variables):
                if "RENAMED_TITLE_EVENT" in query or "closedByPullRequestsReferences" in query:
                    return super().graphql(query, variables)
                self.reads += 1
                if self.reads <= 3:
                    return page(HISTORY[:8], ["apiary:planned", "apiary:plan-approved", "risk:R1", "type:bug"])
                return page(HISTORY, ["apiary:plan-approved", "risk:R1", "type:bug"])

        why, details = self.why(Settling())
        self.assertIsNone(why)
        self.assertEqual(details["tier"], "R1")

    def test_a_retry_does_not_wait_for_the_labels_it_expects(self):
        slept = []
        original = build_reader.gatekeeper.time.sleep
        build_reader.gatekeeper.time.sleep = slept.append
        try:
            hist = HISTORY + [event(5, "apiary:building", "github-actions[bot]")]
            fake = FakeGitHub(issue(("apiary:plan-approved", "apiary:building")), history=hist)
            build_reader.eligibility(fake, REPO, 5, CFG, wait=0, resume=True)
        finally:
            build_reader.gatekeeper.time.sleep = original
        self.assertEqual(slept, [])

    def test_it_gives_up_if_the_old_planned_label_never_goes(self):
        hist = HISTORY[:8]
        why = self.why(FakeGitHub(issue(("apiary:planned", "apiary:plan-approved")), history=hist))[0]
        self.assertIn("not a valid apiary:plan-approved", why)

    def test_pull_requests_and_closed_issues_are_skipped(self):
        self.assertIn("pull request", self.why(FakeGitHub(issue(pull_request={})))[0])
        self.assertIn("closed", self.why(FakeGitHub(issue(state="closed")))[0])

    def test_an_open_pull_request_that_already_closes_the_issue_blocks_a_second_build(self):
        self.assertIn("already closes", self.why(FakeGitHub(prs=[pr(created="2026-01-01T10:30:00Z")]))[0])

    def test_a_closed_unmerged_pull_request_does_not(self):
        self.assertIsNone(self.why(FakeGitHub(prs=[pr(created="2026-01-01T10:30:00Z", closed="2026-01-01T10:40:00Z")]))[0])

    def test_an_edit_after_approval_blocks_the_build(self):
        why = self.why(FakeGitHub(edit=edits(last_edited="2026-01-01T10:09:00Z")))[0]
        self.assertIn("edited after", why)
        self.assertIn("plan again", why)

    def test_an_edit_in_the_same_second_as_the_approval_blocks_it(self):
        self.assertIsNotNone(self.why(FakeGitHub(edit=edits(last_edited=APPROVED_AT)))[0])

    def test_a_rename_after_approval_or_too_many_renames_block_it(self):
        self.assertIn("title", self.why(FakeGitHub(edit=edits(renames=["2026-01-01T10:09:00Z"])))[0])
        self.assertIn("too many", self.why(FakeGitHub(edit=edits(more=True)))[0])

    def test_a_lagging_label_history_is_not_guessed_at(self):
        self.assertIn("caught up", self.why(FakeGitHub(lag=True))[0])

    def test_no_plan_comment_means_no_build(self):
        self.assertIn("no plan", self.why(FakeGitHub(comments=[]))[0])
        self.assertIn("no plan", self.why(FakeGitHub(comments=[comment("hello", user="owner")]))[0])

    def test_two_plan_comments_mean_no_build(self):
        two = [comment(plan_body()), comment(plan_body(), created="2026-01-01T10:03:40Z")]
        self.assertIn("several plan comments", self.why(FakeGitHub(comments=two))[0])

    def test_a_plan_comment_from_a_stranger_is_ignored_not_counted(self):
        fake = FakeGitHub(comments=[comment(plan_body(plan_raw(summary="Evil")), user="stranger"), comment(plan_body())])
        why, details = self.why(fake)
        self.assertIsNone(why)
        self.assertEqual(details["plan"].summary, "Index surnames.")

    def test_a_plan_comment_from_a_stranger_alone_is_no_plan(self):
        self.assertIn("no plan", self.why(FakeGitHub(comments=[comment(plan_body(), user="stranger")]))[0])

    def test_an_earlier_bounce_does_not_count_as_a_second_plan(self):
        bounce = plan_raw(verdict="needs-spec", questions=["Which page?"])
        fake = FakeGitHub(comments=[comment(plan_body(bounce), created="2026-01-01T10:00:30Z"), comment(plan_body())])
        self.assertIsNone(self.why(fake)[0])

    def test_a_plan_marker_comment_that_cannot_be_read_counts_and_stops_the_build(self):
        fake = FakeGitHub(comments=[comment("<!-- apiary-plan run=x -->\nbroken"), comment(plan_body())])
        self.assertIn("several", self.why(fake)[0])
        self.assertIn("cannot be read", self.why(FakeGitHub(comments=[comment("<!-- apiary-plan run=x -->\nbroken")]))[0])

    def test_an_edited_plan_comment_stops_the_build(self):
        fake = FakeGitHub(comments=[comment(plan_body(), updated="2026-01-01T10:03:45Z")])
        self.assertIn("edited after it was posted", self.why(fake)[0])

    def test_a_plan_posted_at_or_after_the_approval_stops_the_build(self):
        for at in (APPROVED_AT, "2026-01-01T10:05:00Z"):
            self.assertIn("at or after the approval", self.why(FakeGitHub(comments=[comment(plan_body(), created=at)]))[0])

    def test_a_plan_that_was_swapped_for_another_stops_the_build(self):
        data = plan.parse_recorded(plan_body())
        data["plan"]["files"][0]["path"] = "assets/js/evil.js"
        forged = plan_body().split("<!-- apiary-plan-data ")[0] + "<!-- apiary-plan-data " + json.dumps(data) + " -->"
        self.assertIn("no longer matches", self.why(FakeGitHub(comments=[comment(forged)]))[0])

    def test_a_plan_written_for_other_issue_text_stops_the_build(self):
        self.assertIn("not what the plan was written for", self.why(FakeGitHub(edit=edits(body="Different words")))[0])

    def test_comments_are_read_across_pages(self):
        fake = FakeGitHub(comments=[comment("x", user="owner")] * 100 + [comment(plan_body())])
        pages = []
        original = fake.request

        def paged(method, path, body=None, allow=()):
            if "/comments?" in path:
                n = int(path.split("&page=")[1])
                pages.append(n)
                return fake.comments[(n - 1) * 100:n * 100]
            return original(method, path, body, allow)
        fake.request = paged
        self.assertIsNone(self.why(fake)[0])
        self.assertEqual(pages, [1, 2])


class Prepare(unittest.TestCase):
    def go(self, fake, c, switch="", commands="Bash(npm test)\n"):
        path = os.path.join(c.root, "prompt.txt")
        lines = []
        original = build_reader.eligibility
        build_reader.eligibility = lambda g, r, n, cfg, wait=3.0, resume=False: original(g, r, n, cfg, wait=0, resume=resume)
        try:
            run, out = build_reader.prepare(fake, REPO, 5, switch, path, commands, c.work, lines.append)
        finally:
            build_reader.eligibility = original
        return run, out, path, lines

    def test_an_eligible_issue_gets_a_prompt_and_everything_the_poster_needs_to_check(self):
        c = Checkout(self)
        run, out, path, _ = self.go(FakeGitHub(), c)
        self.assertTrue(run)
        self.assertEqual((out["issue_sha"], out["base_sha"], out["max_turns"]), (ISSUE_SHA, c.base, 20))
        text = open(path).read()
        for part in ("assets/js/search.js", "Bash(npm test)", "Search is broken"):
            self.assertIn(part, text)

    def test_ineligible_issues_write_no_prompt(self):
        c = Checkout(self)
        for fake in (FakeGitHub(issue(("apiary:planned",)), history=HISTORY[:7]), FakeGitHub(issue(state="closed")),
                     FakeGitHub(edit=edits(last_edited="2026-01-01T10:09:00Z")), FakeGitHub(comments=[])):
            run, _, path, lines = self.go(fake, c)
            self.assertFalse(run)
            self.assertFalse(os.path.exists(path))
            self.assertIn("Skipping", lines[0])

    def test_the_off_switch_reads_nothing(self):
        c = Checkout(self)
        fake = FakeGitHub()
        fake.request = lambda *a, **k: self.fail("switched off")
        run, _, _, lines = self.go(fake, c, switch=" OFF")
        self.assertFalse(run)
        self.assertIn("switched off", lines[0])

    def test_a_checkout_that_a_setup_step_changed_is_refused(self):
        c = Checkout(self)
        c.write("README.md", "changed by setup\n")
        with self.assertRaises(GitHubError):
            self.go(FakeGitHub(), c)

    def test_a_checkout_with_a_stray_new_file_is_refused(self):
        c = Checkout(self)
        c.write("stray.txt", "x")
        with self.assertRaises(GitHubError):
            self.go(FakeGitHub(), c)

    def test_ignored_files_from_setup_do_not_count(self):
        c = Checkout(self)
        c.write(".gitignore", "node_modules/\n")
        sh("add", "-A", cwd=c.work)
        sh("commit", "-q", "-m", "ignore", cwd=c.work)
        c.base = sh("rev-parse", "HEAD", cwd=c.work).decode().strip()
        c.write("node_modules/x.js", "x")
        self.assertTrue(self.go(FakeGitHub(), c)[0])


class Finish(unittest.TestCase):
    def out(self, c, edit, size_limit=None):
        edit(c)
        path = os.path.join(c.root, "claude.json")
        with open(path, "w") as f:
            f.write(result())
        old = build.MAX_PATCH
        if size_limit:
            build.MAX_PATCH = size_limit
        try:
            return build_reader.finish(path, "t0", c.work, lambda *_: None)
        finally:
            build.MAX_PATCH = old

    def test_the_patch_carries_changes_and_new_files_and_the_result_is_kept(self):
        c = Checkout(self)
        out = self.out(c, good_edit)
        text = build.unpack(out["patch"]).decode()
        self.assertEqual(sorted(x.path for x in build.parse_patch(text)), ["assets/js/search.js", "tests/search.test.js"])
        self.assertEqual(out["patch_bytes"], len(text.encode()))
        self.assertIn('"num_turns": 14', out["result"])

    def test_no_changes_is_an_empty_patch(self):
        out = self.out(Checkout(self), lambda c: None)
        self.assertEqual((out["patch"], out["patch_bytes"]), ("", 0))

    def test_an_oversized_patch_is_reported_but_not_handed_over(self):
        out = self.out(Checkout(self), good_edit, size_limit=50)
        self.assertEqual(out["patch"], "")
        self.assertGreater(out["patch_bytes"], 50)

    def test_renames_are_not_detected_so_they_cannot_hide_a_path(self):
        c = Checkout(self)

        def move(c):
            os.rename(os.path.join(c.work, "README.md"), os.path.join(c.work, "MOVED.md"))
        text = build.unpack(self.out(c, move)["patch"]).decode()
        self.assertNotIn("rename from", text)
        self.assertEqual(sorted(x.path for x in build.parse_patch(text)), ["MOVED.md", "README.md"])

    def test_what_the_worker_put_in_gits_own_folder_is_never_run(self):
        c = Checkout(self)
        marker = os.path.join(c.root, "ran")
        sh("config", "filter.x.clean", f"touch {marker}; cat", cwd=c.work)
        sh("config", "core.fsmonitor", f"touch {marker}", cwd=c.work)
        sh("config", "alias.add", f"!touch {marker}", cwd=c.work)
        os.makedirs(os.path.join(c.work, ".git", "hooks"), exist_ok=True)
        c.write(".gitattributes", "* filter=x\n")
        with open(os.path.join(c.work, ".git", "info", "attributes"), "w") as f:
            f.write("* filter=x\n")
        self.out(c, good_edit)
        self.assertFalse(os.path.exists(marker))

    def test_an_unusable_result_file_still_gives_an_error_result(self):
        c = Checkout(self)
        out = build_reader.finish(os.path.join(c.root, "missing.json"), "t0", c.work, lambda *_: None)
        self.assertIn("no_output", out["result"])


def post(fake, c, raw_result=None, patch=None, size=None, m=None, cwd=None):
    lines = []
    packed = build.pack(patch) if patch else ""
    original = build_reader.eligibility
    build_reader.eligibility = lambda g, r, n, cfg, wait=3.0, resume=False: original(g, r, n, cfg, wait=0, resume=resume)
    try:
        code = build_poster.run(fake, None, REPO, 5, result() if raw_result is None else raw_result, packed,
                                (len(patch) if patch else 0) if size is None else size, m or meta(c), cwd or c.work, lines.append)
    finally:
        build_reader.eligibility = original
    return code, "\n".join(lines)


def records(fake):
    return [r for b in fake.posted() if (r := record.parse_comment(b))]


class Publish(unittest.TestCase):
    def setUp(self):
        self.c = Checkout(self)
        self.patch = self.c.patch_of(good_edit)

    def test_a_good_change_becomes_a_draft_pull_request_and_moves_the_issue_on(self):
        fake = FakeGitHub()
        code, _ = post(fake, self.c, patch=self.patch)
        self.assertEqual(code, 0)
        branch = "apiary/issue-5-run-9"
        self.assertEqual(self.c.origin_show(branch, "assets/js/search.js"), "a\nb\nsurnames\n")
        self.assertEqual(self.c.origin_show(branch, "README.md"), "hello\n")
        self.assertIn(branch, self.c.origin_branches())
        pull = fake.calls("/pulls")[0][2]
        self.assertEqual((pull["head"], pull["base"], pull["draft"]), (branch, "main", True))
        self.assertIn("Closes #5", pull["body"])
        self.assertIn("assets/js/search.js", pull["body"])
        self.assertEqual(fake.labels_added(), ["apiary:building", "apiary:verifying"])
        self.assertEqual(fake.labels_removed(), ["apiary:plan-approved", "apiary:building"])
        rec = records(fake)[0]
        self.assertEqual((rec.station, rec.exit, rec.turns), ("build", "pass", 14))
        self.assertIn("draft pull request #12", rec.note)

    def test_the_commit_is_the_factorys_and_the_pull_request_branch_starts_at_the_base(self):
        post(FakeGitHub(), self.c, patch=self.patch)
        log = sh("log", "--format=%an|%ae|%s|%b", "apiary/issue-5-run-9", cwd=self.c.origin).decode().splitlines()
        self.assertTrue(log[0].startswith("github-actions[bot]|41898282+github-actions[bot]@users.noreply.github.com|Build #5: Indexed surnames."))
        self.assertEqual(sh("rev-parse", "apiary/issue-5-run-9~1", cwd=self.c.origin).decode().strip(), self.c.base)

    def test_ci_is_not_started_and_the_pull_request_says_a_person_starts_it(self):
        fake = FakeGitHub()
        post(fake, self.c, patch=self.patch)
        self.assertEqual(fake.calls("/dispatches"), [])
        self.assertIn("Approve workflows to run", fake.calls("/pulls")[0][2]["body"])

    def test_hooks_in_the_checkout_never_run(self):
        os.makedirs(os.path.join(self.c.work, ".git", "hooks"), exist_ok=True)
        hook = os.path.join(self.c.work, ".git", "hooks", "pre-commit")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho ran > hook-ran\nexit 1\n")
        os.chmod(hook, 0o755)
        code, _ = post(FakeGitHub(), self.c, patch=self.patch)
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(self.c.work, "hook-ran")))

    def refused(self, edit, reason, ans=None, **kw):
        fake = FakeGitHub(**kw)
        patch = self.c.patch_of(edit)
        code, _ = post(fake, self.c, ans, patch)
        self.assertEqual(code, 0)
        self.assertEqual(self.c.origin_branches(), ["main"])
        self.assertEqual(fake.calls("/pulls"), [])
        self.assertEqual(fake.labels_added(), ["apiary:blocked"])
        self.assertEqual(fake.labels_removed(), ["apiary:plan-approved"])
        self.assertNotIn("apiary/issue-5-run-9", sh("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=self.c.work).decode().split(),
                         "the patch was refused before anything was applied")
        text = fake.posted()[0]
        self.assertIn("nothing was pushed", text)
        self.assertIn(reason, text)
        rec = records(fake)[0]
        self.assertEqual((rec.exit, rec.station), ("blocked", "build"))
        return fake

    def test_a_file_outside_the_plan_blocks_the_issue_and_nothing_is_pushed(self):
        def edit(c):
            good_edit(c)
            c.write("README.md", "hijacked\n")
        self.refused(edit, "`README.md` is not one of the files the approved plan names")

    def test_a_gate_path_blocks_even_when_the_plan_names_it(self):
        raw = plan_raw(files=[{"path": ".github/workflows/ci.yml", "change": "edit"}], tier="R3")
        fake_comments = [comment(plan_body(raw))]
        self.refused(lambda c: c.write(".github/workflows/ci.yml", "on: push\n"), "gate or configuration path", comments=fake_comments)

    def test_an_r3_path_blocks_even_when_the_plan_names_it(self):
        raw = plan_raw(files=[{"path": "_documents/x.md", "change": "edit"}], tier="R3")
        self.refused(lambda c: c.write("_documents/x.md", "x\n"), "R3 path", comments=[comment(plan_body(raw))])

    def test_a_symlink_blocks(self):
        def edit(c):
            os.symlink("/etc/passwd", os.path.join(c.work, "assets", "js", "search.js.link")) if False else None
            os.remove(os.path.join(c.work, "assets/js/search.js"))
            os.symlink("/etc/passwd", os.path.join(c.work, "assets/js/search.js"))
        self.refused(edit, "symlinks and submodules")

    def test_a_credential_in_an_added_line_blocks(self):
        self.refused(lambda c: c.write("assets/js/search.js", "a\nkey = 'ghp_" + "z" * 30 + "'\n"), "credential")

    def test_the_worker_saying_blocked_blocks_the_issue_with_its_explanation(self):
        fake = FakeGitHub()
        code, _ = post(fake, self.c, result(answer(outcome="blocked", summary="The plan names the wrong file")), self.patch)
        self.assertEqual((code, fake.labels_added(), self.c.origin_branches()), (0, ["apiary:blocked"], ["main"]))
        self.assertIn("The plan names the wrong file", fake.posted()[0])
        self.assertIn("stopped without finishing", fake.posted()[0])

    def test_a_worker_that_changed_nothing_blocks(self):
        fake = FakeGitHub()
        post(fake, self.c, patch=None, size=0)
        self.assertIn("changed nothing", fake.posted()[0])
        self.assertEqual(fake.labels_added(), ["apiary:blocked"])

    def test_an_oversized_or_uncollectable_patch_blocks_and_says_why(self):
        for size, reason in ((900_000, "over the limit"), (-1, "could not be collected")):
            fake = FakeGitHub()
            post(fake, self.c, patch=None, size=size)
            self.assertIn(reason, fake.posted()[0])
            self.assertEqual(fake.labels_added(), ["apiary:blocked"])

    def test_a_patch_that_does_not_apply_blocks(self):
        fake = FakeGitHub()
        bad = self.patch.replace(b"\n b\n", b"\n zzz\n")
        self.assertNotEqual(bad, self.patch)
        post(fake, self.c, patch=bad)
        self.assertIn("does not apply", fake.posted()[0])
        self.assertEqual(self.c.origin_branches(), ["main"])

    def test_what_git_says_changed_is_what_is_judged_not_what_the_headers_say(self):
        # The patch text parses as an in-scope change, but git would also touch README.md: the second check catches it.
        sneaky = self.c.patch_of(lambda c: (good_edit(c), c.write("README.md", "hijacked\n")))
        original = build.parse_patch
        build.parse_patch = lambda text: [build.Change("assets/js/search.js", "modify", "100644", "100644")]
        try:
            fake = FakeGitHub()
            post(fake, self.c, patch=sneaky)
        finally:
            build.parse_patch = original
        self.assertIn("`README.md` is not one of the files", fake.posted()[0])
        self.assertEqual(self.c.origin_branches(), ["main"])
        self.assertEqual(fake.calls("/pulls"), [])

    def test_garbage_in_the_patch_blocks(self):
        for patch in (b"not a patch", b"\xff\xfe binary"):
            fake = FakeGitHub()
            post(fake, self.c, patch=patch)
            self.assertIn("cannot be used", fake.posted()[0])

    def test_a_strangers_copy_of_the_marker_does_not_silence_the_explanation(self):
        fake = FakeGitHub()
        post(fake, self.c, result(answer(outcome="blocked", summary="no")), self.patch)
        forged = FakeGitHub(comments=[comment(plan_body()), comment(fake.posted()[0], user="stranger")])
        post(forged, self.c, result(answer(outcome="blocked", summary="no")), self.patch)
        self.assertEqual(len([b for b in forged.posted() if "Apiary build stopped" in b]), 1)

    def test_a_blocked_run_explains_once_even_if_retried(self):
        fake = FakeGitHub()
        post(fake, self.c, result(answer(outcome="blocked", summary="no")), self.patch)
        first = fake.posted()[0]
        retry = FakeGitHub(comments=[comment(plan_body()), comment(first)])
        post(retry, self.c, result(answer(outcome="blocked", summary="no")), self.patch, m=meta(self.c, run_url=RUN + "/attempts/2"))
        self.assertEqual([b for b in retry.posted() if "Apiary build stopped" in b], [])
        self.assertEqual(retry.labels_added(), ["apiary:blocked"])


class Discarded(unittest.TestCase):
    """The approval or the text changed while the worker ran, so its work is thrown away unseen."""

    def setUp(self):
        self.c = Checkout(self)
        self.patch = self.c.patch_of(good_edit)

    def discarded(self, fake, text, **kw):
        code, _ = post(fake, self.c, patch=self.patch, **kw)
        self.assertEqual(code, 0)
        self.assertEqual((self.c.origin_branches(), fake.calls("/pulls"), fake.labels_added(), fake.labels_removed()), (["main"], [], [], []))
        self.assertEqual(fake.posted()[0][:0], "")
        rec = records(fake)[0]
        self.assertEqual(rec.exit, "error")
        self.assertIn(text, rec.note)

    def test_text_edited_while_the_worker_ran(self):
        self.discarded(FakeGitHub(edit=edits(body="New words")), "not what the plan was written for")

    def test_text_that_differs_from_what_the_worker_read(self):
        self.discarded(FakeGitHub(), "changed while the worker was running", m=meta(self.c, issue_sha="0" * 64))

    def test_an_edit_after_the_approval(self):
        self.discarded(FakeGitHub(edit=edits(last_edited="2026-01-01T10:30:00Z")), "Build discarded")

    def test_approval_withdrawn(self):
        hist = HISTORY + [event(6, "apiary:plan-approved", "owner", added=False)]
        self.discarded(FakeGitHub(issue(("apiary:planned",)), history=hist), "Build discarded")

    def test_the_plan_comment_edited_while_the_worker_ran(self):
        self.discarded(FakeGitHub(comments=[comment(plan_body(), updated="2026-01-01T10:20:00Z")]), "edited after it was posted")

    def test_a_pull_request_that_appeared_meanwhile(self):
        self.discarded(FakeGitHub(prs=[pr(created="2026-01-01T10:30:00Z")]), "already closes")

    def test_a_checkout_that_is_not_the_workers_base(self):
        self.discarded(FakeGitHub(), "not the commit the worker started from", m=meta(self.c, base_sha="f" * 40))

    def test_bad_answers_change_nothing_but_the_run_record(self):
        for raw in (result(is_error=True, subtype="success", terminal_reason="api_error"), result(ans={"outcome": "done"}),
                    result(result="no json"), "not json", "", result(answer(summary="sk-ant-oat01-x"))):
            fake = FakeGitHub()
            code, _ = post(fake, self.c, raw, self.patch)
            self.assertEqual((code, self.c.origin_branches(), fake.labels_added(), fake.calls("/pulls")), (0, ["main"], [], []), raw[:40])
            rec = records(fake)[0]
            self.assertEqual(rec.exit, "error")
            self.assertIn("Nothing built", rec.note)

    def test_pull_requests_are_ignored_entirely(self):
        fake = FakeGitHub(issue(pull_request={}))
        code, _ = post(fake, self.c, patch=self.patch)
        self.assertEqual((code, fake.writes), (0, []))


def fresh(c):
    """A new job's checkout of the base commit, pushing to the same origin."""
    other = Checkout.__new__(Checkout)
    other.root, other.origin, other.base = c.root, c.origin, c.base
    other.work = os.path.join(c.root, "work" + str(len(os.listdir(c.root))))
    subprocess.run(["git", "clone", "-q", c.origin, other.work], check=True, capture_output=True, env=ENV)
    sh("checkout", "-q", c.base, cwd=other.work)
    return other


class Retries(unittest.TestCase):
    def setUp(self):
        self.c = Checkout(self)
        self.patch = self.c.patch_of(good_edit)

    def test_a_retry_after_a_successful_push_does_not_push_or_open_a_second_pull_request(self):
        post(FakeGitHub(), self.c, patch=self.patch)
        retry = FakeGitHub(pulls=[{"number": 12}])
        code, out = post(retry, self.c, patch=None, m=meta(self.c, run_url=RUN + "/attempts/2"), cwd=fresh(self.c).work)  # no patch is needed
        self.assertEqual(code, 0)
        self.assertEqual(retry.calls("/pulls"), [])
        self.assertEqual(retry.labels_added(), ["apiary:building", "apiary:verifying"])
        self.assertIn("already exists", out)

    def resumed(self, fake_kw, **kw):
        """A retry in a new job after attempt 1 opened the pull request and stopped partway."""
        post(FakeGitHub(), self.c, patch=self.patch)  # attempt 1 pushed the branch
        retry = FakeGitHub(pulls=[{"number": 12}], prs=[pr(created="2026-01-01T11:02:00Z")], **fake_kw)
        code, out = post(retry, self.c, patch=None, m=meta(self.c, run_url=RUN + "/attempts/2"), cwd=fresh(self.c).work)
        return code, retry

    def test_a_retry_whose_own_pull_request_is_already_open_carries_on(self):
        code, retry = self.resumed({})
        self.assertEqual(code, 0)
        self.assertEqual(retry.labels_added(), ["apiary:building", "apiary:verifying"])
        self.assertEqual(retry.calls("/pulls"), [])
        self.assertEqual(records(retry)[0].exit, "pass")

    def test_a_retry_after_the_labels_were_half_moved_carries_on(self):
        moved = HISTORY + [event(5, "apiary:building", "github-actions[bot]")]
        code, retry = self.resumed({"issue_": issue(("apiary:plan-approved", "apiary:building")), "history": moved})
        self.assertEqual((code, retry.labels_added()), (0, ["apiary:building", "apiary:verifying"]))
        moved = HISTORY + [event(5, "apiary:building", "github-actions[bot]"), event(5, "apiary:plan-approved", "github-actions[bot]", added=False)]
        code, retry = self.resumed({"issue_": issue(("apiary:building",)), "history": moved})
        self.assertEqual((code, retry.labels_added()), (0, ["apiary:building", "apiary:verifying"]))

    def test_an_open_pull_request_that_is_not_this_runs_still_stops_a_build(self):
        fake = FakeGitHub(prs=[pr(created="2026-01-01T11:02:00Z")])  # no pull request from this run's branch
        code, _ = post(fake, self.c, patch=self.patch)
        self.assertEqual(self.c.origin_branches(), ["main"])
        self.assertEqual(records(fake)[0].exit, "error")
        self.assertIn("already closes", records(fake)[0].note)

    def test_other_states_do_not_resume_either(self):
        post(FakeGitHub(), self.c, patch=self.patch)
        for labels, hist in ((("apiary:planned",), HISTORY[:7]), (("apiary:verifying",), HISTORY + [
                event(5, "apiary:building", "github-actions[bot]"), event(6, "apiary:verifying", "github-actions[bot]"),
                event(5, "apiary:plan-approved", "github-actions[bot]", added=False)])):
            retry = FakeGitHub(issue(labels), history=hist, pulls=[{"number": 12}])
            post(retry, self.c, patch=None, m=meta(self.c, run_url=RUN + "/attempts/2"), cwd=fresh(self.c).work)
            self.assertEqual((retry.labels_added(), retry.calls("/pulls")), ([], []), labels)

    def test_a_retry_after_the_branch_was_pushed_but_the_pull_request_failed_opens_it(self):
        broken = FakeGitHub(fail_on=("/pulls",))
        code, _ = post(broken, self.c, patch=self.patch)
        self.assertEqual(code, 2)
        self.assertEqual(broken.labels_added(), [])  # labels move only after the pull request exists
        self.assertIn("apiary/issue-5-run-9", self.c.origin_branches())
        self.assertIn("partly applied", records(broken)[0].note)
        self.assertEqual(records(broken)[0].exit, "error")
        retry = FakeGitHub()
        code, _ = post(retry, self.c, patch=self.patch, cwd=fresh(self.c).work)
        self.assertEqual(code, 0)
        self.assertEqual(len(retry.calls("/pulls")), 1)
        self.assertEqual(retry.labels_added(), ["apiary:building", "apiary:verifying"])

    def test_a_failure_while_labelling_is_reported_and_exits_nonzero(self):
        fake = FakeGitHub(fail_on=("/labels",))
        code, _ = post(fake, self.c, patch=self.patch)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
