"""Reads `SPECIFICATION.md` and `private/HIDDEN.md` line by line (contract 4.3, "How a line is read").

The reader never raises. Every line it can place gets its template id; a line it cannot read becomes an H1
problem that names the line and says what was expected.

Reading rules, beyond the contract's:

- A line runs from its label to the next label, heading or the "Hidden information" marker. Its physical lines
  are joined with single spaces, so a choice line wrapped onto a second line (as the template prints B1, B6 and
  B7) is read as one value. Blank lines inside an answer are kept as paragraph breaks; trailing ones dropped.
- Labels are matched without regard to case, extra spaces, a leading list dash, or bold (`**Question:**`).
  A label that is a close misspelling of a known one is read as that line and reported.
- "(default)" anywhere in a value is a mark, not part of the answer (the example's held-out line has text
  after it). "(drafted by the assistant, confirmed)" anywhere in a written answer is a mark too: an assistant
  often puts it right after the sentence it drafted, before the scientist's own words.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from . import template as T
from .problems import HARD_FAILURE, HIDDEN_FILE, SPEC_FILE, SpecProblem

_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', " ": " "})
_EMPH = re.compile(r"(\*\*|__)")
_BULLET = r"^\s*(?:[-*+•]\s+)?(?:\*\*|__)?\s*"
_HEADING = re.compile(r"^\s*(#{1,6})\s*(?P<text>.*?)\s*#*\s*$")
_NEAR_LABEL = re.compile(_BULLET + r"(?P<label>[A-Za-z][A-Za-z' ,;()\-]{1,80}?)\s*(?:\*\*|__)?\s*:")
_PROMPT = re.compile(r"<([^<>]*)>")
_DEFAULT = re.compile(r"\(\s*default\s*\)", re.IGNORECASE)
_DRAFTED = re.compile(r"\(\s*drafted by the assistant\s*,\s*confirmed\s*\)", re.IGNORECASE)
# After a full stop the mark takes its own full stop with it ("X. (mark)." reads "X."); elsewhere it goes alone and
# the answer keeps its punctuation ("X (mark). Y" reads "X. Y").
_DRAFTED_AFTER_STOP = re.compile(r"(?<=[.!?])[ \t]*" + _DRAFTED.pattern + r"(?:[ \t]*\.)?", re.IGNORECASE)
_DRAFTED_ANYWHERE = re.compile(r"[ \t]*" + _DRAFTED.pattern, re.IGNORECASE)
_NUMBER = re.compile(r"^(?P<int>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<frac>\d+))?(?![\w.])")
_FRACTIONS = {"a quarter": Fraction(1, 4), "one quarter": Fraction(1, 4), "a third": Fraction(1, 3),
              "one third": Fraction(1, 3), "half": Fraction(1, 2), "a half": Fraction(1, 2),
              "a fifth": Fraction(1, 5), "a tenth": Fraction(1, 10), "one tenth": Fraction(1, 10)}
_PROMPTS = T.all_prompt_segments()


def norm(text: str) -> str:
    """Lower case, straight quotes, no bold markers or backticks, single spaces."""
    text = _EMPH.sub("", text.translate(_QUOTES)).replace("`", "")
    return " ".join(text.lower().split())


@dataclass
class SpecLine:
    """One line of the specification as read.

    `value` is the answer after the label with the marks removed and wrapped lines joined. For a choice line,
    `option` is the contract's option text it starts with and `option_value` what that becomes in
    `sandbox.json`; `comment` is whatever follows. A `not sure` choice has `not_sure` set and, where the line
    has a default, `option` set to that default (for B6, B7 and B4 the default depends on B1, so `option` stays
    None and the agreement test works it out). For the budget, `number` is the number written.
    """

    id: str
    label: str
    kind: str
    line_number: int
    end_line: int
    written_label: str
    variant: str | None = None
    raw: list[str] = field(default_factory=list)
    value: str = ""
    blank: bool = False
    partly_blank: bool = False
    default_mark: bool = False
    drafted_mark: bool = False
    not_sure: bool = False
    option: str | None = None
    option_value: object = None
    comment: str = ""
    number: Decimal | None = None
    held_out: dict = field(default_factory=dict)
    cells: tuple[str, ...] = ()

    @property
    def spec(self) -> T.LineSpec:
        return T.BY_ID.get(self.id) or T.HIDDEN_BY_ID[self.id]

    @property
    def answered(self) -> bool:
        """The line holds an answer: not blank and, for a choice, an option or `not sure`."""
        if self.blank or not self.value:
            return False
        if self.kind in (T.CHOICE, T.HELD_OUT):
            return self.option is not None or self.not_sure
        if self.kind == T.BUDGET:
            return self.number is not None or self.not_sure
        return True


@dataclass
class Specification:
    """A read specification (or hidden-notes file): its lines in file order and the reading problems."""

    path: Path | None
    lines: list[SpecLine]
    problems: list[SpecProblem]
    file: str = SPEC_FILE
    unread: list[tuple[int, str]] = field(default_factory=list)  # lines outside any answer

    def line(self, line_id: str, variant: str | None = None) -> SpecLine | None:
        """The variant's own line when it has one, otherwise the line that applies to every variant."""
        own = None
        shared = None
        for ln in self.lines:
            if ln.id != line_id:
                continue
            if variant is not None and ln.variant == variant and own is None:
                own = ln
            if ln.variant is None and shared is None:
                shared = ln
        return own or shared

    def all(self, line_id: str) -> list[SpecLine]:
        return [ln for ln in self.lines if ln.id == line_id]

    @property
    def variants_named(self) -> list[str]:
        out = []
        for ln in self.lines:
            if ln.variant and ln.variant not in out:
                out.append(ln.variant)
        return out

    @property
    def not_sure(self) -> list[SpecLine]:
        """Choices answered `not sure`: each is a default taken without a decision."""
        return [ln for ln in self.lines if ln.not_sure]

    @property
    def drafted(self) -> list[SpecLine]:
        """Written answers the assistant drafted and the scientist confirmed."""
        return [ln for ln in self.lines if ln.drafted_mark]

    @property
    def title(self) -> str | None:
        ln = self.line("A1.name") or self.line("A13.title")
        return ln.value if ln and ln.answered else None

    @property
    def authors(self) -> list[str]:
        ln = self.line("A1.authors")
        if not ln or not ln.answered:
            return []
        parts = re.split(r",|\band\b|;", ln.value)
        return [p.strip() for p in parts if p.strip()]


def _label_patterns(specs):
    pats = []
    for spec in specs:
        if spec.kind == T.TITLE:
            continue
        for alias in spec.labels:
            words = alias.split()
            body = r"\s+".join(re.escape(w) for w in words)
            pat = re.compile(
                _BULLET + body + r"\s*(?:\*\*|__)?\s*(?:\((?P<variant>[^()]*)\))?\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?"
                r"(?P<value>.*)$", re.IGNORECASE)
            pats.append((len(alias), pat, spec, alias))
    pats.sort(key=lambda p: -p[0])
    return pats


_SPEC_PATTERNS = _label_patterns(T.LINES)
_HIDDEN_PATTERNS = _label_patterns(T.HIDDEN_LINES)
_SPEC_TITLE = re.compile(r"^\s*#\s*Specification\b\s*(?:[:\-–—]\s*(?P<value>.*))?$", re.IGNORECASE)
_HIDDEN_TITLE = re.compile(r"^\s*#\s*Hidden\s+notes\b\s*(?:[:\-–—]\s*(?P<value>.*))?$", re.IGNORECASE)


class _Reader:
    def __init__(self, text: str, path, hidden: bool):
        self.hidden = hidden
        self.file = HIDDEN_FILE if hidden else SPEC_FILE
        self.specs = T.HIDDEN_LINES if hidden else T.LINES
        self.patterns = _HIDDEN_PATTERNS if hidden else _SPEC_PATTERNS
        self.title_re = _HIDDEN_TITLE if hidden else _SPEC_TITLE
        self.title_spec = self.specs[0]
        self.text = text
        self.path = path
        self.lines: list[SpecLine] = []
        self.problems: list[SpecProblem] = []
        self.unread: list[tuple[int, str]] = []
        self.current: SpecLine | None = None
        self.parts: list[str] = []

    def problem(self, ln: SpecLine | None, message: str, *, line_id=None, label=None, number=None,
                expected=None, value=None):
        self.problems.append(SpecProblem(
            test="H1", severity=HARD_FAILURE, line=ln.id if ln else line_id,
            label=ln.label if ln else label, line_number=ln.line_number if ln else number, message=message,
            variant=ln.variant if ln else None, expected=expected, spec_value=value, file=self.file))

    def close(self):
        ln = self.current
        if ln is None:
            return
        while self.parts and self.parts[-1] == "":
            self.parts.pop()
            ln.raw.pop()
        paragraphs, cur = [], []
        for part in self.parts:
            if part == "":
                if cur:
                    paragraphs.append(" ".join(cur))
                cur = []
            else:
                cur.append(part)
        if cur:
            paragraphs.append(" ".join(cur))
        ln.value = "\n\n".join(paragraphs).strip()
        ln.end_line = ln.line_number + len(ln.raw) - 1
        self.finish(ln)
        self.lines.append(ln)
        self.current = None
        self.parts = []

    def open(self, spec: T.LineSpec, number: int, raw: str, value: str, variant: str | None, written: str):
        self.close()
        self.current = SpecLine(id=spec.id, label=spec.label, kind=spec.kind, line_number=number, end_line=number,
                                written_label=written, variant=(variant or "").strip() or None, raw=[raw])
        self.parts = [value.strip()]

    def match_label(self, line: str):
        for _, pat, spec, alias in self.patterns:
            m = pat.match(line)
            if m:
                return spec, m.group("value"), m.group("variant"), alias
        return None

    def run(self):
        for number, raw in enumerate(self.text.splitlines(), start=1):
            line = raw.translate(_QUOTES)
            stripped = line.strip()
            m = self.title_re.match(line)
            if m:
                self.open(self.title_spec, number, raw, m.group("value") or "", None, self.title_spec.label)
                self.close()
                continue
            if _HEADING.match(line):
                self.close()
                continue
            if norm(stripped).strip(" :*_") == norm(T.HIDDEN_INFORMATION_MARKER):
                self.close()
                continue
            found = self.match_label(line)
            if found:
                spec, value, variant, alias = found
                self.open(spec, number, raw, value, variant, alias)
                continue
            near = _NEAR_LABEL.match(line)
            if near:
                spec = self.near_label(near.group("label"))
                if spec is not None:
                    written = near.group("label").strip()
                    self.open(spec, number, raw, line[near.end():], None, written)
                    self.problem(self.current, f"Line {number}: the label \"{written}\" is not one BroadBox "
                                 f"knows. Did you mean \"{spec.label}\"? Write `{spec.label}: ...`.",
                                 expected=f"{spec.label}: {spec.expected}")
                    continue
            if self.current is not None:
                self.current.raw.append(raw)
                self.parts.append(stripped)
            elif stripped:
                self.unread.append((number, raw))
        self.close()
        self.check_duplicates()

    def near_label(self, written: str):
        target = norm(written)
        best, best_ratio = None, 0.0
        for spec in self.specs:
            if spec.kind == T.TITLE:
                continue
            for alias in spec.labels:
                ratio = difflib.SequenceMatcher(None, target, norm(alias)).ratio()
                if ratio > best_ratio:
                    best, best_ratio = spec, ratio
        return best if best_ratio >= 0.8 else None

    def check_duplicates(self):
        seen = {}
        for ln in self.lines:
            key = (ln.id, ln.variant)
            if key in seen:
                first = seen[key]
                where = f" for the variant \"{ln.variant}\"" if ln.variant else ""
                self.problem(ln, f"Line {ln.line_number}: `{ln.label}` is written twice{where} (lines "
                             f"{first.line_number} and {ln.line_number}). Keep one of them.",
                             expected=f"one `{ln.label}` line{where}")
            else:
                seen[key] = ln

    # --- one line ----------------------------------------------------------------------------------------

    def finish(self, ln: SpecLine):
        value = ln.value
        if _DRAFTED.search(value):
            ln.drafted_mark = True
            value = _DRAFTED_ANYWHERE.sub("", _DRAFTED_AFTER_STOP.sub("", value))
            value = re.sub(r"[ \t]+([.,;])", r"\1", value)
            value = re.sub(r"\n[ \t]+", "\n", re.sub(r"\n{3,}", "\n\n", value)).strip()
        if _DEFAULT.search(value):
            ln.default_mark = True
            value = _DEFAULT.sub("", value)
            value = re.sub(r"\s+([.,;])", r"\1", value)
            value = re.sub(r"[ \t]+", " ", value).strip()
        ln.value = value
        segments = [" ".join(s.lower().split()) for s in _PROMPT.findall(value)]
        outside = _PROMPT.sub("", value)
        if segments and not re.search(r"[A-Za-z0-9]", outside):
            ln.blank = True
        elif any(s in _PROMPTS for s in segments):
            ln.partly_blank = True
        if ln.blank or not value:
            return
        if ln.kind in (T.CHOICE, T.HELD_OUT):
            self.choice(ln)
        elif ln.kind == T.BUDGET:
            self.budget(ln)
        elif ln.kind == T.EXAMPLE:
            self.example(ln)

    def choice(self, ln: SpecLine):
        spec = ln.spec
        v = norm(ln.value)
        if _starts(v, T.NOT_SURE):
            ln.not_sure = True
            ln.comment = v[len(T.NOT_SURE):].strip(" ,;:.-")
            if spec.default and spec.default != "by kind":
                o = next(o for o in spec.options if o.text == spec.default)
                ln.option, ln.option_value = o.text, o.value
            return
        options = sorted(spec.options + spec.extra_options, key=lambda o: -len(o.text))
        for o in options:
            if _starts(v, norm(o.text)):
                canonical = next((c for c in spec.options if c.value == o.value), o)
                ln.option, ln.option_value = canonical.text, canonical.value
                ln.comment = v[len(norm(o.text)):].strip(" ,;:.-")
                if ln.kind == T.HELD_OUT:
                    ln.held_out = _held_out_details(ln.comment)
                return
        head = " ".join(v.split()[:6])
        guess = difflib.get_close_matches(head, [norm(o.text) for o in spec.options], n=1, cutoff=0.5)
        hint = f" Did you mean \"{guess[0]}\"?" if guess else ""
        shown = ln.value if len(ln.value) <= 80 else ln.value[:77] + "..."
        self.problem(ln, f"Line {ln.line_number}, `{ln.label}`: \"{shown}\" does not start with one of the "
                     f"options.{hint} Write {spec.expected}"
                     + ("; or `not sure` to take the default." if spec.has_default else "."),
                     expected=spec.expected, value=ln.value)

    def budget(self, ln: SpecLine):
        v = norm(ln.value)
        if _starts(v, T.NOT_SURE):
            ln.not_sure = True
            return
        m = _NUMBER.match(v)
        if m:
            text = m.group("int").replace(",", "") + ("." + m.group("frac") if m.group("frac") else "")
            ln.number = Decimal(text)
            ln.comment = v[m.end():].strip(" ,;:.-")
            return
        self.problem(ln, f"Line {ln.line_number}, `Budget`: \"{ln.value}\" is not a number. Write the number of "
                     "experiments, such as `Budget: 60`, or `not sure`.", expected=ln.spec.expected, value=ln.value)

    def example(self, ln: SpecLine):
        text = ln.value.strip()
        cells = [c.strip() for c in text.strip("|").split("|")] if "|" in text else []
        if len(cells) == 2 and all(cells):
            ln.cells = tuple(cells)
            return
        self.problem(ln, f"Line {ln.line_number}, `Example`: expected one request and its report between bars, "
                     "such as `| Compound 17, 1 uM | 0.40, 0.45, 0.43 |`. Only the form is checked; the numbers "
                     "may be invented.", expected=ln.spec.expected, value=ln.value)


def _starts(value: str, option: str) -> bool:
    if not value.startswith(option):
        return False
    rest = value[len(option):]
    return not rest or not (rest[0].isalnum() or rest[0] == "'")


def _held_out_details(comment: str) -> dict:
    """How many cases, what is new about them and who picks them, from the words after the held-out option."""
    out: dict = {"count": None, "fraction": None, "kind": None, "picked_by": None}
    c = comment.lower()
    m = re.search(r"(?<![\w.])(\d+)\s*%", c)
    if m:
        out["fraction"] = Fraction(int(m.group(1)), 100)
    else:
        m = re.search(r"(?<![\w.])(\d+)(?![\w.]|\.\d)", c)
        if m:
            out["count"] = int(m.group(1))
        else:
            for words, frac in _FRACTIONS.items():
                if re.search(r"\b" + re.escape(words) + r"\b", c):
                    out["fraction"] = frac
                    break
    if re.search(r"\bwhole\b", c):
        out["kind"] = "new_entity"
    elif re.search(r"\bsettings?\b|\bconditions?\b", c):
        out["kind"] = "new_condition"
    if re.search(r"picked by broadbox|broadbox picks|chosen by broadbox|broadbox chooses", c):
        out["picked_by"] = "broadbox"
    elif re.search(r"\b(i|we) (list|listed|pick|picked|chose|choose)\b|listed by (me|us)|picked by (me|us)", c):
        out["picked_by"] = "creator"
    return out


def _read(source, hidden: bool, text: str | None = None) -> Specification:
    file = HIDDEN_FILE if hidden else SPEC_FILE
    path = Path(source) if source is not None else None
    try:
        if text is None:
            try:
                text = path.read_text(encoding="utf-8-sig")
            except FileNotFoundError:
                return Specification(path, [], [SpecProblem(
                    "H1", HARD_FAILURE, None, None, None, f"`{file}` was not found at {path}.", file=file)], file)
            except (OSError, UnicodeDecodeError) as exc:
                return Specification(path, [], [SpecProblem(
                    "H1", HARD_FAILURE, None, None, None,
                    f"`{file}` could not be read ({exc.__class__.__name__}). Save it as UTF-8 text.", file=file)],
                    file)
        text = text.lstrip("﻿")
        r = _Reader(text, path, hidden)
        r.run()
        return Specification(path, r.lines, r.problems, file, r.unread)
    except Exception as exc:  # the reader never raises; a defect here is reported, not thrown
        return Specification(path, [], [SpecProblem(
            "H1", HARD_FAILURE, None, None, None,
            f"BroadBox could not read `{file}` ({exc.__class__.__name__}: {exc}). This is a problem in BroadBox; "
            "keep the file for BroadBox.", file=file)], file)


def read_specification(path) -> Specification:
    """Read `SPECIFICATION.md` at `path` (a file, or a sandbox folder that holds it)."""
    p = Path(path)
    if p.is_dir():
        p = p / SPEC_FILE
    return _read(p, hidden=False)


def read_specification_text(text: str, path=None) -> Specification:
    return _read(path, hidden=False, text=text)


def read_hidden_notes(path) -> Specification:
    """Read `private/HIDDEN.md` at `path` (a file, or a sandbox folder)."""
    p = Path(path)
    if p.is_dir():
        p = p / HIDDEN_FILE
    return _read(p, hidden=True)


def read_hidden_notes_text(text: str, path=None) -> Specification:
    return _read(path, hidden=True, text=text)
