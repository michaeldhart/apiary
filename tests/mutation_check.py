#!/usr/bin/env python3
"""Break the gatekeeper on purpose, one way at a time, and require a test to fail each time.

"The tests pass" says little about a gate; "every breakage turns a test red" says much more.
A pattern that no longer matches the code is an error, so this list cannot silently rot.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "actions", "gatekeeper")

MUTANTS = [
    # (file, what is broken, original text, broken text)
    ("rules.py", "agents may apply human gates", "if new in HUMAN_ONLY and not config.is_approver(event.actor):", "if False:"),
    ("rules.py", "strangers may apply states", "if new not in OPEN_TO_ALL and not config.is_factory_or_approver(event.actor):", "if False:"),
    ("rules.py", "order is not checked", "if current not in ALLOWED_FROM[new]:", "if False:"),
    ("rules.py", "pull request evidence ignored", "if kind and not has_evidence(kind, event.time, prs):", "if False:"),
    ("rules.py", "merged evidence accepts any PR", 'return any(p.merged and p.merged <= time for p in prs)', "return bool(prs)"),
    ("rules.py", "closed PRs count as open", "(p.closed is None or p.closed > time)", "True"),
    ("rules.py", "anyone may move back", "if config.is_approver(event.actor) and new in passed:", "if new in passed:"),
    ("rules.py", "approver may jump anywhere", "if config.is_approver(event.actor) and new in passed:", "if config.is_approver(event.actor):"),
    ("rules.py", "withdrawal ignored", "result.state = WITHDRAW_TO[event.state]", "pass"),
    ("rules.py", "anyone can withdraw", "and config.is_approver(event.actor)):", "):"),
    ("rules.py", "swaps read remove-first", "(e.time, 0 if e.added else 1)", "(e.time, 1 if e.added else 0)"),
    ("rules.py", "rejected states take effect", "            result.rejections.append(Rejection(event.state, event.actor, event.time, reason))\n            continue\n", "            result.rejections.append(Rejection(event.state, event.actor, event.time, reason))\n"),
    ("rules.py", "bot suffix not stripped", 'return name[: -len("[bot]")] if name.endswith("[bot]") else name', "return name"),
    ("rules.py", "login case matters", 'name = (name or "").lower()', 'name = name or ""'),
    ("rules.py", "history lag ignored", "if present not in {e.added for e in mine if e.time == latest}:", "if False:"),
    ("rules.py", "unexplained label accepted", "            if present:\n                return False\n", ""),
    ("rules.py", "old states not removed", "remove = [PREFIX + s for s in present if s not in desired]", "remove = []"),
    ("rules.py", "current state not restored", "add = [PREFIX + s for s in desired if s not in present]", "add = []"),
    ("rules.py", "no explanation posted", "if PREFIX + r.state in remove and ", "if False and "),
    ("rules.py", "creation label forgotten", "if removed or PREFIX + \"detected\" in labels:", "if False:"),
    ("gatekeeper.py", "off switch ignored", 'if switch.strip().lower() == "off":', "if False:"),
    ("gatekeeper.py", "acts on a stale history", "if rules.history_matches(events, labels):", "if True:"),
    ("gatekeeper.py", "only the first history page read", 'if not page["pageInfo"]["hasNextPage"]:\n            break', 'if True:\n            break'),
    ("gatekeeper.py", "only the first pull request page read", 'if not page["pageInfo"]["hasNextPage"]:\n            return prs', 'if True:\n            return prs'),
    ("gatekeeper.py", "pull requests from other repositories count", 'p["repository"]["nameWithOwner"].lower() == repo.lower() and ', ""),
    ("gatekeeper.py", "pull requests from forks count", ' and not p["isCrossRepository"]:', ":"),
    ("gatekeeper.py", "merge time ignored", 'p["closedAt"], p["mergedAt"]))', 'p["closedAt"], None))'),
    ("gatekeeper.py", "closed pull requests not requested", "includeClosedPrs: true", "includeClosedPrs: false"),
    ("gatekeeper.py", "wrong label checked for tampering", '("plan-approved", "approved")', '("plan-approved", "ready")'),
    ("gatekeeper.py", "creation label not applied", 'events = rules.with_creation_label(events, labels, issue["createdAt"], author)', "pass"),
    ("gatekeeper.py", "foreign labels read as states", "if label.startswith(rules.PREFIX):", "if True:"),
    ("gatekeeper.py", "late-removal note on any event", 'if not event or event.get("action") != "unlabeled":', "if not event:"),
    ("gatekeeper.py", "labels rewritten after a gate label changed", "    if voided:\n", "    if False:\n"),
    ("rules.py", "voided approvals never detected", "if trusting.state == result.state:", "if True:"),
    ("gatekeeper.py", "triggering event not passed from main", 'env.get("APIARY_GATEKEEPER", ""), event)', 'env.get("APIARY_GATEKEEPER", ""))'),
    ("gatekeeper.py", "gate label queries swapped", 'ready: label(name: "apiary:ready")', 'ready: label(name: "apiary:plan-approved")'),
    ("gatekeeper.py", "pull request cursor not sent", "after: $after, includeClosedPrs: true", "includeClosedPrs: true"),
    ("gatekeeper.py", "pull request page info not requested", "        pageInfo { hasNextPage endCursor }\n        nodes { createdAt closedAt", "        nodes { createdAt closedAt"),
    ("rules.py", "oldest removal judged, not the latest", "e.time == max(removals)", "e.time == min(removals)"),
    ("rules.py", "removals of any label judged", "removals = [e.time for e in events if e.state == state and not e.added]", "removals = [e.time for e in events if not e.added]"),
    ("rules.py", "renamed gate labels trusted", "if changed is None or event.time < changed:", "if False:"),
    ("rules.py", "missing gate label trusted", "if changed is None or event.time < changed:", "if changed is not None and event.time < changed:"),
    ("rules.py", "replaced rejections explained", ' and r.time > result.accepted_at.get(r.state, ""):', ":"),
    ("rules.py", "late removal not noticed", "    removals = [e.time for e in events if e.state == state and not e.added]\n    if not removals:", "    removals = []\n    if not removals:"),
    ("rules.py", "a swap reported as a late removal", "return not any(e.added and e.time == max(removals) for e in events)", "return True"),
    ("rules.py", "a working withdrawal reported", "if result.state in (state, WITHDRAW_TO[state]):", "if False:"),
    ("rules.py", "bot removals reported", "if state not in WITHDRAW_TO or not config.is_approver(actor) or state not in result.passed:", "if state not in WITHDRAW_TO or state not in result.passed:"),
    ("gatekeeper.py", "empty approvers accepted", "if not approvers:", "if False:"),
    ("gatekeeper.py", "labels not removed", 'github.request("DELETE", f"{base}/labels/{urllib.parse.quote(label, safe=\'\')}", allow=(404,))', "pass"),
]


def run_tests(source_dir):
    env = dict(os.environ, GATEKEEPER_DIR=source_dir, PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", HERE],
                          capture_output=True, text=True, env=env, timeout=120)
    ran = re.search(r"^Ran (\d+) tests", done.stderr, re.M)
    return done.returncode, int(ran.group(1)) if ran else 0


def main():
    # A breakage only counts as caught if the whole suite ran and some test failed, so the
    # unbroken code must pass first, and a mutant that cannot even be imported is an error.
    code, expected = run_tests(SOURCE)
    if code != 0 or not expected:
        print("The tests do not pass on the unbroken code.")
        return 1
    missed, stale = [], []
    for name, what, original, broken in MUTANTS:
        with tempfile.TemporaryDirectory() as work:
            shutil.copytree(SOURCE, work, dirs_exist_ok=True)
            path = os.path.join(work, name)
            with open(path) as f:
                text = f.read()
            if text.count(original) != 1:
                stale.append(f"{what}: pattern found {text.count(original)} times in {name}")
                continue
            mutated = text.replace(original, broken)
            try:
                compile(mutated, name, "exec")
            except SyntaxError:
                stale.append(f"{what}: the broken code does not compile")
                continue
            with open(path, "w") as f:
                f.write(mutated)
            code, ran = run_tests(work)
            if ran != expected:
                stale.append(f"{what}: only {ran} of {expected} tests ran, so it proves nothing")
                continue
            caught = code != 0
            print(f"{'caught' if caught else 'MISSED'}  {what}")
            if not caught:
                missed.append(what)
    for problem in stale:
        print(f"STALE   {problem}")
    print(f"{len(MUTANTS) - len(missed) - len(stale)} of {len(MUTANTS)} breakages caught.")
    return 1 if missed or stale else 0


if __name__ == "__main__":
    sys.exit(main())
