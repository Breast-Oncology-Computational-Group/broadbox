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
| `ReviewFacts`, `MainResultScores`, `TableSummary` | What `check` measures (`held_out_counts`, `held_results` and the rest). Every field optional; an absent fact prints "not measured yet". `MainResultScores` holds raw scores only: `shortcuts`, `human_baselines` and `model_answers` are lists, `beats_guessing` the short program's verdict (item 26), `bar` the one bar for better than guessing (item 27) |
| `result_range(result) -> (low, high) \| None`, `range_words(rng)` | A result's possible values: its declared `range`, else the replay kit's measure's (`replay.measures.RANGES`); None for an open end. In words: "it can range from -1 to 1", "it can be 0 or more", "it can be 1 or less", "its possible range is not stated" (item 27) |
| `ready_status(*, hard_failures, flags, flags_without_note=0, defaults_without_decision=0, full_mode=True, reviewer_fails=None, reviewer_fails_without_note=0, reviewer_unanswered=0, hard_failures_without_request=None) -> str` | 15.7; `ready.ONCE_FULL`, `ready.NOT_READY` and `ready.WAITING` (the prefixes `pack` tests); item 23 |
| `plain_status(*, hard_failures, flags, flags_without_note=0, full_mode=True, reviewer_fails=None, reviewer_fails_without_note=0, reviewer_unanswered=0, hard_failures_without_request=None, errors=0, flags_for_scientist=None, flags_for_assistant=0, flags_without_note_for_scientist=None, flags_without_note_for_assistant=0) -> str` | The "In plain words" line under every status; `errors` counts tests that failed inside BroadBox; items 24 and 26 |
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
- `(default)` anywhere in a value is a mark; so is `(drafted by the assistant, confirmed)`, anywhere in a written
  answer (assistants put it right after the sentence they drafted). Both are removed from `value`; the answer keeps
  its own punctuation.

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
11. **Review sheet terms.** The scores keep the four kinds of answer apart (since 2026-11-20 in plain names,
    item 24): uninformed baseline, scripted reference strategy, human-designed baseline, reference answer; since
    2026-11-21 a shortcut and a model's answer without experiments each have their own line, never mixed with
    those four (item 26); with no scripted reference strategy it says
    one "is encouraged, never required" (change 7). Result names are shown with spaces for underscores. The
    "Not used" list is BroadBox's set of section 4.6 settings at their default, limited to those this version
    builds; the two worked examples (4.9 and 13.8) list different subsets. Whether an option is built comes
    from the configuration reader's catalogue (`review._settings`: `config.availability()`, an `Enum`'s
    `unavailable` values, `FIELD_BASE["abstain"]`, `FIELD_TYPES_NOT_BUILT`), so stages, prices, notes on
    experiments, a minimum, estimates for combinations never measured, undetermined answers and a program as the
    answer are not offered in version 0.1, and a newly built option appears without a change here. With nothing
    left to list the line is left out, in the readable report and in the JSON copies alike (review against Arya
    Rao's asks, 2026-11-20: every example's sheet offered options `sandbox.json` would refuse).
12. **Ready status** without a reviewer leaves the reviewer's part out, as `check`'s own line in 13.8 does.
    Not ready names only what is missing (hard failures, flags without notes, reviewer fails without notes,
    unanswered reviewer questions), as 15.7's example does.
13. **Wet and one-round wording** (coordinator follow-up, 2026-11-18). A wet variant with a budget of 0 is a
    design (10.1: "A one-shot wet design is a one-round design whose oracle is a lab"), even with no `request`
    field. In a variant with a budget of 0, line 4 calls the primary result "the main measure of the final
    submission" and states the one-round label; it never says "learned" (3.5, V15). Line 6 lists kinds of truth
    for computed results only; for a wet task it says measured results stay pending until the lab's results
    arrive and that the panel can judge first (14.1). Only line 8 states a tie rule for true values, and only for results that use ranks (item 22).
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
    scientist's A11 answer and the note when no scripted reference strategy exists). Then the closing lines (item
    19), each on its own line, then the final-evaluation statement. Groups 1 and 6 quote A2 and A11 so that no
    heading is empty. `ReviewSheet` has `groups`, `closing`, `statement`, `statement_lead` (item 24), `.lines`,
    `.paragraph` (the lines as text, the name kept for `check`) and `.text`; `held_out_lines` is now always
    empty. A fact line that starts with two spaces is a sub-line (the scores of item 24). `check`'s readable
    report wraps each line on its own, keeping its indent (`src/broadbox/check/report.py`).
19. **Usability trials of 2026-11-18.**
    - The review sheet prints the full framing label of 3.4 (summary label, what the agent is told, and
      "(invented, modelled on a real field)" where it applies), then what the summary label means in plain words
      (`framing_meaning`; both reworded in item 24).
    - A result whose `over` is the mechanism is "compared with the hidden truth of this system"; the word
      "mechanism" appears only where the creator wrote it.
    - Where no built-in `measure` names how a result is computed, the statement says "the sandbox's own scoring
      code computes this result", and lines 7 and 8 make no claim about how that code treats ties.
    - A listed held-out set read from a file says how many cases (`ReviewFacts.held_out_counts`, which `check`
      fills from the runtime's count of the file's cases on the first check world), the file ("listed by the
      team in private/held_out_cases.json"), what kind they are and that the agent is told which. Without a
      count it says "cases (how many is not counted yet)": "not measured yet" read as if the cases had no
      measurement.
    - The closing lines are "Settings you changed from the standard", "Not used" (since 2026-11-20 "Options
      BroadBox has that your sandbox does not use"), "You answered "not sure" here,
      so BroadBox chose: ..." (with what was chosen) and "Still at BroadBox's standard setting (its line in your
      specification says "(default)", or there is no line for it): ..." (web access, nothing held out, repeats,
      never-measured requests, hints, results after the lock, public release), so nothing looks decided behind
      the scientist's back. A setting is listed while its line still says "(default)" or is absent and the file
      does not write the entry. The words claim nothing about whether the scientist was asked: a line may have
      been asked about and still carry "(default)" (creator trials of 2026-11-20). "Web access: off." is no
      longer a line of group 2.
    - The first use of "held out", "uninformed baseline", "scripted reference strategy", "human-designed
      baseline" and "reference answer" carries its meaning in the same line. Since 2026-11-20 the measured scores
      use plain names for the four kinds of answer (item 24), as raw lines since item 26; the line for
      scores not measured yet keeps the four terms with their meanings.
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
21. **Creator trials of 2026-11-20** (tests: `tests/spec/test_spec_creator_trials.py`).
    - **What the agent sees after it hands in.** The standard-settings item for `results_to_agent` states what
      `status` shows after the lock (`review._after_hand_in`, mirroring
      `server.evaluation.released_to_agent`): a judged result and, in a wet variant, a computed result with
      `truth: measured` "wait for the judges" or "for the lab's measurement" (the box server shows
      "pending"); a result `check` found to rest on fewer than 10 cases (E18, `ReviewFacts.held_results`) is
      "kept back until BroadBox stops using those hidden answers for scoring". When `check` could not hand in
      an example (`held_results` is None) the rule is stated in brackets instead of a claim. It used to say
      "the agent sees its results right after it hands in its final submission" in every sandbox, beside E18
      saying the opposite.
    - **The confirmed-draft mark** is read anywhere in a written answer (`reader._DRAFTED`). It was anchored to
      the end of the answer, so a mark right after the drafted sentence was printed inside "in your words" and
      the sheet said "Answers drafted by your assistant and confirmed by you: none".
    - **A provisional budget.** A Budget line that is not answered yet (blank, partly blank or absent) beside a
      `budget` in `sandbox.json` is described as provisional: "Budget: 27 experiments, a quarter of the 106 the
      agent could ask for, rounded to a whole number. This is a provisional number, used until the Budget line
      of your specification is answered." The sheet never says "not sure" unless the line does. H1 still fails
      the blank line; `check` names the number to write (`check/AGENTS.md`).
    - **The ready status without Docker** is contract 15.7's sentence plus one clause on what the full test is
      and who runs it: "Ready for review once BroadBox's full test passes on the submitted version: after you
      submit, BroadBox itself runs these checks again inside a sealed copy of the sandbox." A deliberate
      difference from 15.7's wording: scientists who read the bare sentence asked what test it is and who runs it
      (15.8, "What happens next", and 13.1 rule 5 say BroadBox reruns `check` in full mode on every submitted
      version). It named the command `broadbox check --full` in brackets until the rehearsals of 2026-11-20.
22. **The third round of creator trials, 2026-11-20** (tests: the end of `tests/spec/test_spec_creator_trials.py`).
    - **Whose words.** The Question and "Why the experiments are informative" lines say "drafted by your
      assistant and confirmed by you" when the line carries the confirmed-draft mark, "in your words" otherwise
      (`review_sheet`, `quoted`). A line still holding the template's prompt is "not answered yet. The "Question"
      line of the specification still holds the template's prompt, the text in angle brackets."; a missing line
      says the specification has none; "no specification was read" is said only when there is none.
    - **Drafted answers are listed per variant**, each label once: a line written per variant appeared once for
      each variant ("The system, The system").
    - **The scores** (reworded on 2026-11-20, item 24). One line on random answers gave their average and what one
      in twenty reaches; item 27 replaced it with one bar on 2026-11-22. `few_worlds`, `check`'s sentence on a
      yes-or-no result over few check worlds, stays under the score block.
    - **Kept back per round.** With `ReviewFacts.held_per_round` (a sandbox with `instances`) a result kept back
      "rests on fewer than 10 compared values" (or cases, when it is over a held-out set) and is "kept back until
      the submission round ends, since everyone who enters a round plays the same hidden systems" (contract 9.7,
      `per_world_set`).
    - **Lines 7 and 8 of the final-evaluation statement, a deliberate difference from 4.8's split.** 4.8 gives
      line 7 to ties in the truth and line 8 to ties between entries. Trial 10's scientist read "how they treat
      ties is set by that code" and "Two scores closer than BroadBox's computed tie width count as tied. When
      scoring is exact there is no tie width." and could not say what decides a ranking. Line 7 is now one plain
      sentence naming the result the task ranks by and the ones shown beside it: "This task ranks final
      submissions by mechanism_correct alone: two final submissions with the same mechanism_correct rank equal,
      and constants_error is shown beside it without changing the order." (with a stated `ties_within`, or more
      than one evaluation seed, the equal clause names the margin). Line 8 says how exact the computed scores are
      ("Scoring is exact: the same final submission always gets the same score.", or the mean of N scorings and
      the tie width), never of a judged result, then the rank tie rule where a rank measure is used. The
      statement keeps ten lines.
23. **Exception requests on hard failures** (decision of 2026-11-20, an addition to 15.7; `check/AGENTS.md`,
    "Exception requests on hard failures"). `hard_failures_without_request` counts the hard failures that have
    no exception request (a note the scientist confirmed); None means every one. Such a hard failure keeps
    "Not ready for review": "1 hard failure" while none has a request, "1 hard failure without an exception
    request" once some do. When every hard failure has a request and nothing else is missing, the status is
    `WAITING` plus the usual counts, in quick and in full mode: "Waiting for the core team: 1 hard failure with
    an exception request; 2 flags, both with notes; 0 defaults taken without a decision." ("2 hard failures,
    both with exception requests", "3 ..., all with exception requests"). Tests:
    `test_ready_status_with_exception_requests` in `tests/spec/test_spec_statement_review.py`.
24. **Plain words, from six rehearsals with simulated scientists (2026-11-20).** The assistant relays the sheet
    and the status, and these were the words that confused.
    - **`plain_status`** gives the line under every status ("In plain words: ..."), from the counts
      `ready_status` takes plus `errors`. Not ready: one sentence per thing missing (problems that block
      submission, with what the assistant does about them; questions from the checks that need an answer the
      scientist confirms, and that an answer is enough; the second AI's problems; a test that broke inside
      BroadBox), then "Do not submit yet." Waiting for the core team: the problems would normally block, each has
      the scientist's request for an exception, they can submit, and the core team decides first. Ready: nothing
      found blocks submission, and every question has a confirmed answer (or none was raised). Without Docker
      both add that BroadBox repeats the checks after submission, which needs nothing from the scientist. The
      status itself names no command (`ONCE_FULL`).
    - **The scores** were a block that opened with a scale ("1.00 is the reference answer and 0.00 the best
      answer made with no knowledge; 0.50 is halfway"). Item 26 replaced it with raw lines on 2026-11-21. It had
      replaced one sentence of about 70 words that defined three terms in brackets.
    - **Where the feedback comes from** says what each kind does (`review.KIND_ON_SHEET`): "recorded
      measurements; each experiment looks up your table (BroadBox's kind: replay)". The template's prompt keeps
      `template.KIND_TAGS`.
    - **The framing label** is "BroadBox's label for this framing (fixed wording): ...", so the assistant can say
      it is not the scientist's answer. `framing.SUMMARY_MEANING`: a known real system "may know some of it from
      published work before it starts. It has never seen data you have not published"; an invented one teaches
      nothing about the real world "even where its rules are modelled on real biology".
    - **Smaller lines**: "Lists the agent sees, named as in the files: ..."; a listed held-out set says "the agent
      is told which they are, and the 80 requests it could make for them are refused, at no cost"; "Not used"
      is "Options BroadBox has that your sandbox does not use". The statement is headed "How the agent's final
      answer is scored (the agent reads this text too)" (`review.STATEMENT_HEADING`), with one line above it
      (`ReviewSheet.statement_lead`, not part of the ten lines the agent reads): "In short: the answer the agent
      hands in is scored once, on <the result it ranks by>; <the others> are shown beside it."
25. **The One experiment prompt names the specimen and the assay** (review against Arya Rao's asks,
    2026-11-20). The Science Sandboxes preprint calls the two parts of an experiment the specimen and the assay,
    and neither word appeared anywhere a scientist reads. The A5 prompt is now "the specimen (what the agent
    chooses to test, such as a compound at a dose or a change to the system), which settings it chooses, what
    makes a request valid, and the assay (the measurement that comes back)". Only the prompt changed: the label
    `One experiment` and every other parsed label are as before, so existing specifications read unchanged. A
    prompt left beside an answer is found by its words (`template.all_prompt_segments`), so the prompt in
    `SPECIFICATION-TEMPLATE.md` and in `template.py` must be the same; `tests/spec/test_spec_reader.py` checks
    every prompt of the file against the catalogue.
26. **Raw scores, and who answers a flag (2026-11-21).** Raw results are the record; the scaled score is gone from
    everything people read (`check/AGENTS.md`, "Who answers a flag, raw scores, and a model's answer without
    experiments").
    - **The score block** (`review._scores_lines`) is raw lines only. The head is "Scores on the main result,
      <name>, where higher (or lower) is better:", then one sub-line each: "The true answer" ("The best answer
      known so far", "The sample answer"); the best scripted reference strategy as "<name>, a short program built
      into BroadBox (or written for this sandbox) that runs the experiments sensibly, with no AI"; each shortcut
      as "<name>, a shortcut (a way to score well without learning the system)"; each human-designed baseline as
      "<name>, an answer a person designed"; each model's answer without experiments as "<name>, a model's answer
      without experiments (from <model>)"; the bar for better than guessing (item 27, which removed the lines for
      the best answer made with no knowledge and for random answers); and last "So <program> beats guessing on
      this result." (or "does not beat"), from the program's "above uninformed" verdict on the numbers shown (the
      first check world, or the averages of a coarse result). A variant with a budget of 0 has no experiments and
      no gate 1: its program "plays the sandbox sensibly" and gets no verdict. The sheet no longer says "0.50 is
      halfway" or "1.00 is the reference answer".
    - **`plain_status`** takes the flags by who answers them. Not ready: "1 question from the checks still needs
      an answer you confirm. ..." counts only questions for the scientist, and "1 technical point from the
      checks is still open for your assistant, who fixes it or notes why it is intended." counts the
      assistant's. Ready: after the usual sentence, "The technical point the checks raised for your assistant
      has its answer." when there is one. Without the split every flag is a question for the scientist, as
      before. `ready_status` is unchanged (15.7's wording).
27. **One bar for better than guessing, and each result's range (rehearsal of 2026-11-22).** A simulated
    scientist met four numbers for chance on one result (the best answer made with no knowledge 0.00, a floor of
    0.03, and a bar for each kind of random answer, 0.33 and 0.34) and never the result's range: five of their
    seventeen complaints. Tests: the end of `tests/spec/test_spec_creator_trials.py`, `test_review_sheet_with_facts`
    in `tests/spec/test_spec_statement_review.py`, and `check`'s (`check/AGENTS.md`, same date).
    - **The score block** (`review._scores_lines`): the head "Scores on the main result, <name>, where higher (or
      lower) is better; <range words>:", the answers of item 26, then one line from `MainResultScores.bar`
      (`_bar_line`): "Better than guessing means scoring above 0.53: the most an answer made with no knowledge of
      the system reaches, even with luck." It says "below" where lower is better. It names knowledge, never
      experiments, in every variant: a model's answer without experiments may score above the bar (D5, part
      `model_prior`), and with a budget of 0 the agent's own answer is made without experiments. Then the verdict of item 26. The lines for the best answer made with no
      knowledge and for random answers (their average, what one in twenty reaches, `coarseness`) are gone, with
      their fields (`uninformed`, `uninformed_answer`, `random_p95`, `random_mean`, `yes_no`,
      `random_over_worlds`, `random_how_often`, `coarseness`). The bar is `check`'s: the best of every fixed
      uninformed answer's score and every kind of random answer's 95th percentile, on the first check world, or
      over the check worlds' averages for a coarse result; exactly what "above uninformed" and test D2 compare
      with. Which answer sets it is in part 3 of `check`'s report, for the assistant.
    - **Each result's range** (`result_range`, `range_words`), in the Results line for every result ("potency rank
      correlation (main, higher is better; it can range from -1 to 1) and mean abs error (lower is better; it can
      be 0 or more)") and in the score block's head. The source is the result's own `range` (`[low, high]`,
      either end `null`; `config/AGENTS.md`), else the replay kit's measure: `rank_correlation` and
      `kendall_tau_b` -1 to 1, `mean_abs_error` and `rmse` 0 or more, `top_k_overlap` 0 to 1. A declared range
      wins over the measure's, as a stated `ties_within` wins over a computed tie width. Without either the sheet
      says "its possible range is not stated" and nothing more; it is no flag. A result of the sandbox's own
      `evaluate` or read `from_report` has a range only when it declares one.
