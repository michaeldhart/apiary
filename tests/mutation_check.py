#!/usr/bin/env python3
"""Break the gatekeeper on purpose, one way at a time, and require a test to fail each time.

"The tests pass" says little about a gate; "every breakage turns a test red" says much more.
A pattern that no longer matches the code is an error, so this list cannot silently rot.
"""
import os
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
    ("rules.py", "no explanation posted", "if PREFIX + r.state in remove:", "if False:"),
    ("rules.py", "creation label forgotten", "if removed or PREFIX + \"detected\" in labels:", "if False:"),
    ("gatekeeper.py", "off switch ignored", 'if switch.strip().lower() == "off":', "if False:"),
    ("gatekeeper.py", "acts on a stale history", "if rules.history_matches(events, labels):", "if True:"),
    ("gatekeeper.py", "only the first history page read", 'if not page["pageInfo"]["hasNextPage"]:', "if True:"),
    ("gatekeeper.py", "empty approvers accepted", "if not approvers:", "if False:"),
    ("gatekeeper.py", "labels not removed", 'github.request("DELETE", f"{base}/labels/{urllib.parse.quote(label, safe=\'\')}", allow=(404,))', "pass"),
]


def main():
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
            with open(path, "w") as f:
                f.write(text.replace(original, broken))
            env = dict(os.environ, GATEKEEPER_DIR=work, PYTHONDONTWRITEBYTECODE="1")
            run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", HERE],
                                 capture_output=True, text=True, env=env, timeout=120)
            caught = run.returncode != 0
            print(f"{'caught' if caught else 'MISSED'}  {what}")
            if not caught:
                missed.append(what)
    for problem in stale:
        print(f"STALE   {problem}")
    print(f"{len(MUTANTS) - len(missed) - len(stale)} of {len(MUTANTS)} breakages caught.")
    return 1 if missed or stale else 0


if __name__ == "__main__":
    sys.exit(main())
