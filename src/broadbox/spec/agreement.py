"""Test H1 of contract 4.10 and 13.7: the specification is complete, and its choice lines agree with
`sandbox.json`. Also the `not sure` flags of test H3.

Contract 13.7 gives both halves to H1 ("Every required written answer of the template is present; each of the
eight choice lines (B1 to B8) holds a known option and equals its `sandbox.json` entry") and gives H2 to the
example request running on a check world. Every problem here therefore carries the test id H1 (or H3 for a
`not sure`). See `AGENTS.md` in this folder.
"""

from __future__ import annotations

import math
from fractions import Fraction

from ..config import availability
from . import template as T
from .problems import FLAG, HARD_FAILURE, HIDDEN_FILE, SpecProblem
from .reader import SpecLine, Specification
from .budget import not_sure_budget
from .words import format_number

_ELSEWHERE_DEFAULT = {"reports": "no", "held_out": "no", "rule": "secret"}
_REAL_THING = ("real_names", "coded_names")


def _num(d) -> str:
    return "nothing" if d is None else format_number(d)


def _where(spec_line: T.LineSpec) -> str:
    h = spec_line.heading
    return f"under heading {h} ({T.HEADINGS[h]})" if h else "at the top, under the title"


def _template_line(spec_line: T.LineSpec) -> str:
    if spec_line.kind == T.TITLE:
        return "# Specification: <the name of the sandbox>"
    if spec_line.kind == T.EXAMPLE:
        return f"{spec_line.label}: | <one request> | <its report> |"
    body = ", ".join(f"<{p}>" for p in spec_line.prompt) if spec_line.prompt else spec_line.default or ""
    return f"{spec_line.label}: {body}"


def _h1(ln: SpecLine | None, spec_line: T.LineSpec, message: str, **kw) -> SpecProblem:
    return SpecProblem(test="H1", severity=HARD_FAILURE, line=spec_line.id, label=spec_line.label,
                       line_number=ln.line_number if ln else None, message=message,
                       variant=kw.pop("variant", ln.variant if ln else None), **kw)


def _requests_sent(sandbox, spec: Specification) -> bool:
    """Whether the agent sends requests: experiments, or one design as its final submission (A5's rule)."""
    if sandbox is not None:
        return any((v.budget is None or v.budget > 0) or any(f.type == "request" for f in
                   v.final_submission.fields.values()) for v in _variants(sandbox))
    b2 = spec.line("B2")
    return not (b2 is not None and b2.option_value == "no")


def _variants(sandbox, task=None):
    if sandbox is None:
        return ()
    if task is not None:
        return sandbox.task(task).variants
    return sandbox.variants


# --- completeness ------------------------------------------------------------------------------------------

def completeness_problems(spec: Specification, sandbox=None, *, hidden_notes: Specification | None = None,
                          task: str | None = None, possible_requests: int | None = None) -> list[SpecProblem]:
    """H1, first half: every required line is present, holds text and, for a choice, a known option.

    `sandbox` (a `broadbox.config.Sandbox`) decides the conditional lines (A5, A7 and A11 when the agent sends
    requests; the budget when experiments exist) and which variants a named line may name. Without it the
    specification's own Results line decides. `hidden_notes` is `private/HIDDEN.md` as read; when given, A13
    is required for written rules and wherever the agent is not told the real thing. `possible_requests` is
    the number of different requests the agent could send, which a `not sure` budget needs.
    """
    out = list(spec.problems)
    variants = _variants(sandbox, task)
    variant_names = [v.name for v in variants]
    requests = _requests_sent(sandbox, spec)
    experiments = (any(v.budget is None or v.budget > 0 for v in variants) if variants
                   else not (spec.line("B2") is not None and spec.line("B2").option_value == "no"))
    required = {"A1.name", "A1.authors", "A2", "A3", "B1", "A4.known", "A4.bought", "A4.never_shown", "B8",
                "A14", "A8", "A9"}
    if requests:
        required |= {"A5", "A7", "A11"}
    if experiments:
        required.add("B3")

    for ln in spec.lines:
        sl = ln.spec
        if ln.variant and variants and ln.variant not in variant_names:
            out.append(_h1(ln, sl, f"Line {ln.line_number}, `{sl.label} ({ln.variant})`: sandbox.json has no "
                           f"variant named \"{ln.variant}\". Its variants are: {', '.join(variant_names)}. "
                           "Correct the name in parentheses.", expected=", ".join(variant_names)))
        if ln.blank:
            out.append(_h1(ln, sl, f"Line {ln.line_number}, `{sl.label}`: still holds the template's prompt. "
                           f"Write {sl.expected}.", expected=sl.expected, spec_value=ln.value))
        elif ln.partly_blank:
            out.append(_h1(ln, sl, f"Line {ln.line_number}, `{sl.label}`: still holds part of the template's "
                           "prompt, the text in angle brackets. Replace it with the answer.",
                           expected=sl.expected, spec_value=ln.value))
        elif not ln.value:
            out.append(_h1(ln, sl, f"Line {ln.line_number}, `{sl.label}`: is empty. Write {sl.expected}.",
                           expected=sl.expected))
        elif ln.not_sure and not sl.has_default and sl.kind != T.BUDGET:
            out.append(_h1(ln, sl, f"Line {ln.line_number}, `{sl.label}`: `not sure` cannot be used here, "
                           f"because this line has no default. Ask the scientist and write {sl.expected}.",
                           expected=sl.expected, spec_value=ln.value))
        elif ln.not_sure and sl.kind == T.BUDGET and possible_requests is None:
            out.append(_h1(ln, sl, f"Line {ln.line_number}, `Budget`: `not sure` gives a quarter of everything "
                           "the agent could ask for, and BroadBox cannot count that here. Ask the scientist and "
                           "write a number of experiments.", expected=sl.expected, spec_value=ln.value))

    for sl in T.LINES:
        if sl.id not in required:
            continue
        present = spec.all(sl.id)
        if variants:
            missing_for = [n for n in variant_names if spec.line(sl.id, n) is None]
            if not missing_for:
                continue
            if present:
                out.append(_h1(None, sl, f"`{sl.label}` has no line for the variant(s) "
                               f"{', '.join(missing_for)}. Add `{sl.label} ({missing_for[0]}): ...`, or one "
                               "line with no variant name that applies to every variant.",
                               variant=missing_for[0], expected=sl.expected))
                continue
        elif present:
            continue
        out.append(_h1(None, sl, f"`{sl.label}` is missing. Add this line {_where(sl)}: `{_template_line(sl)}`.",
                       expected=sl.expected))

    if hidden_notes is not None:
        out.extend(_hidden_problems(spec, hidden_notes, variants))
    return out


def _hidden_problems(spec, hidden, variants) -> list[SpecProblem]:
    out = [p for p in hidden.problems]
    kinds = {v.oracle.kind for v in variants} or {spec.line("B1").option_value if spec.line("B1") else None}
    contexts = set()
    for v in variants or [None]:
        name = v.name if v else None
        b7 = spec.line("B7", name) or hidden.line("B7", name)
        if b7 is not None and b7.option_value:
            contexts.add(b7.option_value)
        elif v is not None and v.framing.context:
            contexts.add(v.framing.context)
    need = "dry" in kinds or any(c not in _REAL_THING for c in contexts)
    a13 = hidden.line("A13")
    sl = T.HIDDEN_BY_ID["A13"]
    if a13 is not None and (a13.blank or a13.partly_blank or not a13.value):
        out.append(SpecProblem("H1", HARD_FAILURE, "A13", sl.label, a13.line_number,
                               f"Line {a13.line_number} of {HIDDEN_FILE}, `{sl.label}`: still holds the template's "
                               f"prompt or is empty. Write {sl.expected}.", expected=sl.expected, file=HIDDEN_FILE))
    elif a13 is None and need:
        why = ("the sandbox runs on rules the team wrote" if "dry" in kinds
               else "the agent is not told the real thing")
        out.append(SpecProblem("H1", HARD_FAILURE, "A13", sl.label, None,
                               f"`{sl.label}` is missing from {HIDDEN_FILE}. It is required because {why}. Write "
                               f"`{sl.label}: <{sl.prompt[0]}>`; \"not known\" is a valid answer.",
                               expected=sl.expected, file=HIDDEN_FILE))
    return out


def not_sure_problems(spec: Specification) -> list[SpecProblem]:
    """H3's second part: each choice answered `not sure` takes its default and raises a flag."""
    out = []
    for ln in spec.not_sure:
        sl = ln.spec
        if sl.kind == T.BUDGET:
            took = "a quarter of everything the agent could ask for"
        elif sl.has_default:
            took = "the default" + (f", {sl.default}" if sl.default != "by kind" else "")
        else:
            continue
        out.append(SpecProblem("H3", FLAG, sl.id, sl.label, ln.line_number,
                               f"Line {ln.line_number}, `{sl.label}`: `not sure` takes {took}. The core team is "
                               "told that this default was taken without a decision.", variant=ln.variant,
                               spec_value=ln.value))
    return out


# --- agreement ---------------------------------------------------------------------------------------------

def agreement_problems(spec: Specification, sandbox, *, task: str | None = None,
                       hidden_notes: Specification | None = None, private_framing: dict | None = None,
                       possible_requests: int | None = None, specimens: int | None = None) -> list[SpecProblem]:
    """H1, second half: each choice line (B1 to B8) equals its `sandbox.json` entry, variant by variant.

    An absent line stands for its default, and then the entry must be absent or at its default. A line written
    with a variant's name applies to that variant only. `hidden_notes` and `private_framing` (variant name ->
    `{"origin", "context"}` from `private/variants.json`) serve B6 and B7 kept in the private files.
    `possible_requests` resolves a `not sure` budget; `specimens` (how many entities the held-out pick draws
    from) resolves a held-out count written as a share, such as "a quarter". Without them those two
    comparisons are skipped.
    """
    if sandbox is None:
        return []
    out: list[SpecProblem] = []
    built = availability()
    variants = _variants(sandbox, task)
    several = len(variants) > 1
    for v in variants:
        ctx = _Ctx(spec, v, several, hidden_notes, private_framing, built)
        kind = ctx.compare_kind()
        ctx.compare_budget(possible_requests)
        ctx.compare_held_out(kind, specimens)
        ctx.compare_framing(kind)
        out.extend(ctx.problems)
    out.extend(_compare_release(spec, sandbox))
    out.extend(_compare_elsewhere(spec, sandbox, variants, several))
    seen, unique = set(), []
    for p in out:
        key = (p.line, p.entry, p.message)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


class _Ctx:
    def __init__(self, spec, variant, several, hidden, private_framing, built):
        self.spec = spec
        self.v = variant
        self.several = several
        self.hidden = hidden
        self.private = (private_framing or {}).get(variant.name)
        self.built = built
        self.problems: list[SpecProblem] = []

    def line(self, line_id):
        return self.spec.line(line_id, self.v.name)

    def entry(self, path):
        return self.v.written.get(path, path)

    def disagree(self, line_id, ln, entry, spec_value, config_value, fix, *, file=None, absent=False):
        sl = T.BY_ID[line_id]
        who = f" for the variant \"{self.v.name}\"" if self.several else ""
        if absent:
            said = f"`{sl.label}` is not written{who}, which means the default ({spec_value})"
        else:
            said = f"`{sl.label}` says {spec_value}{who}"
        msg = f"{said}, but `{self.entry(entry)}` in sandbox.json is {config_value}. {fix}"
        kw = {"file": file} if file else {}
        self.problems.append(SpecProblem(
            "H1", HARD_FAILURE, sl.id, sl.label, ln.line_number if ln else None, msg,
            variant=self.v.name if self.several else (ln.variant if ln else None), entry=self.entry(entry),
            spec_value=spec_value, config_value=config_value, expected=sl.expected, **kw))

    def compare_kind(self):
        ln = self.line("B1")
        cfg = self.v.oracle.kind
        if ln is None or ln.option_value is None:
            return cfg
        if ln.option_value != cfg:
            self.disagree("B1", ln, "oracle.kind", f"\"{ln.option}\" (`oracle.kind`: `{ln.option_value}`)",
                          f"`{cfg}`" + (f" (\"{T.option_text(T.BY_ID['B1'], cfg)}\")" if cfg else ""),
                          f"Set `oracle.kind` to `{ln.option_value}`, or ask the scientist whether the Oracle "
                          "line is wrong.")
        return ln.option_value

    def compare_budget(self, possible_requests):
        budget = self.v.budget
        b2 = self.line("B2")
        b3 = self.line("B3")
        results_before = b2.option_value if b2 is not None and b2.option_value else "yes"
        absent2 = b2 is None
        b2_text = "\"" + (b2.option if b2 is not None and b2.option else T.BY_ID["B2"].default) + "\""
        if results_before == "no":
            if budget is not None and budget != 0:
                self.disagree("B2", b2, "budget", b2_text + " (a budget of 0)", _num(budget),
                              "A final answer with no results before it is a budget of 0. Set `budget` to 0, "
                              "or ask the scientist whether the agent should see results first.", absent=absent2)
            if b3 is not None and b3.number is not None and b3.number != 0:
                self.problems.append(SpecProblem(
                    "H1", HARD_FAILURE, "B3", "Budget", b3.line_number,
                    f"Line {b3.line_number}, `Budget` says {_num(b3.number)}, but `Results before the final "
                    "answer` says no, which means a budget of 0. Ask the scientist which is meant; with no "
                    "results before the final answer the line is `Budget: 0` or left out.",
                    variant=b3.variant, entry=self.entry("budget"), spec_value=_num(b3.number),
                    config_value=_num(budget)))
            return
        if budget is not None and budget == 0:
            self.disagree("B2", b2, "budget", b2_text, "0 (no experiments)",
                          "A budget of 0 means no results before the final answer. Set `budget` to the Budget "
                          "line's number, or change the Results line to `no` with the scientist's agreement.",
                          absent=absent2)
            return
        if b3 is None:
            return
        if b3.number is not None and budget is not None and b3.number != budget:
            self.disagree("B3", b3, "budget", _num(b3.number), _num(budget),
                          f"Set `budget` to {_num(b3.number)}, or ask the scientist before changing the Budget "
                          "line.")
        if b3.not_sure and possible_requests:
            quarter = not_sure_budget(possible_requests)
            if budget is not None and budget != quarter:
                self.disagree("B3", b3, "budget", f"`not sure`, which gives a quarter of the {possible_requests} "
                              f"possible requests, {quarter}", _num(budget), f"Set `budget` to {quarter}.")

    def compare_held_out(self, kind, specimens):
        if not self.built.get("held_out", True):
            return
        ln = self.line("B4")
        sets = self.v.held_out
        if ln is not None and ln.option_value is not None:
            mode, details, absent = ln.option_value, dict(ln.held_out), False
            said = f"\"{ln.option}" + (f", {ln.comment}" if ln.comment else "") + "\""
        else:
            absent = ln is None
            if kind == "replay":
                mode = "listed"
                details = {"count": None, "fraction": Fraction(1, 4), "kind": "new_entity", "picked_by": "broadbox"}
                said = "told to the agent, a quarter of the specimens, whole, picked by BroadBox"
            else:
                mode, details, said = "none", {}, "none"
            if ln is not None and ln.not_sure:
                said = f"`not sure`, which takes the default: {said}"
                absent = False
        cfg_desc = _held_out_words(sets)
        if mode == "none":
            if sets:
                self.disagree("B4", ln, "held_out", said, cfg_desc,
                              "Remove the `held_out` entry, or ask the scientist to write the held-out cases.",
                              absent=absent)
            return
        if not sets:
            self.disagree("B4", ln, "held_out", said, "absent (nothing is held out)",
                          f"Add a `held_out` set with `\"mode\": \"{mode}\"`, or ask the scientist whether "
                          "nothing should be held out.", absent=absent)
            return
        wrong_mode = [s for s in sets.values() if s.mode != mode]
        if wrong_mode:
            if all(s.mode == "secret" for s in wrong_mode) and mode == "secret":
                return
            s = wrong_mode[0]
            self.disagree("B4", ln, f"held_out.{s.name}.mode", said, f"`{s.mode}`",
                          f"Set `held_out.{s.name}.mode` to `{mode}`, or ask the scientist whether the agent is "
                          "told the held-out cases.", absent=absent)
            return
        new_kind = details.get("kind")
        for s in sets.values():
            if new_kind and s.kind != new_kind:
                what = "whole things the agent can never measure" if new_kind == "new_entity" else \
                    "settings of things it can otherwise measure"
                self.disagree("B4", ln, f"held_out.{s.name}.kind", said + f" ({what})", f"`{s.kind}`",
                              f"Set `held_out.{s.name}.kind` to `{new_kind}`.", absent=absent)
            pick = s.cases.get("pick") if isinstance(s.cases, dict) else None
            picked_by = details.get("picked_by")
            if picked_by == "broadbox" and pick is None:
                self.disagree("B4", ln, f"held_out.{s.name}.cases", said + " (picked by BroadBox)",
                              f"`{s.cases}`", f"Set `held_out.{s.name}.cases` to `{{\"pick\": n}}`.", absent=absent)
                continue
            if picked_by == "creator" and pick is not None:
                self.disagree("B4", ln, f"held_out.{s.name}.cases", said + " (listed by the team)",
                              f"`{{\"pick\": {pick}}}`", f"Point `held_out.{s.name}.cases` at the team's list "
                              "(`private:<file>`), or ask whether BroadBox should pick.", absent=absent)
                continue
            if pick is None:
                continue
            count = details.get("count")
            frac = details.get("fraction")
            if count is not None and pick != count:
                self.disagree("B4", ln, f"held_out.{s.name}.cases", said + f" ({count} cases)",
                              f"`{{\"pick\": {pick}}}`", f"Set `held_out.{s.name}.cases` to "
                              f"`{{\"pick\": {count}}}`, or ask the scientist before changing the count.",
                              absent=absent)
            elif count is None and frac is not None and specimens:
                lo, hi = math.floor(specimens * frac), math.ceil(specimens * frac)
                if pick not in (lo, hi):
                    self.disagree("B4", ln, f"held_out.{s.name}.cases", said + f" ({lo} of {specimens})",
                                  f"`{{\"pick\": {pick}}}`", f"Set `held_out.{s.name}.cases` to "
                                  f"`{{\"pick\": {lo}}}`.", absent=absent)

    def compare_framing(self, kind):
        for line_id, attr, defaults in (("B6", "origin", T.FRAMING_ORIGIN_DEFAULT),
                                        ("B7", "context", T.FRAMING_CONTEXT_DEFAULT)):
            if not self.built.get(f"framing.{attr}", True):
                continue
            ln = self.line(line_id)
            file = None
            if ln is None and self.hidden is not None:
                ln = self.hidden.line(line_id, self.v.name)
                file = HIDDEN_FILE if ln is not None else None
            if self.private is not None and attr in self.private:
                cfg, where = self.private[attr], f"framing.{attr}"
                if ln is None:
                    continue
            else:
                cfg, where = getattr(self.v.framing, attr), f"framing.{attr}"
            sl = T.BY_ID[line_id]
            if ln is not None and ln.option_value is not None:
                want, said, absent = ln.option_value, f"\"{ln.option}\"", False
            elif ln is not None and not ln.not_sure:
                continue
            else:
                if kind not in defaults:
                    continue
                want = defaults[kind]
                said = f"\"{T.option_text(sl, want)}\" for this kind of oracle"
                absent = ln is None
                if ln is not None:
                    said = "`not sure`, which takes the default " + said
            if cfg != want:
                self.disagree(line_id, ln, where, said + f" (`{want}`)",
                              f"`{cfg}` (\"{T.option_text(sl, cfg)}\")",
                              f"Set `framing.{attr}` to `{want}`" + (" or leave it out, since that is the default"
                                                                    if want == defaults.get(kind) else "")
                              + ", or ask the scientist whether the line is wrong.", file=file, absent=absent)


def _held_out_words(sets) -> str:
    if not sets:
        return "absent"
    parts = []
    for s in sets.values():
        parts.append(f"`{s.name}` (mode `{s.mode}`, kind `{s.kind}`, cases `{s.cases}`)")
    return "; ".join(parts)


def _compare_release(spec, sandbox) -> list[SpecProblem]:
    ln = spec.line("B5")
    want = ln.option_value if ln is not None and ln.option_value is not None else False
    cfg = sandbox.release_public_review
    if cfg == want:
        return []
    sl = T.BY_ID["B5"]
    said = f"\"{ln.option}\"" if ln is not None and ln.option else "not written, which means \"not without my consent\""
    return [SpecProblem("H1", HARD_FAILURE, "B5", sl.label, ln.line_number if ln else None,
                        f"`Public release` says {said}, but `release.public_review` in sandbox.json is "
                        f"{str(cfg).lower()}. Set it to {str(want).lower()}" + (" or leave it out" if not want else "")
                        + ".", entry="release.public_review", spec_value=said,
                        config_value=str(cfg).lower(), expected=sl.expected)]


def _compare_elsewhere(spec, sandbox, variants, several) -> list[SpecProblem]:
    out = []
    sl = T.BY_ID["B8"]
    for v in variants:
        ln = spec.line("B8", v.name)
        if ln is None or ln.option_value is None:
            continue
        cfg = {k: v.elsewhere.get(k, d) for k, d in _ELSEWHERE_DEFAULT.items()}
        at_default = cfg == _ELSEWHERE_DEFAULT
        cfg_words = ", ".join(f"{k}: {cfg[k]}" for k in ("reports", "held_out", "rule"))
        entry = v.written.get("elsewhere", "elsewhere")
        problem = None
        if ln.option_value == "nowhere" and not at_default:
            problem = ("Remove the `elsewhere` entry, or ask the scientist whether the data exists somewhere "
                       "else.")
        elif ln.option_value == "dont_know" and not (cfg["reports"] == "published" and cfg["held_out"] == "published"):
            problem = ("\"don't know\" is written as `published` for each part: set `elsewhere.reports` and "
                       "`elsewhere.held_out` to `published`.")
        elif ln.option_value in ("published", "measured_by_others") and at_default:
            problem = ("Ask the scientist the follow-up questions about where else this exists, and write the "
                       "answers into `elsewhere`.")
        if problem:
            who = f" for the variant \"{v.name}\"" if several else ""
            out.append(SpecProblem("H1", HARD_FAILURE, "B8", sl.label, ln.line_number,
                                   f"`{sl.label}` says \"{ln.option}\"{who}, but `{entry}` in sandbox.json is "
                                   f"{'absent' if at_default else cfg_words}. {problem}",
                                   variant=v.name if several else None, entry=entry, spec_value=ln.option,
                                   config_value="absent" if at_default else cfg_words, expected=sl.expected))
    return out
