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


def event(minute, label, actor="owner", added=True):
    return {"__typename": "LabeledEvent" if added else "UnlabeledEvent",
            "createdAt": f"2026-01-01T10:{minute:02d}:00Z", "actor": {"login": actor},
            "label": {"name": label}}


def page(events, labels, more=False, cursor=None, prs=(), author="owner"):
    return {"repository": {"issue": {
        "createdAt": "2026-01-01T09:00:00Z", "author": {"login": author},
        "labels": {"nodes": [{"name": n} for n in labels]},
        "closedByPullRequestsReferences": {"nodes": list(prs)},
        "timelineItems": {"pageInfo": {"hasNextPage": more, "endCursor": cursor}, "nodes": events}}}}


class FakeGitHub:
    def __init__(self, pages, config=GOOD_CONFIG, delete_missing=False):
        self.pages, self.config, self.delete_missing = list(pages), config, delete_missing
        self.writes, self.queries = [], []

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
        self.queries.append(variables)
        return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]


def run(fake, switch="", **kw):
    lines = []
    code = gatekeeper.run(fake, REPO, 5, switch, wait=0, log=lines.append, **kw)
    return code, "\n".join(lines)


MISLABEL = page([event(0, "apiary:detected"), event(1, "apiary:triaged"), event(1, "apiary:detected", added=False),
                 event(2, "apiary:awaiting-approval")],
                ["apiary:triaged", "apiary:awaiting-approval", "risk:R3"])


class Run(unittest.TestCase):
    def test_a_rejected_label_is_removed_and_commented(self):
        fake = FakeGitHub([MISLABEL])
        code, _ = run(fake)
        self.assertEqual(code, 0)
        self.assertEqual([(m, p) for m, p, _ in fake.writes], [
            ("DELETE", "/repos/owner/hive/issues/5/labels/apiary%3Aawaiting-approval"),
            ("POST", "/repos/owner/hive/issues/5/comments"),
        ])
        self.assertIn("apiary:awaiting-approval", fake.writes[-1][2]["body"])

    def test_an_accepted_state_replaces_the_old_one(self):
        fake = FakeGitHub([page([event(0, "apiary:detected"), event(1, "apiary:triaged"), event(2, "apiary:ready")],
                                ["apiary:detected", "apiary:triaged", "apiary:ready"])])
        run(fake)
        self.assertEqual(sorted(p.rsplit("/", 1)[1] for m, p, _ in fake.writes if m == "DELETE"),
                         ["apiary%3Adetected", "apiary%3Atriaged"])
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


class ConfigAndMain(unittest.TestCase):
    def test_a_missing_or_bad_config_stops_before_any_change(self):
        for config in (None, "{not json", {}, {"approvers": []}, {"approvers": "owner"},
                       {"approvers": [""]}, {"approvers": ["owner"], "automation": "bot"}):
            with self.subTest(config=config):
                fake = FakeGitHub([MISLABEL], config=config)
                with self.assertRaises(gatekeeper.GitHubError):
                    run(fake)
                self.assertEqual(fake.writes, [])

    def test_main_reports_a_setup_problem_with_exit_2(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("{}")  # an event with no issue
        try:
            self.assertEqual(gatekeeper.main({"GITHUB_EVENT_PATH": f.name}), 2)
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
