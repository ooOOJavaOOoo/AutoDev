"""Detect an agent that is stuck: repeated errors, no changes, edits outside scope."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from fnmatch import fnmatch

_VOLATILE = [
    (re.compile(r"0x[0-9a-fA-F]+"), "0x?"),
    (re.compile(r"\b\d+(\.\d+)?\s*(s|ms|sec|seconds)\b"), "T"),
    (re.compile(r"line \d+"), "line N"),
    (re.compile(r":\d+:"), ":N:"),
    (re.compile(r"[A-Za-z]:\\[^\s:]+|/[\w./-]+"), "PATH"),
    (re.compile(r"\s+"), " "),
]


def error_signature(output: str) -> str:
    """Hash of the verify output with timings, paths and line numbers removed.

    Two attempts that fail with the same signature failed the same way.
    """
    text = output[-4000:]
    for pat, repl in _VOLATILE:
        text = pat.sub(repl, text)
    return hashlib.sha1(text.strip().encode("utf-8", "replace")).hexdigest()[:12]


def out_of_scope(changed: list[str], allowed: list[str]) -> list[str]:
    """Changed paths not matched by any allowed path or glob."""
    norm = [a.replace("\\", "/") for a in allowed]
    return [c for c in changed if not any(c == a or fnmatch(c, a) for a in norm)]


@dataclass
class AttemptRecord:
    attempt: int
    outcome: str  # passed | failed | no-diff | timeout | agent-error
    signature: str = ""
    summary: str = ""


@dataclass
class History:
    records: list[AttemptRecord] = field(default_factory=list)

    def add(self, rec: AttemptRecord) -> None:
        self.records.append(rec)

    def is_looping(self) -> bool:
        """True when the latest failure repeats an earlier failure or produced nothing twice."""
        if len(self.records) < 2:
            return False
        last = self.records[-1]
        earlier = self.records[:-1]
        if last.signature and any(r.signature == last.signature for r in earlier):
            return True
        return last.outcome == "no-diff" and earlier[-1].outcome == "no-diff"

    def describe(self) -> str:
        lines = []
        for r in self.records:
            s = f"- attempt {r.attempt}: {r.outcome}"
            if r.summary:
                s += f" — {r.summary}"
            lines.append(s)
        return "\n".join(lines)
