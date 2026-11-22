"""The 23 lines of the specification template (contract 4.3 to 4.5) and the lines of the hidden notes.

Each line has an id (A1.name, A2, B1, ...), the label the template writes, the labels people also write, the
template's prompt (the text in angle brackets), and for a choice line its options with the value each becomes
in `sandbox.json`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

TITLE = "title"
WRITTEN = "written"
CHOICE = "choice"
BUDGET = "budget"
HELD_OUT = "held_out"
EXAMPLE = "example"

NOT_SURE = "not sure"
DEFAULT_MARK = "(default)"
DRAFTED_MARK = "(drafted by the assistant, confirmed)"


@dataclass(frozen=True)
class Option:
    text: str          # as the contract writes it
    value: object      # what it becomes in sandbox.json


@dataclass(frozen=True)
class LineSpec:
    id: str
    label: str
    kind: str
    heading: int                    # the template heading it sits under; 0 above the first
    prompt: tuple[str, ...] = ()    # the template's angle-bracket prompts, in order
    aliases: tuple[str, ...] = ()
    options: tuple[Option, ...] = ()
    default: str | None = None      # the default as the template or contract writes it; None: no default
    entry: str | None = None        # the sandbox.json entry it agrees with (choices)
    extra_options: tuple[Option, ...] = field(default=())   # accepted spellings beyond the contract's list

    @property
    def labels(self) -> tuple[str, ...]:
        return (self.label,) + self.aliases

    @property
    def expected(self) -> str:
        """What the line should hold, in words, for a message."""
        if self.options:
            return "one of: " + "; ".join(o.text for o in self.options)
        if self.kind == BUDGET:
            return "a number of experiments"
        if self.kind == EXAMPLE:
            return "| one request | its report |"
        return "; ".join(self.prompt) if self.prompt else "an answer"

    @property
    def has_default(self) -> bool:
        return self.default is not None


B1_OPTIONS = (
    Option("recorded measurements", "replay"),
    Option("a predictive model", "damp"),
    Option("rules we wrote", "dry"),
    Option("a real lab", "wet"),
    Option("nothing is measured", "none"),
)
# Arya Rao's vocabulary (2026-11-18): the feedback is wet, damp or dry. Recorded measurements stay their own
# kind (contract 3.3) and sit in the damp track; "nothing is measured" has no oracle and is not a kind.
KIND_TAGS = {
    "replay": "replay, in the damp track",
    "damp": "damp",
    "dry": "dry",
    "wet": "wet",
    "none": "no oracle; every result is judged",
}
B1_PROMPT = " | ".join(f"{o.text} ({KIND_TAGS[o.value]})" for o in B1_OPTIONS)
B2_OPTIONS = (Option("yes, after each experiment", "yes"), Option("no", "no"))
B4_OPTIONS = (Option("none", "none"), Option("told to the agent", "listed"), Option("hidden from the agent", "secret"))
B5_OPTIONS = (Option("not without my consent", False), Option("yes", True))
B6_OPTIONS = (
    Option("a real physical system", "real_physical"),
    Option("a real pattern that is not physical", "real_pattern"),
    Option("invented, modelled on a real field", "invented_modelled"),
    Option("invented", "invented"),
)
B7_OPTIONS = (
    Option("the real thing, with real names", "real_names"),
    Option("the real thing, with coded names", "coded_names"),
    Option("another real system", "other_system"),
    Option("an abstract description", "abstract"),
    Option("nothing beyond the question", "nothing"),
)
B8_OPTIONS = (
    Option("nowhere", "nowhere"),
    Option("published", "published"),
    Option("measured by others", "measured_by_others"),
    Option("don't know", "dont_know"),
)

LINES: tuple[LineSpec, ...] = (
    LineSpec("A1.name", "# Specification", TITLE, 0, ("the name of the sandbox",)),
    LineSpec("A1.authors", "Authors", WRITTEN, 0, ("who built it",), aliases=("Author",)),
    LineSpec("B5", "Public release", CHOICE, 0, options=B5_OPTIONS, default="not without my consent",
             entry="release.public_review"),
    LineSpec("A2", "Question", WRITTEN, 1,
             ("the specific unknown: a mechanism, a rule, or something the agent should learn to predict",)),
    LineSpec("A12", "Hints given to the agent", WRITTEN, 1, aliases=("Hints",), default="none",
             entry="told.hints"),
    LineSpec("A3", "The system", WRITTEN, 2,
             ("a simulation, a model, a dataset or a lab system, described as you would to a colleague",)),
    LineSpec("B1", "Oracle (where the feedback comes from)", CHOICE, 2,
             (B1_PROMPT,),
             aliases=("Oracle", "Where the feedback comes from"), options=B1_OPTIONS, entry="oracle.kind"),
    LineSpec("B6", "The hidden system is", CHOICE, 2,
             ("a real physical system | a real pattern that is not physical | invented, modelled on a real field "
              "| invented",),
             options=B6_OPTIONS, default="by kind", entry="framing.origin",
             extra_options=(Option("invented, modeled on a real field", "invented_modelled"),)),
    LineSpec("B7", "The agent is told it is", CHOICE, 2,
             ("the real thing, with real names | the real thing, with coded names | another real system | an "
              "abstract description | nothing beyond the question",),
             options=B7_OPTIONS, default="by kind", entry="framing.context"),
    LineSpec("A4.known", "The agent knows from the start", WRITTEN, 2, ("what it may know before any experiment",)),
    LineSpec("A4.bought", "It learns only by experiment", WRITTEN, 2,
             ("what it gets only by paying for an experiment",)),
    LineSpec("A4.never_shown", "It is never shown", WRITTEN, 2, ("what stays hidden to the end",)),
    LineSpec("B8", "Where else this exists", CHOICE, 2, ("nowhere | published | measured by others | don't know",),
             options=B8_OPTIONS, entry="elsewhere"),
    LineSpec("A14", "What a well-read agent could guess with no experiments", WRITTEN, 2,
             ('a sentence, or "I don\'t know"',),
             aliases=("What a well read agent could guess with no experiments",)),
    # The specimen and the assay are the Science Sandboxes preprint's words for the two parts of an experiment.
    LineSpec("A5", "One experiment", WRITTEN, 3,
             ("the specimen (what the agent chooses to test, such as a compound at a dose or a change to the system), "
              "which settings it chooses, what makes a request valid, and the assay (the measurement that comes "
              "back)",)),
    LineSpec("A7", "Example (invented numbers; only the form matters)", EXAMPLE, 3, ("one request", "its report"),
             aliases=("Example",)),
    LineSpec("B2", "Results before the final answer", CHOICE, 3, options=B2_OPTIONS,
             default="yes, after each experiment", entry="budget",
             extra_options=(Option("yes", "yes"),)),
    LineSpec("B3", "Budget", BUDGET, 3, ("how many experiments",), entry="budget"),
    LineSpec("A8", "Final submission", WRITTEN, 4,
             ("each part in a sentence, and whether it is compared with the truth or only read by reviewers; "
              "for each number, its lowest and highest sensible value",)),
    LineSpec("B4", "Held-out cases", HELD_OUT, 5, ("none | told to the agent | hidden from the agent",
                                                    "how many, and what is new about them"),
             aliases=("Held out cases", "Held-out"), options=B4_OPTIONS, default="by kind", entry="held_out"),
    LineSpec("A9", "Evaluation", WRITTEN, 5,
             ("each number that comes out: a short name, what it means, and whether higher or lower is better; "
              "which one is the main evidence that the agent learned something; for a number scored exactly, the "
              "largest difference you would still call noise",)),
    LineSpec("A10", "Shortcuts", WRITTEN, 5, default="none that I know"),
    LineSpec("A11", "Why the experiments are informative", WRITTEN, 6,
             ("why the experiments teach the agent something, and how the question could in principle be "
              "answered; no proof is needed",)),
)

HIDDEN_LINES: tuple[LineSpec, ...] = (
    LineSpec("A13.title", "# Hidden notes", TITLE, 0, ("the name of the sandbox",)),
    LineSpec("A13", "The hidden mechanism, in words", WRITTEN, 0,
             ('the true rule or pattern, if you know it; "not known" is a valid answer for a lab or a dataset',),
             aliases=("The hidden mechanism",)),
    LineSpec("A13.real", "What the system really is", WRITTEN, 0,
             ("only when the agent is told anything other than the real thing",)),
    # B6 and B7 of a variant whose agent is not told the real thing may be written here (contract 4.3).
    LINES[7],
    LINES[8],
)

BY_ID = {line.id: line for line in LINES}
HIDDEN_BY_ID = {line.id: line for line in HIDDEN_LINES}

HEADINGS = {
    1: "What should the agent discover?",
    2: "What system will it investigate, and what stays hidden?",
    3: "What experiments can it run?",
    4: "What should it submit?",
    5: "How will we evaluate success?",
    6: "How do we know the sandbox works?",
}

HIDDEN_INFORMATION_MARKER = "Hidden information"

# Defaults that depend on where the feedback comes from (B1), contract 4.5 and 5.4.
FRAMING_ORIGIN_DEFAULT = {"replay": "real_physical", "damp": "real_physical", "wet": "real_physical",
                          "dry": "invented"}
FRAMING_CONTEXT_DEFAULT = {"replay": "coded_names", "damp": "coded_names", "wet": "real_names", "dry": "abstract"}


def option_text(line: LineSpec, value) -> str | None:
    """The contract's words for a configured value of a choice line."""
    for o in line.options:
        if o.value == value:
            return o.text
    return None


def all_prompt_segments() -> set[str]:
    out = set()
    for line in LINES + HIDDEN_LINES:
        for p in line.prompt:
            out.add(" ".join(p.lower().split()))
    return out
