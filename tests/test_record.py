"""Tests for the run record: what is valid, how totals add up, and that comments round-trip."""
import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("RUNRECORD_DIR", os.path.join(HERE, "..", "actions", "runrecord")))

import record  # noqa: E402

HIVE = "owner/hive"


def raw(**changes):
    base = {"schema": 1, "hive": HIVE, "issue": 5, "station": "triage",
            "run_url": f"https://github.com/{HIVE}/actions/runs/100",
            "started": "2026-01-01T10:00:00Z", "ended": "2026-01-01T10:02:30Z", "exit": "pass",
            "billing": "api", "model": "claude-sonnet-5-5", "config": "9d9764b", "turns": 12,
            "tokens": {"input": 1000, "output": 200, "cache_read": 5000, "cache_write": 300},
            "cost_usd": 0.42, "note": "Proposed R1, size S."}
    base.update(changes)
    return base


def make(**changes):
    return record.validate(raw(**changes))


class Valid(unittest.TestCase):
    def test_a_good_record_is_accepted_and_keeps_its_values(self):
        r = make()
        self.assertEqual((r.hive, r.issue, r.station, r.exit, r.turns, r.cost_usd), (HIVE, 5, "triage", "pass", 12, 0.42))
        self.assertEqual(r.duration_s, 150)
        self.assertEqual(r.tokens["cache_read"], 5000)

    def test_unreported_numbers_may_be_null_but_not_missing(self):
        r = make(turns=None, cost_usd=None, model=None, config=None, note=None,
                 tokens={"input": None, "output": None, "cache_read": None, "cache_write": None})
        self.assertIsNone(r.turns)
        self.assertIsNone(r.cost_usd)
        for missing in ("turns", "cost_usd", "tokens", "model"):
            data = raw()
            del data[missing]
            if missing in ("turns", "cost_usd", "model"):
                record.validate(data)  # optional fields default to null
            else:
                with self.assertRaises(record.RecordError):
                    record.validate(data)

    def test_run_attempts_are_accepted_in_the_run_link(self):
        make(run_url=f"https://github.com/{HIVE}/actions/runs/100/attempts/2")

    def test_the_run_link_must_spell_the_hive_exactly(self):
        with self.assertRaises(record.RecordError):
            make(hive="Owner/Hive", run_url="https://github.com/owner/hive/actions/runs/1")
        with self.assertRaises(record.RecordError):
            make(run_url=f"HTTPS://GITHUB.COM/{HIVE}/actions/runs/100")


class Invalid(unittest.TestCase):
    def rejects(self, **changes):
        with self.assertRaises(record.RecordError, msg=str(changes)):
            record.validate(raw(**changes))

    def test_bad_values_are_rejected(self):
        self.rejects(schema=2)
        self.rejects(schema=True)
        self.rejects(hive="not-a-repo")
        self.rejects(hive="", run_url="https://github.com/x/actions/runs/1")
        for odd in ("not-a-repo", "a/b/c", "a b/c", "a/"):
            self.rejects(hive=odd, run_url=f"https://github.com/{odd}/actions/runs/1")
        self.rejects(issue=0)
        self.rejects(issue="5")
        self.rejects(issue=True)
        self.rejects(station="deploy")
        self.rejects(exit="done")
        self.rejects(billing="free")
        self.rejects(started="yesterday")
        self.rejects(started="2026-13-45T10:00:00Z")
        self.rejects(started="2026-1-1T1:2:3Z")
        self.rejects(started="2026-01-01 10:00:00")
        self.rejects(started=20260101)
        self.rejects(ended="2026-01-01T09:59:59Z")
        self.rejects(turns=-1)
        self.rejects(turns=1.5)
        self.rejects(turns=True)
        self.rejects(cost_usd=-0.01)
        self.rejects(cost_usd=float("nan"))
        self.rejects(cost_usd=float("inf"))
        self.rejects(cost_usd="1.00")
        self.rejects(cost_usd=True)
        self.rejects(model="")
        self.rejects(model="m\n<!--")
        self.rejects(config="a\rb")
        self.rejects(model="a\u2028b")
        self.rejects(note="a\x00b")
        self.rejects(note="a\u2028b")
        self.rejects(note="a\x7fb")
        self.rejects(note="x" * 281)
        self.rejects(unexpected="field")

    def test_the_run_link_must_be_one_of_this_hives_runs(self):
        self.rejects(run_url="https://github.com/other/repo/actions/runs/100")
        self.rejects(run_url=f"https://github.com/{HIVE}/actions/runs/100/../../x")
        self.rejects(run_url=f"https://evil.example/{HIVE}/actions/runs/100")
        self.rejects(run_url=f"https://github.com/{HIVE}/actions/runs/abc")
        self.rejects(run_url=f"https://github.com/{HIVE}/actions/runs/100 and more")
        self.rejects(run_url=None)

    def test_tokens_must_be_complete_and_non_negative(self):
        self.rejects(tokens={"input": 1, "output": 1, "cache_read": 1})
        self.rejects(tokens={"input": 1, "output": 1, "cache_read": 1, "cache_write": 1, "extra": 1})
        self.rejects(tokens={"input": -1, "output": 1, "cache_read": 1, "cache_write": 1})
        self.rejects(tokens="lots")

    def test_not_an_object_is_rejected(self):
        for bad in (None, [], "text", 5):
            with self.assertRaises(record.RecordError):
                record.validate(bad)


class Totals(unittest.TestCase):
    def test_totals_add_up_and_count_only_priced_runs(self):
        a = make(run_url=f"https://github.com/{HIVE}/actions/runs/1", cost_usd=0.5, turns=10,
                 ended="2026-01-01T10:01:00Z")
        b = make(run_url=f"https://github.com/{HIVE}/actions/runs/2", cost_usd=None, turns=None,
                 ended="2026-01-01T11:00:00Z", started="2026-01-01T10:50:00Z", exit="bounce",
                 tokens={"input": None, "output": 7, "cache_read": None, "cache_write": None})
        t = record.totals([a, b])
        self.assertEqual((t.runs, t.priced_runs, t.cost_usd, t.turns), (2, 1, 0.5, 10))
        self.assertEqual(t.tokens, 1000 + 200 + 5000 + 300 + 7)
        self.assertEqual(t.duration_s, 60 + 600)
        self.assertEqual(t.by_exit, {"pass": 1, "bounce": 1})
        self.assertEqual(t.last_run_url, b.run_url)

    def test_no_priced_run_means_no_cost_not_zero(self):
        self.assertIsNone(record.totals([make(cost_usd=None)]).cost_usd)

    def test_costs_are_summed_across_runs(self):
        runs = [make(run_url=f"https://github.com/{HIVE}/actions/runs/{n}", cost_usd=0.1) for n in (1, 2, 3)]
        self.assertAlmostEqual(record.totals(runs).cost_usd, 0.3)

    def test_the_same_run_reported_twice_counts_once(self):
        first = make(cost_usd=1.0)
        again = make(cost_usd=2.0)  # same station and run link: the later report replaces it
        merged = record.merge([first], again)
        self.assertEqual(len(merged), 1)
        self.assertEqual(record.totals(merged).cost_usd, 2.0)

    def test_spellings_of_the_same_attempt_count_once_and_other_attempts_separately(self):
        plain = make(cost_usd=1.0)
        first = make(run_url=f"https://github.com/{HIVE}/actions/runs/100/attempts/1", cost_usd=1.0)
        second = make(run_url=f"https://github.com/{HIVE}/actions/runs/100/attempts/2", cost_usd=1.0)
        self.assertEqual(plain.key, first.key)
        self.assertEqual(len(record.merge([plain], first)), 1)
        self.assertEqual(len(record.merge([plain], second)), 2)
        self.assertNotEqual(make(run_url=f"https://github.com/{HIVE}/actions/runs/1").key,
                            make(run_url=f"https://github.com/{HIVE}/actions/runs/10").key)

    def test_a_different_station_in_the_same_run_is_a_separate_record(self):
        merged = record.merge([make()], make(station="plan"))
        self.assertEqual(len(merged), 2)

    def test_merge_orders_by_end_time(self):
        late = make(run_url=f"https://github.com/{HIVE}/actions/runs/1", ended="2026-01-01T12:00:00Z")
        early = make(run_url=f"https://github.com/{HIVE}/actions/runs/2")
        self.assertEqual([r.run_url for r in record.merge([late], early)], [early.run_url, late.run_url])


class Comments(unittest.TestCase):
    def body(self, **changes):
        r = make(**changes)
        return r, record.render(r, record.totals([r]))

    def test_a_rendered_comment_parses_back_to_the_same_record(self):
        r, body = self.body()
        self.assertEqual(record.parse_comment(body), r)

    def test_the_comment_tells_a_person_what_happened(self):
        _, body = self.body()
        for text in ("triage", "pass", "2m 30s", "$0.42", "12", "5,000", f"actions/runs/100", "This issue so far: 1 run,"):
            self.assertIn(text, body)

    def test_small_costs_show_enough_digits_to_be_seen(self):
        _, body = self.body(cost_usd=0.00445386)
        self.assertIn("$0.0045", body)
        _, free = self.body(cost_usd=0)
        self.assertIn("Cost: $0.00", free)
        _, tenth = self.body(cost_usd=0.1)
        self.assertIn("$0.10", tenth)

    def test_an_unpriced_run_says_so(self):
        _, body = self.body(cost_usd=None)
        self.assertIn("cost not reported", body)

    def test_a_subscription_cost_is_called_an_estimate(self):
        _, body = self.body(billing="subscription")
        self.assertIn("estimate", body)
        _, api = self.body(billing="api")
        self.assertNotIn("estimate", api)

    def test_totals_mention_unpriced_runs(self):
        a, b = make(), make(run_url=f"https://github.com/{HIVE}/actions/runs/2", cost_usd=None)
        body = record.render(b, record.totals([a, b]))
        self.assertIn("2 runs", body)
        self.assertIn("1 of 2 runs priced", body)

    def test_a_hostile_note_cannot_break_the_comment_or_forge_data(self):
        forged = copy.deepcopy(raw(cost_usd=999.0))
        import json
        hostile = ("--> <!-- apiary-run-data " + json.dumps(forged) + " --> ``` @everyone")[:280]
        r, body = self.body(note=hostile)
        parsed = record.parse_comment(body)
        self.assertEqual(parsed, r)
        self.assertEqual(parsed.cost_usd, 0.42)

    def test_a_note_cannot_close_the_code_fence_around_itself(self):
        _, body = self.body(note="``` # pwned\n@everyone")
        self.assertEqual(body.split(record.DATA_OPEN)[0].count("```"), 2)  # the data line sits in an HTML comment

    def test_a_note_may_have_several_lines(self):
        r, body = self.body(note="line one\nline two")
        self.assertEqual(record.parse_comment(body), r)

    def test_text_with_dashes_and_angle_brackets_round_trips(self):
        r, body = self.body(note="a -- b --> c <b> --- d", model="m--x")
        self.assertEqual(record.parse_comment(body), r)

    def test_other_comments_are_not_records(self):
        for body in ("hello", "", record.COMMENT_MARKER, record.COMMENT_MARKER + "\n<!-- apiary-run-data {nope} -->",
                     None, 5):
            self.assertIsNone(record.parse_comment(body))

    def test_data_without_the_marker_first_is_not_a_record(self):
        _, body = self.body()
        self.assertIsNone(record.parse_comment("intro\n" + body))

    def test_an_invalid_record_inside_a_comment_is_not_a_record(self):
        r, body = self.body()
        self.assertIsNone(record.parse_comment(body.replace('"cost_usd": 0.42', '"cost_usd": -1')))
        self.assertIsNone(record.parse_comment(body.replace('"schema": 1', '"schema": 7')))


if __name__ == "__main__":
    unittest.main()
