# `broadbox.spec`: the scientific specification

Implements contract v3 section 4 (with 3.4, 3.5, 13.7 H1/H3, 13.8, 15.7) and the changes of 2026-11-18 in
`src/broadbox/AGENTS.md`. Pure functions; no file is written. Tests: `tests/spec/` (`uv run pytest tests/spec`).

## API (import from `broadbox.spec`)

| Name | Meaning |
|---|---|
| `read_specification(path) -> Specification` | Read `SPECIFICATION.md` (a file, or a sandbox folder). Never raises |
| `read_specification_text(text, path=None)` | The same from text |
| `read_hidden_notes(path)`, `read_hidden_notes_text(text)` | `private/HIDDEN.md`: A13, A13.real, and B6/B7 kept there |
| `Specification` | `.lines` (file order), `.problems` (reading problems, H1), `.line(id, variant=None)` (the variant's own line, else the shared one), `.all(id)`, `.not_sure`, `.drafted`, `.variants_named`, `.title`, `.authors`, `.unread` (lines outside any answer) |
| `SpecLine` | `id`, `label`, `kind`, `line_number`, `end_line`, `variant`, `raw`, `value` (marks removed, wraps joined), `blank`, `partly_blank`, `default_mark`, `drafted_mark`, `not_sure`, `option`, `option_value` (what it becomes in `sandbox.json`), `comment`, `number` (budget), `held_out` (`count`, `fraction`, `kind`, `picked_by`), `cells` (Example), `.answered` |
| `completeness_problems(spec, sandbox=None, *, hidden_notes=None, task=None, possible_requests=None)` | H1 first half: reading problems, blank prompts (one per line), missing required lines, `not sure` where it cannot resolve |
| `agreement_problems(spec, sandbox, *, task=None, hidden_notes=None, private_framing=None, possible_requests=None, specimens=None)` | H1 second half: B1 to B8 against `sandbox.json`, per variant |
| `not_sure_problems(spec)` | H3 flags: each `not sure` that took a default |
| `SpecProblem` | `test`, `severity`, `file`, `line`, `label`, `line_number`, `variant`, `entry` (JSON path as written), `spec_value`, `config_value`, `expected`, `message`; `.to_dict()` |
| `final_evaluation_statement(variant, *, rubrics=None) -> list[str]` | The ten lines of 4.8, "1. ..." to "10. "; `rubrics` maps a judged result to its parsed rubric dict |
| `framing_label(origin, context)`, `summary_label(...)`, `variant_framing_label(variant)` | 3.4 |
| `one_round_kind(variant)`, `one_round_label(variant)`, `one_round_short(variant)`, `DESIGN_LABEL`, `PREDICTION_LABEL`, `JUDGED_LABEL`, `judged_only(variant)` | 3.5, 10.1, 10.12; `oracle.kind: none` |
| `review_sheet(spec, sandbox, variant=None, facts=None, *, rubrics=None) -> ReviewSheet` | 4.9: `.paragraph`, `.held_out_lines`, `.statement`, `.text` |
| `ReviewFacts`, `MainResultScores`, `TableSummary` | What `check` measures. Every field optional; an absent fact prints "not measured yet" |
| `ready_status(*, hard_failures, flags, flags_without_note=0, defaults_without_decision=0, full_mode=True, reviewer_fails=None, reviewer_fails_without_note=0, reviewer_unanswered=0) -> str` | 15.7 |
| `format_number(x)`, `join_and(items)` | Exact numbers in plain decimal form; "a, b and c". `broadbox.text` uses them |
| `LINES`, `BY_ID`, `LineSpec` | The 23-line catalogue (`template.py`): ids, labels, aliases, prompts, options with their values |

Line ids: `A1.name`, `A1.authors`, `B5`, `A2`, `A12`, `A3`, `B1`, `B6`, `B7`, `A4.known`, `A4.bought`,
`A4.never_shown`, `B8`, `A14`, `A5`, `A7`, `B2`, `B3`, `A8`, `B4`, `A9`, `A10`, `A11`; hidden notes `A13`,
`A13.real`.

`check` should pass `possible_requests` (for a `not sure` budget and the review sheet's share) and `specimens`
(for a held-out count written as "a quarter of ..."); without them those comparisons are skipped, except that a
`not sure` budget with no count is an H1 failure ("must be answered").

## How a line is read

- A line runs from its label to the next label, heading or "Hidden information"; its physical lines are joined
  with spaces. So a wrapped choice line (the template prints B1, B6 and B7 on two lines) is one value. Blank
  lines inside an answer are paragraph breaks.
- Labels match without regard to case, spaces, a list dash or bold. A label within a close spelling distance
  (ratio 0.8) of a known one is read as that line and reported, so its content is not lost.
- A value whose `<...>` segments are all that is left is blank; one that still holds a template prompt segment
  beside other text is partly blank. Both are H1 failures, one message per line.
- `(default)` anywhere in a value is a mark; `(drafted by the assistant, confirmed)` at the end is a mark.

## Deliberate differences from the contract, with reasons

1. **Test ids.** The assignment called agreement "H2". Contract 4.10 and 13.7 give both completeness and
   agreement to H1 ("each of the eight choice lines (B1 to B8) holds a known option and equals its
   `sandbox.json` entry") and H2 to the example request running on a check world. Every problem here carries
   `H1` (or `H3` for `not sure`). H2 proper needs the runtime and is not built here; the reader checks only the
   Example line's form.
2. **"(default)" anywhere.** 4.3 says "A trailing '(default)' is ignored", but 4.2's own held-out line has text
   after it ("picked by BroadBox (default). A held-out compound cannot be measured at any dose."). The mark is
   removed wherever it stands.
3. **B2 `yes` alone** is accepted as `yes, after each experiment`, and "modeled" as "modelled" (B6). The
   contract lists only the full options.
4. **B6 and B7 in the blank template** are printed as prompts although they have defaults; a prompt left in
   place is an H1 failure like any other (the line is present, so the default does not apply). This gives the
   19 messages for the blank template.
5. **B8 "don't know"** is written "as `published` for each part" (5.4), but `elsewhere.rule` takes `secret` or
   `public`. Only `reports` and `held_out` are compared. `published` and `measured by others` require an
   `elsewhere` entry not at its default; its values come from follow-up answers that the specification does
   not hold.
6. **A `not sure` budget** is `not_sure_budget(possible_requests)` in `budget.py`, the one function the
   agreement test, the review sheet and `check` use: a quarter of the possible requests, rounded to the nearest
   whole number with halves rounded up, and at least 1 (240 gives 60, 106 gives 27). The contract does not say
   how to round. A held-out count written as a share accepts the floor or the ceiling.
7. **The held-out line** is read for its count (the first number, or a share such as "a quarter"), what is new
   ("whole" means `new_entity`; "setting"/"condition" means `new_condition`) and who picks ("picked by
   BroadBox"). Where a part cannot be read it is not compared.
8. **A13** is checked only when `hidden_notes` is passed; it is required for `dry` and wherever B7 is not the
   real thing (4.4).
9. **The framing label's second half** follows both worked examples: "told the real thing, with coded names"
   (4.9) and "told it is another real system" (3.4); "told it is an abstract description" and "told nothing
   beyond the question" follow the same pattern. Not marked draft (change 8 of 2026-11-18).
10. **One statement for everyone.** 4.8 says the scientist, the agent and the core team read one text, so the
    lines are written in the third person and used unchanged in the agent's evaluation part. Line 10 says the
    standard review reads the notebook and the experiment log together (change 4), and describes a judged
    result from its rubric (judges, count, questions, whether the agent sees the criteria; change 6).
11. **Review sheet terms.** The scores sentence keeps the four terms apart: uninformed baseline, scripted
    reference strategy, human-designed baseline, reference answer; with no scripted reference strategy it says
    one "is encouraged, never required" (change 7). Result names are shown with spaces for underscores. The
    "Not used" list is BroadBox's set of section 4.6 settings at their default; the two worked examples (4.9
    and 13.8) list different subsets.
12. **Ready status** without a reviewer leaves the reviewer's part out, as `check`'s own line in 13.8 does.
    Not ready names only what is missing (hard failures, flags without notes, reviewer fails without notes,
    unanswered reviewer questions), as 15.7's example does.
13. **Wet and one-round wording** (coordinator follow-up, 2026-11-18). A wet variant with a budget of 0 is a
    design (10.1: "A one-shot wet design is a one-round design whose oracle is a lab"), even with no `request`
    field. In a variant with a budget of 0, line 4 calls the primary result "the main measure of the final
    submission" and states the one-round label; it never says "learned" (3.5, V15). Line 6 lists kinds of truth
    for computed results only; for a wet task it says measured results stay pending until the lab's results
    arrive and that the panel can judge first (14.1). Line 7 names a tie rule only for results that use ranks.
14. **Judged results** are described from their rubric, per result: who judges, how many per submission, how
    many questions count toward that result (questions are split by their `result`), and whether the agent is
    shown them. `rubrics` accepts a `broadbox.config.Rubric` or the parsed dict (`rubric_view`,
    `questions_for` in `statement.py`).
15. **Results read from the oracle's report** (`from_report`, or any result when the report is the
    evaluation) are described as the named number in the oracle's report on the locked design, scored once more
    after the lock; with `truth: model_generated` they are the model's prediction, never a measurement of the
    real system (10.1, 10.8, V16). Line 6's replicates sentence appears only for measured truth.
16. **The review sheet states the three framing properties separately**, each in the words of its line (B1,
    B6, B7), then the summary label alone, so no two can be fused into one contradictory claim.
17. **A line for one variant** is written `Label (variant-name): value`, the name exactly as in
    `sandbox.json` `variants[].name`. A line with no name applies to every variant without its own line; with
    variants, every variant must be covered by its own line or a shared one. A specification with per-variant
    lines therefore has more than 23 lines.
18. **The review sheet is short labelled lines, not one paragraph.** Contract 4.9 and 13.8 ask for "one plain
    paragraph"; at about 300 words a scientist does not read it, so the sheet keeps every fact in the same words
    but prints one per line, grouped under the specification's six headings (1. the question; 2. the system and
    what stays hidden: the framing properties, public lists, where else, the well-read guess, the table, web
    access; 3. experiments: the example request, budget, repeats, a one-round label; 4. the final submission;
    5. evaluation: held-out cases and their list, results, and what an uninformed baseline, the scripted
    reference strategy, a human-designed baseline and the reference answer score; 6. how we know it works: the
    scientist's A11 answer and the note when no scripted reference strategy exists). Then "Settings not at their
    default", "Not used", "Defaults taken without a decision" and "Answers drafted by your assistant", each on its
    own line, then the final-evaluation statement. Groups 1 and 6 quote A2 and A11 so that no heading is empty.
    `ReviewSheet` has `groups`, `closing`, `statement`, `.lines`, `.paragraph` (the lines as text, the name kept
    for `check`) and `.text`; `held_out_lines` is now always empty. `check`'s readable report wraps each line
    on its own (`src/broadbox/check/report.py`).
19. **Usability trials of 2026-11-18.**
    - The review sheet prints the full framing label of 3.4 (summary label, what the agent is told, and
      "(invented, modelled on a real field)" where it applies), then what the summary label means in plain words
      (`framing_meaning`).
    - A result whose `over` is the mechanism is "compared with the hidden truth of this system"; the word
      "mechanism" appears only where the creator wrote it.
    - Where no built-in `measure` names how a result is computed, the statement says "the sandbox's own scoring
      code computes this result", and line 7 makes no claim about ranks or ties for it.
    - A listed held-out set read from a file says how many cases (`ReviewFacts.held_out_counts`), what kind
      they are and that the agent is told which.
    - The closing lines are "Settings you changed from the standard", "Not used", "You answered "not sure" here,
      so BroadBox chose: ..." (with what was chosen) and "Left at BroadBox's standard setting without being
      asked: ..." (web access, nothing held out, repeats, never-measured requests, hints, results after the
      lock, public release), so nothing looks decided behind the scientist's back. A setting counts as asked
      when its line is written without "(default)" or the file writes the entry. "Web access: off." is no longer
      a line of group 2.
    - The first use of "held out", "uninformed baseline", "scripted reference strategy", "human-designed
      baseline" and "reference answer" carries its meaning in the same line, and the scores line is followed by
      how to read the numbers (the reference answer's score and what an answer with no knowledge gets).
20. **Confirmation trials of 2026-11-19.**
    - The budget line mentions the "not sure" rule only when the Budget line itself says `not sure`.
    - A share that is not a simple fraction reads "30 of the 5,760 the agent could ask for (about 0.5%)": one
      significant figure below 1%, a whole percent above.
    - "Options you changed from BroadBox's standard settings (your answers above are not counted here)".
    - A table's missing combinations "have no measurement in the table" (they may have been measured and
      excluded).
    - A result with `truth: model_generated` and the sandbox's own `evaluate` "is compared with the model's
      prediction, which is not a measurement of the real system".
    - A replay result with `within` is described as computed within each group of those key columns, then
      averaged over the groups (`replay/kit.py`, `_score_within`).
