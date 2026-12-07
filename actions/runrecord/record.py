"""Apiary run record: what one factory run did and cost, as a validated record.

Pure functions only: no GitHub calls, no clock, no files. The adapter (runrecord.py) stores each
record as an issue comment and writes the totals to the project board. See PLAN.md section 10.4.

A record is a receipt, so it is strict: unknown fields, impossible numbers and a run link that
is not one of this hive's own workflow runs are all rejected, never repaired.
"""
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Iterable, List, Optional

SCHEMA = 1
STATIONS = ("triage", "plan", "build", "review")
EXITS = ("pass", "bounce", "blocked", "error")
BILLING = ("api", "subscription")  # a subscription run has no bill; its cost is only an estimate
TOKEN_KEYS = ("input", "output", "cache_read", "cache_write")
NOTE_LIMIT = 280
COMMENT_MARKER = "<!-- apiary-run-record -->"
DATA_OPEN, DATA_CLOSE = "<!-- apiary-run-data ", " -->"

_FIELDS = {"schema", "hive", "issue", "station", "run_url", "started", "ended", "exit", "billing",
           "model", "config", "turns", "tokens", "cost_usd", "note"}
_TIME = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class RecordError(ValueError):
    pass


def _time(value, name) -> datetime:
    if not isinstance(value, str) or not _TIME.match(value):
        raise RecordError(f'"{name}" must be a UTC time like 2026-01-31T09:30:00Z')
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as error:
        raise RecordError(f'"{name}" is not a real time: {value}') from error


def _count(value, name) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise RecordError(f'"{name}" must be a whole number of at least 0, or null')
    return value


def _text(value, name, limit=200, required=False, multiline=False) -> Optional[str]:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise RecordError(f'"{name}" must be text of 1 to {limit} characters' + ("" if required else ", or null"))
    # Control characters (and, for one-line fields, line breaks) could hide the rest of a comment.
    if any(ord(c) < 32 and not (multiline and c == "\n") or c in "\x7f\u2028\u2029" for c in value):
        raise RecordError(f'"{name}" must not contain control characters' + ("" if multiline else " or line breaks"))
    return value


@dataclass(frozen=True)
class Record:
    hive: str
    issue: int
    station: str
    run_url: str
    started: str
    ended: str
    exit: str
    billing: str
    model: Optional[str] = None
    config: Optional[str] = None
    turns: Optional[int] = None
    tokens: Dict[str, Optional[int]] = field(default_factory=lambda: {k: None for k in TOKEN_KEYS})
    cost_usd: Optional[float] = None
    note: Optional[str] = None

    @property
    def key(self):
        """One attempt of one station's run is one record, however often or in what spelling it is reported."""
        run, _, attempt = self.run_url.rsplit("/actions/runs/", 1)[1].partition("/attempts/")
        return (self.station, int(run), int(attempt or 1))

    @property
    def duration_s(self) -> int:
        return int((_time(self.ended, "ended") - _time(self.started, "started")).total_seconds())

    def to_json(self) -> dict:
        return {"schema": SCHEMA, "hive": self.hive, "issue": self.issue, "station": self.station,
                "run_url": self.run_url, "started": self.started, "ended": self.ended, "exit": self.exit,
                "billing": self.billing, "model": self.model, "config": self.config, "turns": self.turns,
                "tokens": dict(self.tokens), "cost_usd": self.cost_usd, "note": self.note}


def validate(raw) -> Record:
    """Turn decoded JSON into a Record, or say exactly what is wrong."""
    if not isinstance(raw, dict):
        raise RecordError("a run record must be a JSON object")
    unknown = sorted(set(raw) - _FIELDS)
    if unknown:
        raise RecordError("unknown fields: " + ", ".join(unknown))
    if raw.get("schema") != SCHEMA or isinstance(raw.get("schema"), bool):
        raise RecordError(f'"schema" must be {SCHEMA}')
    hive = _text(raw.get("hive"), "hive", required=True)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", hive):
        raise RecordError('"hive" must look like owner/name')
    issue = raw.get("issue")
    if isinstance(issue, bool) or not isinstance(issue, int) or issue < 1:
        raise RecordError('"issue" must be an issue number')
    for name, allowed in (("station", STATIONS), ("exit", EXITS), ("billing", BILLING)):
        if raw.get(name) not in allowed:
            raise RecordError(f'"{name}" must be one of: ' + ", ".join(allowed))
    run_url = raw.get("run_url")
    if not isinstance(run_url, str) or not re.fullmatch(
            re.escape(f"https://github.com/{hive}/actions/runs/") + r"\d+(/attempts/\d+)?", run_url):
        raise RecordError(f'"run_url" must be a workflow run of {hive}')
    started, ended = _time(raw.get("started"), "started"), _time(raw.get("ended"), "ended")
    if ended < started:
        raise RecordError('"ended" is before "started"')
    tokens = raw.get("tokens")
    if not isinstance(tokens, dict) or set(tokens) != set(TOKEN_KEYS):
        raise RecordError('"tokens" must have exactly: ' + ", ".join(TOKEN_KEYS))
    tokens = {k: _count(tokens[k], f"tokens.{k}") for k in TOKEN_KEYS}
    cost = raw.get("cost_usd")
    if cost is not None and (isinstance(cost, bool) or not isinstance(cost, (int, float))
                             or not math.isfinite(cost) or cost < 0):
        raise RecordError('"cost_usd" must be a number of at least 0, or null')
    note = _text(raw.get("note"), "note", NOTE_LIMIT, multiline=True)
    return Record(hive=hive, issue=issue, station=raw["station"], run_url=run_url, started=raw["started"],
                  ended=raw["ended"], exit=raw["exit"], billing=raw["billing"],
                  model=_text(raw.get("model"), "model"), config=_text(raw.get("config"), "config"),
                  turns=_count(raw.get("turns"), "turns"), tokens=tokens,
                  cost_usd=None if cost is None else float(cost), note=note)


@dataclass(frozen=True)
class Totals:
    runs: int
    priced_runs: int
    cost_usd: Optional[float]  # None when no run reported a cost: never a made-up zero
    turns: int
    tokens: int
    duration_s: int
    last_run_url: str
    by_exit: Dict[str, int]


def merge(existing: Iterable[Record], new: Record) -> List[Record]:
    """Existing records plus the new one, where the same run reported again replaces itself."""
    kept = {r.key: r for r in existing}
    kept[new.key] = new
    return sorted(kept.values(), key=lambda r: (r.ended, r.run_url))


def totals(records: List[Record]) -> Totals:
    priced = [r.cost_usd for r in records if r.cost_usd is not None]
    by_exit: Dict[str, int] = {}
    for r in records:
        by_exit[r.exit] = by_exit.get(r.exit, 0) + 1
    return Totals(
        runs=len(records), priced_runs=len(priced),
        cost_usd=round(sum(priced), 4) if priced else None,
        turns=sum(r.turns or 0 for r in records),
        tokens=sum(v or 0 for r in records for v in r.tokens.values()),
        duration_s=sum(r.duration_s for r in records),
        last_run_url=max(records, key=lambda r: (r.ended, r.run_url)).run_url if records else "",
        by_exit=by_exit)


def _duration(seconds: int) -> str:
    minutes, secs = divmod(seconds, 60)
    return f"{minutes}m {secs}s" if minutes else f"{secs}s"


def _money(value: Optional[float]) -> str:
    if value is None:
        return "cost not reported"
    return f"${value:,.2f}" if value == 0 or value >= 0.01 else f"${value:.4f}"  # a few cents is real money here


def _data(record: Record) -> str:
    # The data sits inside an HTML comment, which "-->" and "--!>" would end, so no "--" may appear.
    text = json.dumps(record.to_json(), sort_keys=True).replace("--", "-\\u002d")
    return DATA_OPEN + text + DATA_CLOSE


def render(record: Record, issue_totals: Totals) -> str:
    """The issue comment for one run: for people, with the machine-readable record at the end."""
    spent = _money(record.cost_usd)
    if record.cost_usd is not None and record.billing == "subscription":
        spent += " (estimate, covered by the subscription)"
    lines = [
        COMMENT_MARKER,
        f"**Apiary run record:** `{record.station}` run ended **{record.exit}** in {_duration(record.duration_s)}.",
        "",
        f"- Run: {record.run_url}",
        f"- Turns: {'unknown' if record.turns is None else record.turns}; tokens: "
        + ", ".join(f"{k.replace('_', ' ')} {'?' if v is None else f'{v:,}'}" for k, v in record.tokens.items()),
        f"- Cost: {spent}; billing: {record.billing}",
        f"- Model: {record.model or 'unknown'}; factory version: {record.config or 'unknown'}",
    ]
    if record.note:
        lines += ["", "```", record.note.replace("```", "'''"), "```"]
    t = issue_totals
    lines += ["", f"This issue so far: {t.runs} run{'s' if t.runs != 1 else ''}, {_money(t.cost_usd)}"
              + (f" ({t.priced_runs} of {t.runs} runs priced)" if t.priced_runs != t.runs else "")
              + f", {t.tokens:,} tokens.", _data(record)]
    return "\n".join(lines)


def parse_comment(body: str) -> Optional[Record]:
    """The record inside a run record comment, or None if it is not one or is not valid."""
    if not isinstance(body, str) or not body.startswith(COMMENT_MARKER):
        return None
    start = body.rfind(DATA_OPEN)
    end = body.find(DATA_CLOSE, start + len(DATA_OPEN)) if start >= 0 else -1
    if end < 0:
        return None
    try:
        return validate(json.loads(body[start + len(DATA_OPEN):end]))
    except (ValueError, RecursionError):
        return None
