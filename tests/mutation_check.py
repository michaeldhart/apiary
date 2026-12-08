#!/usr/bin/env python3
"""Break the factory's gates and records on purpose, one way at a time, and require a test to fail each time.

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
ACTIONS = os.path.join(HERE, "..", "actions")
SOURCES = ("gatekeeper", "runrecord", "triage", "plan")  # copied side by side, so imports between them still work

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
    ("record.py", "unknown fields accepted", 'if unknown:', "if False:"),
    ("record.py", "any schema accepted", 'if raw.get("schema") != SCHEMA or isinstance(raw.get("schema"), bool):', "if False:"),
    ("record.py", "any hive name accepted", 'if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", hive):', "if False:"),
    ("record.py", "any issue number accepted", "if isinstance(issue, bool) or not isinstance(issue, int) or issue < 1:", "if False:"),
    ("record.py", "any station, exit or billing accepted", "if raw.get(name) not in allowed:", "if False:"),
    ("record.py", "run link may point anywhere", "re.escape(f\"https://github.com/{hive}/actions/runs/\") + r\"\\d+(/attempts/\\d+)?\", run_url):", "r\".*\", run_url):"),
    ("record.py", "run link may point at another hive", "re.escape(f\"https://github.com/{hive}/actions/runs/\")", "re.escape(\"https://github.com/\")"),
    ("record.py", "times may end before they start", "if ended < started:", "if False:"),
    ("record.py", "times may be vague", "if not isinstance(value, str) or not _TIME.match(value):", "if not isinstance(value, str):"),
    ("record.py", "token counts may be incomplete", "if not isinstance(tokens, dict) or set(tokens) != set(TOKEN_KEYS):", "if not isinstance(tokens, dict):"),
    ("record.py", "negative counts accepted", "or not isinstance(value, int) or value < 0:", "or not isinstance(value, int):"),
    ("record.py", "booleans count as numbers", "if isinstance(value, bool) or not isinstance(value, int) or value < 0:", "if not isinstance(value, int) or value < 0:"),
    ("record.py", "negative or odd costs accepted", "or not math.isfinite(cost) or cost < 0):", "):"),
    ("record.py", "long notes accepted", "or len(value) > limit:", ":"),
    ("record.py", "an unpriced run counts as free", "cost_usd=round(sum(priced), 4) if priced else None,", "cost_usd=round(sum(priced), 4),"),
    ("record.py", "unpriced runs counted as priced", "priced = [r.cost_usd for r in records if r.cost_usd is not None]", "priced = [r.cost_usd or 0 for r in records]"),
    ("record.py", "a rerun counts twice", "kept = {r.key: r for r in existing}", "kept = {(r.key, i): r for i, r in enumerate(existing)}"),
    ("record.py", "stations share a run record", "return (self.station, int(run), int(attempt or 1))", "return (int(run), int(attempt or 1))"),
    ("record.py", "token total ignores cache tokens", "tokens=sum(v or 0 for r in records for v in r.tokens.values()),", "tokens=sum(r.tokens['input'] or 0 for r in records),"),
    ("record.py", "latest run link is the earliest", "last_run_url=max(records, key=lambda r: (r.ended, r.run_url)).run_url", "last_run_url=min(records, key=lambda r: (r.ended, r.run_url)).run_url"),
    ("record.py", "dashes not escaped in embedded data", '.replace("--", "-\\\\u002d")', ""),
    ("record.py", "notes can close the fence", "record.note.replace(\"```\", \"'''\")", "record.note"),
    ("record.py", "any comment is read as a record", "or not body.startswith(COMMENT_MARKER):", ":"),
    ("record.py", "the first data block is read, not the last", "start = body.rfind(DATA_OPEN)", "start = body.find(DATA_OPEN)"),
    ("record.py", "subscription costs not called estimates", 'record.billing == "subscription"', "False"),
    ("runrecord.py", "strangers' records are trusted", "if not config.is_factory_or_approver(author):", "if False:"),
    ("runrecord.py", "records for other issues counted", "and parsed.issue == number:", ":"),
    ("runrecord.py", "records for other hives counted", "parsed.hive.lower() == repo.lower() and ", ""),
    ("runrecord.py", "only the first page of comments read", "if len(batch) < 100:", "if True:"),
    ("runrecord.py", "a record for another hive is posted here", "if new.hive.lower() != repo.lower():", "if False:"),
    ("runrecord.py", "duplicates posted again", "already = {r.key: r for r in existing}.get(new.key) == new", "already = False"),
    ("runrecord.py", "a changed report is never posted", "already = {r.key: r for r in existing}.get(new.key) == new", "already = new.key in {r.key for r in existing}"),
    ("runrecord.py", "earlier runs left out of the totals", "combined = record.merge(existing, new)", "combined = record.merge([], new)"),
    ("runrecord.py", "board ignored without a config", "elif project_github is None:", "elif False:"),
    ("runrecord.py", "cost written when unknown", "if totals.cost_usd is not None:\n            wanted[\"Cost\"] = totals.cost_usd", "wanted[\"Cost\"] = totals.cost_usd or 0"),
    ("runrecord.py", "wrong field types accepted", 'or fields[field_name]["dataType"] != kind', "or False"),
    ("runrecord.py", "missing fields ignored", "(field_name not in fields or ", "(False and "),
    ("runrecord.py", "board failures are fatal", "    except (GitHubError, KeyError, TypeError, AttributeError) as error:\n        log(f\"::warning::The run record is saved", "    except ZeroDivisionError as error:\n        log(f\"::warning::The run record is saved"),
    ("runrecord.py", "odd board replies crash the run", "(GitHubError, KeyError, TypeError, AttributeError) as error:\n        log(f\"::warning::The run record is saved", "(GitHubError, KeyError, TypeError) as error:\n        log(f\"::warning::The run record is saved"),
    ("runrecord.py", "a bad board entry is fatal", "    except GitHubError as error:\n        log(f\"::warning::The run record is saved, but the board was not updated: {error}\")\n        return 0", "    except ZeroDivisionError as error:\n        return 0"),
    ("runrecord.py", "ignored receipts not reported", "    if ignored:\n", "    if False:\n"),
    ("runrecord.py", "strangers' records counted as ignored", "if not config.is_factory_or_approver(author) and (p :=", "if (p :="),
    ("runrecord.py", "an older version is judged against any report", "already = {r.key: r for r in existing}.get(new.key) == new", "already = any(r == new for r in existing)"),
    ("record.py", "run links ignore case", "run_url):\n        raise", "run_url, re.I):\n        raise"),
    ("record.py", "attempts counted as separate spellings", "return (self.station, int(run), int(attempt or 1))", "return (self.station, self.run_url)"),
    ("record.py", "one attempt equals the next", "return (self.station, int(run), int(attempt or 1))", "return (self.station, int(run))"),
    ("record.py", "line breaks allowed in one-line fields", 'not (multiline and c == "\\n")', "False"),
    ("record.py", "control characters allowed", "if any(ord(c) < 32 and", "if False and any(ord(c) < 32 and"),
    ("record.py", "line separators allowed", 'or c in "\\x7f\\u2028\\u2029"', ""),
    ("runrecord.py", "board looked up in the wrong project", 'project["owner"], "number": project["number"]})', 'project["owner"], "number": 1})'),
    ("runrecord.py", "item not added to the board", 'item = project_github.graphql(ADD_ITEM, {"project": board["id"], "content": issue_id}\n                                      )["addProjectV2ItemById"]["item"]["id"]', 'item = "x"'),
    ("runrecord.py", "run link written as a number", 'payload = {"text": value} if BOARD_FIELDS[field_name] == "TEXT" else {"number": value}', 'payload = {"number": value}'),
    ("runrecord.py", "project token not used for the board", "GitHub(token, api) if token else None", "GitHub(env[\"GH_TOKEN\"], api)"),
    ("runrecord.py", "bad project config accepted", "or isinstance(number, bool) or not isinstance(number, int) or number < 1:", ":"),
    ('proposal.py', 'unknown proposal fields accepted', 'if unknown or missing:', 'if missing:'),
    ('proposal.py', 'missing proposal fields accepted', 'if unknown or missing:', 'if unknown:'),
    ('proposal.py', 'any type, tier, size or verdict accepted', 'if raw[name] not in allowed:', 'if False:'),
    ('proposal.py', 'questions optional on a bounce', 'if raw["verdict"] != "ready" and not questions:', 'if False:'),
    ("proposal.py", "credentials accepted in text", "if _SECRETS.search(raw) or (prose and _LONG_RUN.search(raw)):", "if prose and _LONG_RUN.search(raw):"),
    ('proposal.py', 'control characters accepted in text', 'if any(ord(c) < 32 and c != "\\n" or c in "\\x7f\u2028\u2029" for c in raw):', 'if False:'),
    ("proposal.py", "absolute paths accepted", 'path.startswith(("/", "~")) or ', ""),
    ("proposal.py", "backslash paths accepted", r'"\\" in path or ', ""),
    ('proposal.py', 'path floors ignored', 'tier = max(proposal.tier, required) if required else proposal.tier', 'tier = proposal.tier'),
    ('proposal.py', 'path floors can lower a tier', 'tier = max(proposal.tier, required) if required else proposal.tier', 'tier = required if required else proposal.tier'),
    ('proposal.py', 'the lowest floor wins', 'return max(found) if found else None', 'return min(found) if found else None'),
    ('proposal.py', 'ready without a definition of done', 'if not proposal.definition_of_done:', 'if False:'),
    ('proposal.py', 'ready at size L', 'if proposal.size == "L":', 'if False:'),
    ('proposal.py', 'ready with no files named', 'if not proposal.paths:', 'if False:'),
    ('proposal.py', 'double star matches nothing extra', 'out += "(?:.*/)?"', 'out += ""'),
    ('proposal.py', 'single star crosses folders', 'out += "[^/]*"', 'out += ".*"'),
    ("proposal.py", "glob matches only a prefix", "return re.fullmatch(out, path, re.I) is not None", "return re.match(out, path, re.I) is not None"),
    ('proposal.py', 'triage applies the ready label', 'STATE_FOR = {"ready": "apiary:triaged"', 'STATE_FOR = {"ready": "apiary:ready"'),
    ('proposal.py', 'issue text can close the data block', '.replace(DATA_START, "[removed]").replace(DATA_END, "[removed]")', ''),
    ("proposal.py", "unlimited comments in the prompt", "comments[-5:]", "comments"),
    ('proposal.py', 'issue text not cut', 'text if len(text) <= limit else text[:limit] + "\\n[cut off]"', 'text'),
    ('proposal.py', 'failed runs read as answers', 'if result.get("is_error") or (result.get("subtype") not in (None, "success")):', 'if False:'),
    ('proposal.py', 'structured output ignored', 'if isinstance(result.get("structured_output"), dict):', 'if False:'),
    ('proposal.py', 'fenced answers not read', 'if fenced:', 'if False:'),
    ('proposal.py', 'non-objects accepted as answers', 'if not isinstance(value, dict):', 'if False:'),
    ('proposal.py', 'tier rules unchecked', 'item["tier"] not in TIERS', 'False'),
    ('proposal.py', 'negative costs trusted', 'and not isinstance(cost, bool) and cost >= 0 else None', 'and not isinstance(cost, bool) else None'),
    ('proposal.py', 'true counted as a cost', 'isinstance(cost, (int, float)) and not isinstance(cost, bool)', 'isinstance(cost, (int, float))'),
    ('proposal.py', 'true counted as a number of turns', 'isinstance(value, int) and not isinstance(value, bool) and value >= 0', 'isinstance(value, int) and value >= 0'),
    ('proposal.py', 'cache reads and writes swapped', '"cache_read": count(usage.get("cache_read_input_tokens"))', '"cache_read": count(usage.get("cache_creation_input_tokens"))'),
    ('reader.py', 'any author may spend the subscription', 'if not config.is_factory_or_approver(author):', 'if False:'),
    ('reader.py', 'closed issues triaged', 'if issue.get("state") != "open":', 'if False:'),
    ('reader.py', 'pull requests triaged', 'if "pull_request" in issue:', 'if False:'),
    ('reader.py', 'issues in other states triaged', 'if states != ["apiary:detected"]:', 'if "apiary:detected" not in states:'),
    ('reader.py', "strangers' comments reach the prompt", 'if config.is_factory_or_approver(a) and not b.startswith("<!--")]', 'if True]'),
    ('reader.py', 'earlier proposals reach the prompt', ' and not b.startswith("<!--")', ''),
    ('reader.py', 'triage off switch ignored', 'if switch.strip().lower() == "off":', 'if False:'),
    ('reader.py', 'tier rules not read', 'tiers = load_tiers(github, repo)', 'tiers = []'),
    ('reader.py', 'bad tier rules accepted', 'proposal.parse_tiers(raw.get("tiers"))', '[]'),
    ('reader.py', 'prompt not written', 'f.write(prompt)', 'pass'),
    ('reader.py', 'huge results passed on', 'if len(text) > MAX_RESULT:', 'if False:'),
    ('reader.py', 'results not trimmed', 'result = {k: raw[k] for k in RESULT_KEYS if k in raw}', 'result = raw'),
    ('reader.py', 'non-object results passed on', 'if not isinstance(raw, dict):', 'if False:'),
    ('reader.py', 'output delimiter guessable', 'delimiter = "APIARY_" + secrets.token_hex(16)', 'delimiter = "APIARY_X"'),
    ('poster.py', 'proposals posted on changed issues', '        if why:\n            note = f"Proposal discarded', '        if False:\n            note = f"Proposal discarded'),
    ('poster.py', 'issue state not rechecked', 'why = reader.eligible(issue, config)', 'why = None'),
    ('poster.py', 'tier floor not applied', 'proposal.answer_from_result(result)), tiers)', 'proposal.answer_from_result(result)), [])'),
    ("poster.py", "no proposal comment posted", 'github.request("POST", f"{base}/comments", {"body": proposal.render(decision, url)})', "pass"),
    ('poster.py', 'existing labels duplicated', 'for l in decision.labels\n                              if not any(n.startswith(l.split(":")[0] + ":") for n in names)]', 'for l in decision.labels]'),
    ('poster.py', 'detected label kept', 'github.request("DELETE", f"{base}/labels/{urllib.parse.quote(\'apiary:detected\', safe=\'\')}", allow=(404,))', 'pass'),
    ("poster.py", "failures recorded as passes", 'exit_state, note, failed = "error", "", False', 'exit_state, note, failed = "pass", "", False'),
    ('poster.py', 'cost left out of the record', '"cost_usd": usage["cost_usd"]', '"cost_usd": None'),
    ('poster.py', 'run attempts ignored', 'return url if attempt in ("", "1") else f"{url}/attempts/{attempt}"', 'return url'),
    ('proposal.py', 'paths with odd spellings accepted', 'or any(part in ("", ".", "..") for part in parts)):', '):'),
    ('proposal.py', 'non-ascii paths accepted', 'or not path.isascii() or not path.isprintable()', 'or False'),
    ('proposal.py', 'path rules are case sensitive', 'return re.fullmatch(out, path, re.I) is not None', 'return re.fullmatch(out, path) is not None'),
    ('proposal.py', 'token-like runs accepted in text', 'if _SECRETS.search(raw) or (prose and _LONG_RUN.search(raw)):', 'if _SECRETS.search(raw):'),
    ('proposal.py', 'mentions allowed in comments', '.replace("@", "@\\u200b")', ''),
    ('proposal.py', 'raw html allowed in comments', '.replace("<", "&lt;")', ''),
    ('proposal.py', 'www links allowed in comments', '.replace("www.", "www\\u200b.")', ''),
    ('proposal.py', 'links allowed in comments', '.replace("://", ":/\\u200b/")', ''),
    ('proposal.py', 'oldest comments kept', 'comments[-5:]', 'comments[:5]'),
    ('poster.py', 'proposals posted twice on a retry', 'if already_posted(comments, config, url):', 'if False:'),
    ('poster.py', 'strangers can block a proposal', 'config.is_factory_or_approver(author) and same_run(body)', 'same_run(body)'),
    ("poster.py", "partial failures not recorded", "            except GitHubError as error:\n                failed = True", "            except ZeroDivisionError as error:\n                failed = True"),
    ('poster.py', 'partial failures exit cleanly', 'return 2 if failed else code', 'return code'),
    ('poster.py', "strangers' issues recorded", 'if "pull_request" in issue or not config.is_factory_or_approver((issue.get("user") or {}).get("login", "")):', 'if False:'),
    ('proposal.py', 'failure reasons not shown', 'raise ProposalError(f"the run did not finish ({why or result.get(\'subtype\') or \'error\'}){detail}")', 'raise ProposalError(f"the run did not finish ({why or result.get(\'subtype\') or \'error\'})")'),
    ('proposal.py', 'failure reasons not screened', 'detail = ": " + _text(" ".join(result["result"].split())[:160], "result", 160, prose=False)', 'detail = ": " + " ".join(result["result"].split())[:160]'),
    ('proposal.py', 'failure reasons not cut', '[:160], "result", 160, prose=False)', '[:1600], "result", 1600, prose=False)'),
    ('proposal.py', 'terminal reason ignored', 'why = result.get("terminal_reason") if isinstance(result.get("terminal_reason"), str) else None', 'why = None'),
    ('record.py', 'small costs rounded away', 'return f"${value:,.2f}" if value == 0 or value >= 0.01 else f"${value:.4f}"', 'return f"${value:,.2f}"'),
    ('proposal.py', 'the prompt hides the limits', 'Limits, and an answer that breaks any of them is thrown away', 'Be careful'),
    ('binding.py', 'issue digest ignores the title', 'json.dumps([title or "", body or ""], ensure_ascii=True)', 'json.dumps(["", body or ""], ensure_ascii=True)'),
    ('binding.py', 'issue digest ignores the body', 'json.dumps([title or "", body or ""], ensure_ascii=True)', 'json.dumps([title or "", ""], ensure_ascii=True)'),
    ('binding.py', 'title and body can trade text', 'return digest(json.dumps([title or "", body or ""], ensure_ascii=True))', 'return digest((title or "") + (body or ""))'),
    ('binding.py', 'plan digest depends on key order', 'json.dumps(plan, sort_keys=True, ensure_ascii=True', 'json.dumps(plan, ensure_ascii=True'),
    ('binding.py', 'unknown approval time trusted', '    if not approved_at:', '    if False:'),
    ('binding.py', 'too many renames trusted', '    if more_title_changes:', '    if False:'),
    ('binding.py', 'edits after approval trusted', '    if last_edited_at and last_edited_at >= approved_at:', '    if False:'),
    ('binding.py', 'same-second edits trusted', 'last_edited_at >= approved_at', 'last_edited_at > approved_at'),
    ('binding.py', 'renames after approval trusted', '    if any(t >= approved_at for t in title_changes):', '    if False:'),
    ('binding.py', 'same-second renames trusted', 'any(t >= approved_at for t in title_changes)', 'any(t > approved_at for t in title_changes)'),
    ('binding.py', 'edited comments trusted', 'return bool(created_at) and created_at == updated_at', 'return True'),
    ('binding.py', 'comments without times trusted', 'return bool(created_at) and created_at == updated_at', 'return created_at == updated_at'),
    ('binding.py', 'a missing plan record trusted', '    if not isinstance(recorded, dict):', '    if False:'),
    ('binding.py', 'edited plan comments trusted', '    if not comment_unedited(comment_created, comment_updated):', '    if False:'),
    ('binding.py', 'a changed plan trusted', '    if recorded.get("plan_sha256") != plan_digest(plan):', '    if False:'),
    ('binding.py', 'a changed issue trusted', '    if recorded.get("issue_sha256") != issue_digest(title, body):', '    if False:'),
    ('plan.py', 'unknown plan fields accepted', '    unknown, missing = sorted(set(raw) - _FIELDS), sorted(_FIELDS - set(raw))\n    if unknown or missing:', '    unknown, missing = sorted(set(raw) - _FIELDS), sorted(_FIELDS - set(raw))\n    if missing:'),
    ('plan.py', 'missing plan fields accepted', '    if unknown or missing:', '    if unknown:'),
    ('plan.py', 'any verdict accepted', '    if raw["verdict"] not in VERDICTS:', '    if False:'),
    ('plan.py', 'any tier accepted', '    if raw["tier"] not in proposal.TIERS:', '    if False:'),
    ('plan.py', 'any build budget accepted', '    if isinstance(turns, bool) or not isinstance(turns, int) or not 1 <= turns <= LIMITS["turns"]:', '    if False:'),
    ('plan.py', 'true accepted as a budget', '    if isinstance(turns, bool) or not isinstance(turns, int)', '    if not isinstance(turns, int)'),
    ('plan.py', 'file entries unchecked', 'if not isinstance(entry, dict) or set(entry) != {"path", "change"}:', 'if False:'),
    ('plan.py', 'a bounce without questions accepted', '    if plan.verdict != "planned" and not questions:', '    if False:'),
    ('plan.py', 'path floors ignored', 'required = proposal.floor([p for p, _ in plan.files], tiers)', 'required = None'),
    ('plan.py', "the issue's tier ignored", 'candidates = [t for t in (plan.tier, required, issue_tier) if t]', 'candidates = [t for t in (plan.tier, required) if t]'),
    ('plan.py', "the worker's tier ignored", 'candidates = [t for t in (plan.tier, required, issue_tier) if t]', "candidates = [t for t in (required, issue_tier, 'R0') if t]"),
    ('plan.py', 'a raised tier not reported', 'raised = issue_tier if issue_tier and tier > issue_tier else None', 'raised = None'),
    ('plan.py', 'thin plans accepted', '        if missing:\n            verdict = "needs-spec"', '        if False:\n            verdict = "needs-spec"'),
    ('plan.py', 'tests first not required', '("tests first", plan.tests_first), ', ''),
    ('plan.py', 'mentions and links allowed in the plan comment', '    return proposal._md(text)', '    return text'),
    ('plan.py', 'the plan is not recorded', '"plan": p.to_json()}', '"plan": {}}'),
    ('plan.py', 'dashes not escaped in recorded data', 'data = json.dumps(recorded, sort_keys=True).replace("--", "-\\\\u002d")', 'data = json.dumps(recorded, sort_keys=True)'),
    ('plan.py', 'any comment read as a plan record', 'or not body.startswith("<!-- apiary-plan"):', ':'),
    ('plan.py', 'the first data block read, not the last', 'start = body.rfind(DATA_OPEN)', 'start = body.find(DATA_OPEN)'),
    ('plan.py', 'recorded plan unchecked', '          and isinstance(data["plan"], dict))', '          )'),
    ('plan.py', 'the prompt hides the limits', 'Limits, and an answer that breaks any of them is thrown away', 'Limits:'),
    ('plan.py', 'issue text can close the data block', '.replace(DATA_START, "[removed]").replace(DATA_END, "[removed]")', ''),
    ('plan.py', 'unlimited comments in the prompt', 'comments[-5:]', 'comments'),
    ('plan_reader.py', 'any state accepted for planning', '    if result.state != "ready" or states != ["apiary:ready"]:', '    if False:'),
    ('plan_reader.py', 'extra states accepted for planning', ' or states != ["apiary:ready"]:', ':'),
    ('plan_reader.py', 'label history lag ignored', '        if rules.history_matches(events, labels):\n            break', '        if True:\n            break'),
    ('plan_reader.py', 'closed issues planned', '    if issue.get("state") != "open":', '    if False:'),
    ('plan_reader.py', 'pull requests planned', '    if "pull_request" in issue:', '    if False:'),
    ('plan_reader.py', 'edits after ready ignored', 'why = binding.unchanged_since(approved_at, edited, renames, more)', 'why = None'),
    ('plan_reader.py', 'approval time wrong', 'approved_at = result.accepted_at.get("ready")', 'approved_at = "9999-01-01T00:00:00Z"'),
    ('plan_reader.py', 'plan off switch ignored', 'if switch.strip().lower() == "off":', 'if False:'),
    ('plan_reader.py', "strangers' comments reach the planner", 'trusted = [(a, b) for a, b in comments if config.is_factory_or_approver(a)]', 'trusted = list(comments)'),
    ('plan_reader.py', 'run records reach the planner', 'people = [(a, b) for a, b in trusted if not b.startswith("<!--")]', 'people = trusted'),
    ('plan_reader.py', 'the triage note ignored', 'triage = next((b for a, b in reversed(trusted) if b.startswith("<!-- apiary-triage")), "")', 'triage = ""'),
    ('plan_reader.py', 'the digest covers the wrong text', 'binding.issue_digest(details["title"], details["body"])}', 'binding.issue_digest(details["title"], "")}'),
    ('plan_reader.py', 'renames not read', '[n["createdAt"] for n in items["nodes"] if n]', '[]'),
    ('plan_reader.py', 'more renames ignored', 'bool(items["pageInfo"]["hasNextPage"])', 'False'),
    ('plan_reader.py', 'plan prompt not written', 'f.write(prompt)', 'pass'),
    ('plan_poster.py', 'plans posted for changed issues', 'if not why and binding.issue_digest(details["title"], details["body"]) != meta.get("issue_sha"):', 'if False:'),
    ('plan_poster.py', 'issue state not rechecked', '        if why:\n            note = f"Plan discarded', '        if False:\n            note = f"Plan discarded'),
    ('plan_poster.py', 'tier floors not applied', 'plan.validate(proposal.answer_from_result(result)), tiers, issue_tier(labels))', 'plan.validate(proposal.answer_from_result(result)), [], issue_tier(labels))'),
    ('plan_poster.py', "the issue's tier ignored", 'plan.validate(proposal.answer_from_result(result)), tiers, issue_tier(labels))', 'plan.validate(proposal.answer_from_result(result)), tiers, None)'),
    ('plan_poster.py', 'the ready label kept', 'remove = ["apiary:ready"] +', 'remove = [] +'),
    ('plan_poster.py', 'a raised risk not labelled', '(decision.raised or not old_risk)', '(not old_risk)'),
    ('plan_poster.py', 'the old risk label kept', '([l for l in old_risk if l != f"risk:{decision.tier}"] if decision.raised else [])', '[]'),
    ('plan_poster.py', 'plans posted twice on a retry', '    if already_posted(comments, config, url):', '    if False:'),
    ('plan_poster.py', 'a retry on attempt 2 posts the plan again', 'url.split("/attempts/")[0]', 'url'),
    ('plan_poster.py', 'run 9 matches run 95', '(" -->", "/attempts/")', '("",)'),
    ('binding.py', 'a stranger\'s plan comment accepted', 'if not comment_by_trusted:', 'if False:'),
    ('binding.py', 'a plan comment posted after approval accepted', 'comment_created >= approved_at', 'False'),
    ('plan_poster.py', 'strangers can block a plan', 'config.is_factory_or_approver(author) and same_run(body)', 'same_run(body)'),
    ('plan_poster.py', 'partial failures not recorded', '            except GitHubError as error:\n                failed = True', '            except ZeroDivisionError as error:\n                failed = True'),
    ('plan_poster.py', 'partial failures exit cleanly', 'return 2 if failed else code', 'return code'),
    ('plan_poster.py', 'failures recorded as passes', 'exit_state, note, failed = "error", "", False', 'exit_state, note, failed = "pass", "", False'),
    ('plan_poster.py', 'plan runs recorded as triage', 'station="plan")', 'station="triage")'),
    ('plan_poster.py', 'the plan digest not recorded', 'binding.plan_digest(decision.plan.to_json()))\n        github', '"")\n        github'),
    ('plan_poster.py', 'pull requests get plans', '    if "pull_request" in issue:\n        log(', '    if False:\n        log('),
]


def run_tests(work):
    env = dict(os.environ, GATEKEEPER_DIR=os.path.join(work, "actions", "gatekeeper"),
               RUNRECORD_DIR=os.path.join(work, "actions", "runrecord"),
               TRIAGE_DIR=os.path.join(work, "actions", "triage"), PLAN_DIR=os.path.join(work, "actions", "plan"),
               PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", HERE],
                          capture_output=True, text=True, env=env, timeout=120)
    ran = re.search(r"^Ran (\d+) tests", done.stderr, re.M)
    return done.returncode, int(ran.group(1)) if ran else 0


def main():
    # A breakage only counts as caught if the whole suite ran and some test failed, so the
    # unbroken code must pass first, and a mutant that cannot even be imported is an error.
    code, expected = run_tests(os.path.join(HERE, ".."))
    if code != 0 or not expected:
        print("The tests do not pass on the unbroken code.")
        return 1
    missed, stale = [], []
    for name, what, original, broken in MUTANTS:
        with tempfile.TemporaryDirectory() as work:
            for source in SOURCES:
                shutil.copytree(os.path.join(ACTIONS, source), os.path.join(work, "actions", source))
            path = next(os.path.join(work, "actions", d, name) for d in SOURCES
                        if os.path.exists(os.path.join(work, "actions", d, name)))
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
