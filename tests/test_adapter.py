"""Tests for the GitHub adapter, with a fake GitHub that records what would be changed."""
import base64
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("GATEKEEPER_DIR", os.path.join(HERE, "..", "actions", "gatekeeper")))

import gatekeeper  # noqa: E402

REPO = "owner/hive"
GOOD_CONFIG = {"approvers": ["owner"], "automation": ["github-actions[bot]"]}
CREATED = "2025-12-01T00:00:00Z"


def event(minute, label, actor="owner", added=True):
    return {"__typename": "LabeledEvent" if added else "UnlabeledEvent",
            "createdAt": f"2026-01-01T10:{minute:02d}:00Z", "actor": {"login": actor},
            "label": {"name": label}}


def page(events, labels, more=False, cursor=None, author="owner", ready=CREATED, approved=CREATED):
    return {"repository": {
        "ready": {"updatedAt": ready} if ready else None,
        "approved": {"updatedAt": approved} if approved else None,
        "issue": {
            "createdAt": "2026-01-01T09:00:00Z", "author": {"login": author},
            "labels": {"nodes": [{"name": n} for n in labels]},
            "timelineItems": {"pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": events}}}}


def pr(repo=REPO, fork=False, created="2026-01-01T09:30:00Z", closed=None, merged=None):
    return {"createdAt": created, "closedAt": closed, "mergedAt": merged, "isCrossRepository": fork,
            "repository": {"nameWithOwner": repo}}


def pr_page(prs, more=False, cursor=None):
    return {"repository": {"issue": {"closedByPullRequestsReferences": {
        "pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": prs}}}}


class FakeGitHub:
    def __init__(self, pages, config=GOOD_CONFIG, delete_missing=False, prs=None, completed=False):
        self.pages, self.config, self.delete_missing = list(pages), config, delete_missing
        self.completed, self.completed_reads = completed, 0
        self.pr_pages = list(prs or [pr_page([])])
        self.writes, self.queries, self.pr_queries, self.query_text = [], [], [], []

    def request(self, method, path, body=None, allow=()):
        if method == "GET" and path.endswith("/contents/.apiary/hive.json"):
            if self.config is None:
                assert 404 in allow
                return None
            text = self.config if isinstance(self.config, str) else json.dumps(self.config)
            return {"content": base64.b64encode(text.encode()).decode()}
        self.writes.append((method, path, body))
        if method == "DELETE" and self.delete_missing:
            assert 404 in allow, "removing a label must tolerate it being gone already"
            return None
        return {}

    def graphql(self, query, variables):
        self.query_text.append(query)
        if "stateReason" in query:
            self.completed_reads += 1
            closed = ("CLOSED", "COMPLETED") if self.completed else ("OPEN", None)
            if self.completed == "not planned":
                closed = ("CLOSED", "NOT_PLANNED")
            return {"repository": {"issue": {"state": closed[0], "stateReason": closed[1]}}}
        if "closedByPullRequestsReferences" in query:
            self.pr_queries.append(variables)
            return self.pr_pages.pop(0) if len(self.pr_pages) > 1 else self.pr_pages[0]
        self.queries.append(variables)
        return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]


def run(fake, switch="", **kw):
    lines = []
    code = gatekeeper.run(fake, REPO, 5, switch, wait=0, log=lines.append, **kw)
    return code, "\n".join(lines)


def removed(fake):
    return sorted(p.rsplit("/", 1)[1].replace("%3A", ":") for m, p, _ in fake.writes if m == "DELETE")


def comments(fake):
    return [body["body"] for m, p, body in fake.writes if p.endswith("/comments")]


MISLABEL = page([event(0, "apiary:detected"), event(1, "apiary:triaged"), event(1, "apiary:detected", added=False),
                 event(2, "apiary:awaiting-approval")],
                ["apiary:triaged", "apiary:awaiting-approval", "risk:R3"])

VERIFYING = page([event(0, "apiary:detected"), event(1, "apiary:triaged"), event(2, "apiary:ready"),
                  event(3, "apiary:planned"), event(4, "apiary:plan-approved"), event(5, "apiary:building"),
                  event(6, "apiary:verifying")],
                 ["apiary:verifying"] + [])


def settled(events_page):
    """The same page with every superseded state label already removed from the issue."""
    nodes = events_page["repository"]["issue"]["timelineItems"]["nodes"]
    for old in ["detected", "triaged", "ready", "planned", "plan-approved", "building"]:
        nodes.append(event(7, f"apiary:{old}", "github-actions", added=False))
    return events_page


VERIFYING = settled(VERIFYING)


# Open while `verifying` was applied (10:06), merged half a minute later.
MERGED = pr(created="2026-01-01T09:30:00Z", closed="2026-01-01T10:06:30Z", merged="2026-01-01T10:06:30Z")
UNMERGED = pr(created="2026-01-01T09:30:00Z", closed="2026-01-01T10:06:30Z")


def after_merge_page(labels, extra=()):
    """The verifying page, as it reads after the merge closed the issue."""
    nodes = list(VERIFYING["repository"]["issue"]["timelineItems"]["nodes"]) + list(extra)
    return page(nodes, labels)


class MergeClosesTheIssue(unittest.TestCase):
    def test_a_merged_pull_request_that_closed_the_issue_moves_it_to_merged(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([MERGED])], completed=True)
        self.assertEqual(run(fake)[0], 0)
        self.assertEqual(fake.writes, [
            ("POST", "/repos/owner/hive/issues/5/labels", {"labels": ["apiary:merged"]}),
            ("DELETE", "/repos/owner/hive/issues/5/labels/apiary%3Averifying", None),
        ])

    def test_an_issue_still_open_is_left_alone(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([MERGED])], completed=False)
        run(fake)
        self.assertEqual(fake.writes, [])

    def test_an_issue_closed_as_not_planned_is_left_alone(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([MERGED])], completed="not planned")
        run(fake)
        self.assertEqual(fake.writes, [])

    def test_a_pull_request_that_was_closed_without_merging_is_not_enough(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([UNMERGED])], completed=True)
        run(fake, attempts=2)
        self.assertEqual(fake.writes, [])

    def test_a_merged_pull_request_from_a_fork_does_not_count(self):
        fork = pr(fork=True, merged="2026-01-01T10:06:30Z")
        fake = FakeGitHub([VERIFYING], prs=[pr_page([UNMERGED, fork])], completed=True)
        run(fake, attempts=2)
        self.assertEqual(fake.writes, [])

    def test_a_merged_pull_request_from_another_repository_does_not_count(self):
        other = pr(repo="someone/else", merged="2026-01-01T10:06:30Z")
        fake = FakeGitHub([VERIFYING], prs=[pr_page([UNMERGED, other])], completed=True)
        run(fake, attempts=2)
        self.assertEqual(fake.writes, [])

    def test_it_waits_for_the_pull_request_link_to_show(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([UNMERGED]), pr_page([MERGED])], completed=True)
        code, out = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.pr_queries), 2)
        self.assertEqual([m for m, _, _ in fake.writes], ["POST", "DELETE"])
        self.assertIn("no merged pull request shows yet", out)

    def test_it_stops_waiting_when_the_link_never_shows(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([UNMERGED])], completed=True)
        code, _ = run(fake, attempts=4)
        self.assertEqual((code, fake.writes), (0, []))
        self.assertEqual(len(fake.pr_queries), 4)  # the first read, then three waits

    def test_it_does_not_wait_when_the_issue_is_open(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([UNMERGED])], completed=False)
        run(fake)
        self.assertEqual(len(fake.pr_queries), 1)

    def test_blocked_stays_blocked(self):
        blocked = after_merge_page(["apiary:blocked"], [event(8, "apiary:blocked"),
                                                         event(8, "apiary:verifying", "github-actions", added=False)])
        fake = FakeGitHub([blocked], prs=[pr_page([MERGED])], completed=True)
        run(fake)
        self.assertEqual(fake.writes, [])

    def test_running_again_after_the_label_was_applied_changes_nothing(self):
        done = after_merge_page(["apiary:merged"], [event(9, "apiary:merged", "github-actions[bot]"),
                                                     event(9, "apiary:verifying", "github-actions[bot]", added=False)])
        fake = FakeGitHub([done], prs=[pr_page([MERGED])], completed=True)
        run(fake)
        self.assertEqual(fake.writes, [])
        self.assertEqual(fake.completed_reads, 0)  # a merged issue needs no second look

    def test_an_issue_before_the_pull_request_stage_is_not_asked_about(self):
        fake = FakeGitHub([page([event(0, "apiary:detected"), event(1, "apiary:triaged")],
                                ["apiary:triaged"])], prs=[pr_page([MERGED])], completed=True)
        run(fake)
        self.assertEqual((fake.writes, fake.completed_reads), ([], 0))

    def test_the_gate_check_still_comes_first(self):
        """A voided gate leaves the labels alone; closing the issue must not get around that."""
        tampered = page(VERIFYING["repository"]["issue"]["timelineItems"]["nodes"], ["apiary:verifying"],
                        ready="2026-01-01T10:30:00Z")
        fake = FakeGitHub([tampered], prs=[pr_page([MERGED])], completed=True)
        self.assertEqual(run(fake)[0], 1)
        self.assertEqual(fake.writes, [])


class Run(unittest.TestCase):
    def test_a_rejected_label_is_removed_and_commented(self):
        fake = FakeGitHub([MISLABEL])
        code, _ = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual([(m, p) for m, p, _ in fake.writes], [
            ("DELETE", "/repos/owner/hive/issues/5/labels/apiary%3Aawaiting-approval"),
            ("POST", "/repos/owner/hive/issues/5/comments"),
        ])
        self.assertIn("apiary:awaiting-approval", comments(fake)[0])

    def test_an_accepted_state_replaces_the_old_one(self):
        fake = FakeGitHub([page([event(0, "apiary:detected"), event(1, "apiary:triaged"), event(2, "apiary:ready")],
                                ["apiary:detected", "apiary:triaged", "apiary:ready"])])
        run(fake)
        self.assertEqual(removed(fake), ["apiary:detected", "apiary:triaged"])
        self.assertEqual([m for m, _, _ in fake.writes if m == "POST"], [])

    def test_a_withdrawn_gate_restores_the_previous_label(self):
        fake = FakeGitHub([page([event(0, "apiary:detected"), event(0, "apiary:detected", added=False),
                                 event(1, "apiary:triaged"), event(2, "apiary:ready"),
                                 event(2, "apiary:triaged", added=False), event(3, "apiary:ready", added=False)], [])])
        run(fake)
        self.assertEqual(fake.writes, [("POST", "/repos/owner/hive/issues/5/labels", {"labels": ["apiary:triaged"]})])

    def test_nothing_to_do_writes_nothing(self):
        fake = FakeGitHub([page([event(0, "apiary:detected")], ["apiary:detected", "type:bug"])])
        self.assertEqual(run(fake)[0], 0)
        self.assertEqual(fake.writes, [])

    def test_off_switch_reads_and_writes_nothing(self):
        for value in ("off", "OFF", " off "):
            fake = FakeGitHub([MISLABEL])
            code, out = run(fake, switch=value)
            self.assertEqual((code, fake.writes, fake.queries), (0, [], []))
            self.assertIn("switched off", out)

    def test_other_switch_values_do_not_disable_it(self):
        fake = FakeGitHub([MISLABEL])
        run(fake, switch="on")
        self.assertTrue(fake.writes)

    def test_it_waits_for_the_history_to_catch_up(self):
        stale = page([event(0, "apiary:detected")], ["apiary:detected", "apiary:triaged"])
        fresh = page([event(0, "apiary:detected"), event(1, "apiary:triaged")], ["apiary:detected", "apiary:triaged"])
        fake = FakeGitHub([stale, fresh])
        self.assertEqual(run(fake)[0], 0)
        self.assertEqual(len(fake.queries), 2)
        self.assertEqual([m for m, _, _ in fake.writes], ["DELETE"])  # only the old state

    def test_it_changes_nothing_if_the_history_never_catches_up(self):
        fake = FakeGitHub([page([event(0, "apiary:detected")], ["apiary:detected", "apiary:ready"])])
        code, out = run(fake, attempts=3)
        self.assertEqual((code, fake.writes, len(fake.queries)), (1, [], 3))
        self.assertIn("Nothing changed", out)

    def test_long_histories_are_read_page_by_page(self):
        first = page([event(0, "apiary:detected")], ["apiary:triaged"], more=True, cursor="c1")
        second = page([event(1, "apiary:detected", added=False), event(1, "apiary:triaged")], ["apiary:triaged"])
        fake = FakeGitHub([first, second])
        self.assertEqual(run(fake)[0], 0)
        self.assertEqual([q["after"] for q in fake.queries], [None, "c1"])
        self.assertEqual(fake.writes, [])

    def test_a_label_already_gone_is_not_an_error(self):
        fake = FakeGitHub([MISLABEL], delete_missing=True)
        self.assertEqual(run(fake)[0], 0)

    def test_labels_outside_apiary_are_ignored_in_the_history(self):
        # "zzzzzz:" is as long as "apiary:", so a missing prefix check would read this as `ready`.
        fake = FakeGitHub([page([event(0, "apiary:detected"), event(1, "zzzzzz:ready"), event(2, "ready")],
                                ["apiary:detected", "zzzzzz:ready"])])
        self.assertEqual(run(fake)[0], 0)
        self.assertEqual(fake.writes, [])

    def test_a_label_present_since_the_issue_was_opened_counts(self):
        fake = FakeGitHub([page([event(1, "apiary:triaged")], ["apiary:detected", "apiary:triaged"],
                                author="stranger")])
        self.assertEqual(run(fake)[0], 0)
        self.assertEqual(removed(fake), ["apiary:detected"])
        self.assertEqual(comments(fake), [])

    def test_a_changed_gate_label_changes_nothing_and_fails_the_run(self):
        events = [event(0, "apiary:detected"), event(0, "apiary:detected", added=False),
                  event(1, "apiary:triaged"), event(2, "apiary:ready")]
        for changed in ("2026-01-01T10:30:00Z", None):
            with self.subTest(changed=changed):
                fake = FakeGitHub([page(events, ["apiary:triaged", "apiary:ready"], ready=changed)])
                code, out = run(fake)
                self.assertEqual((code, fake.writes), (1, []))
                self.assertIn("::error::", out)
                self.assertIn("cannot be trusted", out)


class BotLogins(unittest.TestCase):
    def test_graphql_bots_get_the_suffix_back_and_people_do_not(self):
        self.assertEqual(gatekeeper.actor_login({"__typename": "Bot", "login": "github-actions"}), "github-actions[bot]")
        self.assertEqual(gatekeeper.actor_login({"__typename": "User", "login": "owner"}), "owner")
        self.assertEqual(gatekeeper.actor_login(None), "")

    def labelled_by(self, kind, login, author="User"):
        ready = event(2, "apiary:ready", login)
        ready["actor"]["__typename"] = kind
        reply = page([event(0, "apiary:detected"), event(1, "apiary:triaged"), event(1, "apiary:detected", added=False),
                      ready], ["apiary:triaged", "apiary:ready"])
        fake = FakeGitHub([reply], config={"approvers": ["owner"], "automation": []})
        run(fake)
        return removed(fake)

    def test_a_bot_with_an_approvers_name_cannot_pass_a_gate(self):
        self.assertEqual(self.labelled_by("Bot", "owner"), ["apiary:ready"])
        self.assertEqual(self.labelled_by("User", "owner"), ["apiary:triaged"])

    def test_the_factory_bot_as_graphql_names_it_is_the_factory(self):
        triaged = event(1, "apiary:triaged", "github-actions")
        triaged["actor"]["__typename"] = "Bot"
        fake = FakeGitHub([page([event(0, "apiary:detected"), triaged], ["apiary:detected", "apiary:triaged"])])
        run(fake)
        self.assertEqual(removed(fake), ["apiary:detected"])

    def test_the_queries_ask_what_kind_of_actor_it_was(self):
        self.assertEqual(gatekeeper.QUERY.count("{ __typename login }"), 3)


class UnexplainedLabels(unittest.TestCase):
    def test_the_failure_names_the_labels_nothing_explains(self):
        fake = FakeGitHub([page([event(0, "apiary:detected")], ["apiary:detected", "apiary:ready"])])
        code, out = run(fake)
        self.assertEqual((code, fake.writes), (1, []))
        self.assertIn("does not explain: apiary:ready.", out)


class GateLabelTimes(unittest.TestCase):
    events = [event(0, "apiary:detected"), event(0, "apiary:detected", added=False), event(1, "apiary:triaged"),
              event(2, "apiary:ready"), event(3, "apiary:planned"),
              event(3, "apiary:ready", "github-actions", added=False),
              event(3, "apiary:triaged", "github-actions", added=False), event(4, "apiary:plan-approved")]
    labels = ["apiary:planned", "apiary:plan-approved"]

    def test_each_gate_is_judged_by_its_own_label(self):
        # Only the plan-approved label changed afterwards: only that approval is void.
        fake = FakeGitHub([page(self.events, self.labels, approved="2026-01-01T10:30:00Z")])
        code, out = run(fake)
        self.assertEqual((code, fake.writes), (1, []))
        self.assertIn("`apiary:plan-approved` was", out)
        untouched = FakeGitHub([page(self.events, self.labels)])
        run(untouched)
        self.assertEqual(removed(untouched), ["apiary:planned"])  # superseded, nothing void
        self.assertEqual(comments(untouched), [])


class PullRequestEvidence(unittest.TestCase):
    def outcome(self, *prs):
        fake = FakeGitHub([VERIFYING], prs=[pr_page(list(prs))])
        run(fake)
        return "accepted" if not fake.writes else "rejected"

    def test_a_pull_request_from_the_hive_counts(self):
        self.assertEqual(self.outcome(pr()), "accepted")
        self.assertEqual(self.outcome(pr(repo="Owner/Hive")), "accepted")

    def test_pull_requests_anyone_could_open_do_not_count(self):
        self.assertEqual(self.outcome(), "rejected")
        self.assertEqual(self.outcome(pr(fork=True)), "rejected")
        self.assertEqual(self.outcome(pr(repo="stranger/elsewhere")), "rejected")
        self.assertEqual(self.outcome(pr(fork=True), pr(repo="stranger/hive", merged=CREATED)), "rejected")

    def test_merged_needs_the_merge_time(self):
        events = settled(page(VERIFYING["repository"]["issue"]["timelineItems"]["nodes"][:7], []))
        nodes = events["repository"]["issue"]["timelineItems"]["nodes"]
        nodes += [event(8, "apiary:verifying", "github-actions", added=False), event(9, "apiary:merged")]
        events["repository"]["issue"]["labels"]["nodes"] = [{"name": "apiary:merged"}]
        merged = pr(closed="2026-01-01T10:08:00Z", merged="2026-01-01T10:08:00Z")
        fake = FakeGitHub([events], prs=[pr_page([merged])])
        run(fake)
        self.assertEqual(fake.writes, [])

    def test_pull_requests_are_read_page_by_page(self):
        fake = FakeGitHub([VERIFYING], prs=[pr_page([pr(fork=True)], more=True, cursor="p1"), pr_page([pr()])])
        run(fake)
        self.assertEqual([q["after"] for q in fake.pr_queries], [None, "p1"])
        self.assertEqual(fake.writes, [])

    def test_the_queries_ask_for_what_the_checks_need(self):
        for query, wanted in (
            (gatekeeper.PR_QUERY, "createdAt closedAt mergedAt isCrossRepository repository { nameWithOwner }"),
            (gatekeeper.PR_QUERY, "after: $after, includeClosedPrs: true"),
            (gatekeeper.PR_QUERY, "pageInfo { hasNextPage endCursor }"),
            (gatekeeper.QUERY, "after: $after, itemTypes: [LABELED_EVENT, UNLABELED_EVENT]"),
            (gatekeeper.QUERY, "pageInfo { hasNextPage endCursor }"),
            (gatekeeper.QUERY, 'ready: label(name: "apiary:ready") { updatedAt }'),
            (gatekeeper.QUERY, 'approved: label(name: "apiary:plan-approved") { updatedAt }'),
        ):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, query)


def unlabeled(name, sender="owner"):
    return {"action": "unlabeled", "label": {"name": name}, "sender": {"login": sender}}


MOVED_ON = [event(0, "apiary:detected"), event(0, "apiary:detected", added=False), event(1, "apiary:triaged"),
            event(2, "apiary:ready"), event(3, "apiary:planned"), event(3, "apiary:ready", "github-actions", added=False),
            event(3, "apiary:triaged", added=False), event(4, "apiary:plan-approved"),
            event(5, "apiary:building"), event(5, "apiary:planned", added=False),
            event(8, "apiary:plan-approved", added=False)]


class LateRemoval(unittest.TestCase):
    def test_an_approver_is_told_a_late_removal_did_nothing(self):
        fake = FakeGitHub([page(MOVED_ON, ["apiary:building"])])
        run(fake, event=unlabeled("apiary:plan-approved"))
        self.assertEqual(len(comments(fake)), 1)
        self.assertIn("did not withdraw", comments(fake)[0])

    def test_only_for_the_removal_that_triggered_the_run(self):
        for trigger in (None, unlabeled("apiary:plan-approved", "github-actions[bot]"), unlabeled("type:bug"),
                        {"action": "labeled", "label": {"name": "apiary:plan-approved"}, "sender": {"login": "owner"}}):
            with self.subTest(trigger=trigger):
                fake = FakeGitHub([page(MOVED_ON, ["apiary:building"])])
                run(fake, event=trigger)
                self.assertEqual(comments(fake), [])


class ConfigAndMain(unittest.TestCase):
    def test_main_hands_the_triggering_event_to_the_run(self):
        fake = FakeGitHub([page(MOVED_ON, ["apiary:building"])])
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(dict(unlabeled("apiary:plan-approved"), issue={"number": 5}), f)
        real = gatekeeper.GitHub
        gatekeeper.GitHub = lambda *args: fake
        try:
            code = gatekeeper.main({"GITHUB_EVENT_PATH": f.name, "GH_TOKEN": "t", "GITHUB_REPOSITORY": REPO})
        finally:
            gatekeeper.GitHub = real
            os.unlink(f.name)
        self.assertEqual(code, 0)
        self.assertIn("did not withdraw", comments(fake)[0])

    def test_a_missing_or_bad_config_stops_before_any_change(self):
        for config in (None, "{not json", {}, {"approvers": []}, {"approvers": "owner"},
                       {"approvers": [""]}, {"approvers": ["owner"], "automation": "bot"}):
            with self.subTest(config=config):
                fake = FakeGitHub([MISLABEL], config=config)
                with self.assertRaises(gatekeeper.GitHubError):
                    run(fake)
                self.assertEqual(fake.writes, [])

    def test_main_reports_a_setup_problem_with_exit_2(self):
        for content in ("{}", '{"issue": null}'):
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                f.write(content)
            try:
                self.assertEqual(gatekeeper.main({"GITHUB_EVENT_PATH": f.name}), 2)
            finally:
                os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
