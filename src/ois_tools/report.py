"""Validation reports with the three levels of spec section 11.1."""

import re
import sys
from dataclasses import dataclass, field
from enum import StrEnum

CONTROLS = re.compile(
    "[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]"
)


def one_line(text: str) -> str:
    """Text of a document as one line of output: it can neither start a line of its own nor change
    what the terminal shows."""
    return CONTROLS.sub(lambda found: f"\\u{ord(found[0]):04x}", text)


def cell(text: str) -> str:
    """Text of a document in a Markdown table or list: one line, without columns or HTML."""
    joined = re.sub(r"[ \t\r\n]+", " ", text).strip(" ")
    return one_line(joined.replace("|", "\\|").replace("<", "&lt;"))


def say(text: object) -> None:
    """One line on stdout."""
    print(one_line(str(text)))


def note(text: object) -> None:
    """One line on stderr."""
    print(one_line(str(text)), file=sys.stderr)


class Level(StrEnum):
    VIOLATION = "violation"  # a MUST is broken; the input does not conform
    WARNING = "warning"  # a rule asks for a report; the input still conforms
    INFO = "info"  # a SHOULD is not followed


@dataclass(frozen=True)
class Report:
    level: Level
    rule: str  # "schema", "signature", R1 to R17, or a profile rule such as regulated/P1
    message: str
    path: str  # JSONPath into the input document

    def __str__(self) -> str:
        return one_line(f"{self.level} [{self.rule}] {self.path}: {self.message}")

    def as_dict(self) -> dict[str, str]:
        return {"level": self.level, "rule": self.rule, "message": self.message, "path": self.path}


@dataclass
class Result:
    reports: list[Report] = field(default_factory=list)
    signers: list[dict[str, str]] = field(default_factory=list)  # as verified, like `identity`
    subjects: list[dict[str, str]] = field(default_factory=list)  # digests of a passport's files

    @property
    def conforms(self) -> bool:
        return not any(r.level is Level.VIOLATION for r in self.reports)
