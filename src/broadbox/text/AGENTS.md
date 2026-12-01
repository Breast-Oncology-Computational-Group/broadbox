# `broadbox.text`: text the agent reads

Implements contract v3 sections 7.2 (problem objects), 7.10, 7.11, 8.1, 10.9, 12.4 and 12.5, with the changes of
2026-11-18 in `src/broadbox/AGENTS.md`. Every number comes from the variant's effective configuration, except
the platform numbers in `platform.py`. Pure functions. Tests: `tests/text/`.

Inputs owned by other modules (the public description's lists, the schemas the replay kit derives) are plain
arguments. Nothing here imports `broadbox.runtime`, `broadbox.replay` or `broadbox.server`.

## API (import from `broadbox.text`)

| Name | Meaning |
|---|---|
| `compose_opening_message(variant, *, instructions=None, spec=None, public_lists=None, limits=None, rubrics=None) -> OpeningMessage` | 12.4. `instructions`: the variant's file text or `Instructions`; None means BroadBox's default from `spec` |
| `OpeningMessage` | `text` (sent), `template` (runner values as placeholders), `instructions_digest` (of `template`), `opening_message_digest` (of `text`), `parts` (`run_rules`, `Task`, `Answer format`, `How your final submission is evaluated`), `problems`, `run_rules_version`, `task_is_default` |
| `RunLimits(run_minutes, cpus, memory, disk, gpu, spend_cap_usd)`, `NO_SPEND_CAP` | The runner's six values; None keeps the placeholder |
| `run_rules(variant)`, `budget_line(variant)`, `run_limits_block(variant)`, `repeat_sentence(variant)` | Part 1 and its lines |
| `task_text(variant, *, instructions=None, spec=None, runner=None) -> (text, problems, is_default)` | Part 2 with variables filled |
| `answer_format_text(variant, public_lists=None, example_requests=None)`, `field_form(field, public_lists=None)`, `program_form(field, executor, example_requests=None)` | Part 3 (8.1, 8.7) |
| `evaluation_text(variant, *, rubrics=None)` | Part 4: the ten-line statement, plus a rubric's questions when shown to the agent |
| `describe_sections(variant, *, instructions=None, spec=None, public_lists=None, request_schema=None, report_schema=None, example_request=None, example_report=None, limits=None, rubrics=None, section=None) -> dict` | 7.11: `task`, `experiments`, `final_submission`, `limits` as text |
| `experiments_section(...)`, `limits_section(variant)`, `request_schema_for(variant, schema=None)` | Pieces of `describe`; the schema with `public:<name>` settings substituted |
| `read_instructions(text, source=None) -> Instructions`, `read_instructions_file(sandbox_dir, variant)` | Splits off "Answer format" and "How your final submission is evaluated" (any heading level) |
| `default_instructions(spec, variant, *, hints=None) -> DefaultInstructions` | `.text` (starting with `DRAFT_NOTE`), `.numbers` (the numbers it quotes, as written) |
| `fill_variables(text, variant, *, runner=None, where=...) -> (text, problems)`, `variable_problems(text, variant, *, where=...)`, `known_variables(variant)`, `fill_runner_values(text, limits)`, `RUNNER_VALUES` | B6 |
| `configured_number_flags(text, variants, *, where=...)`, `find_numbers(text)`, `configured_values(effective)` | F2 flag: a literal number equal to a configured value of any variant |
| `limits_not_shown(variant, texts, *, run_minutes=None)`, `agent_limits(variant)` | F2 hard failure: a limit shown nowhere |
| `missing_tools_named(text, variant, *, where=...)` | F1 hard failure: a standard tool the variant lacks (`run_experiment` at budget 0) |
| `rule_in_words(schema)`, `schema_rules(schema, root="request") -> [FieldRule]`, `render_rules(schema, root)`, `literal(value)` | 7.10 |
| `schema_problems(instance, schema, root="request") -> [dict]` | 7.2 problem objects `{field, rule, got, about}`, every problem at once, one per field, in schema order; unknown fields "not a field of a request; a request holds compound and dose"; `got` cut at 80 characters. Its time grows with the size of the instance, never with its square: `uniqueItems` and `enum` are checked with one canonical form per item, because `jsonschema`'s own `uniqueItems` compares every pair of items it cannot sort, and whoever sends the request chooses how many there are |
| `run_experiment_problems(arguments, request_schema)`, `rationale_problems(rationale)`, `RATIONALE_SCHEMA` | The request and the required `rationale` (field `rationale`) |
| `refusal_message(count, what="request")` | "Refused, not charged. This request has 2 problems. Fix them and send it again." |
| `TextProblem` | `test`, `severity`, `where`, `message`, `value`, `suggestion`, `paths`, `start`; `.to_dict()` |
| `sha256(text)` | `sha256:<hex>` of the UTF-8 bytes |
| `results` (module `text/results.py`) | The fixed sentences of tool results, for the box server: the opening words of every refusal and fault (`REFUSED`, `NOT_PROCESSED`, `FAULT`), one message and one problem object per code of 7.4, the check and lock messages (`VALID`, `LOCKED`), notes on tolerant reading (`TOLERATED`), the words of answer problems (`field_rule`, `values_complete_rule`, `list_rule`, ...), `field_summary` for the receipt, `notebook_markdown(entries)` for `lab/notebook.md`, the fixed text a scripted strategy's box writes (`strategy_rationale`, `strategy_first_entry`, `strategy_final_entry`), and the words for a value the box server refuses to read at all (`bounds_problem`, `number_size_rule`, `nesting_rule`, `call_size_rule`, `NOT_FINITE_RULE`, `VALID_TEXT_RULE`, `JSON_VALUE_RULE`, `TEXT_KEYS_RULE`); the limits themselves are the box server's platform numbers |
| `tool_definitions(variant, request_schema=None) -> [dict]` | The tools of a variant as served (7.1): `name`, `description`, `input_schema`, `read_only`, `idempotent`. No `run_experiment` at a budget of 0. The `run_experiment` description holds the budget line, the charging rule, the repeat sentence and the request rules up to 3,500 characters (7.10) |
| `argument_problems(tool, arguments)`, `experiment_argument_problems(arguments, request_schema)` | Every problem with one call's arguments as 7.2 problem objects whose `field` is the argument (`entry`, `section`, `experiments.from`); for `run_experiment` the request, the rationale, `request_id` and any argument the tool does not take. `status` numbers (`experiment`, `offset`, `from`, `to`) have the maximum `tools.LARGEST_NUMBER` (1,000,000,000), so no number that a database cannot hold passes the check |

## Deliberate differences from the contract, with reasons

1. **Run rules version 3** (2 added the notebook protocol; 3 adds the tools' arguments). The change of 2026-11-18 replaces 12.4's notebook lines ("Keep your notebook as you
   work..." and "A final submission is accepted only after your notebook has at least one entry.") with the
   whole notebook protocol in a block headed "Notebook" (until version 5, "Notebook and reasoning", which made
   Claude Opus 5.5 at effort max refuse every starter example as `reasoning_extraction`; `text/platform.py`): initial theory, a `rationale` on every
   experiment, entries after results (not gated), a final entry, the three enforced gates, that each refusal is
   free, that the notebook and the experiment log are reviewed together, and the four behaviours a good
   notebook shows (never how it is scored). A budget-0 variant gets its own block with the one gate. Every
   other line of part 1 is 12.4's word for word. The version is 2 so that `run_rules_version` does not name
   12.4's text for different words.
2. **The run-limits block puts one fact per line.** 12.4's template writes
   `{{gpu}}. {{network_line}} {{spend_line}}` on one line; its worked example prints the network and spending
   sentences on lines of their own. The worked example is followed.
3. **Part headings** are plain lines, "Task", "Answer format", "How your final submission is evaluated",
   matching "Run rules (version 2)"; parts are separated by a blank line. The contract does not fix the form.
4. **Platform numbers** (rationale 1 to 4,000 characters, notebook entry 20,000 characters, typed limit 8 KB)
   are written from `platform.py`, not from `sandbox.json`, because they are the same in every sandbox (7.16).
5. **Allowed values in words** are written as JSON writes them: numbers bare, text in double quotes, so the
   agent can tell 1 from "1". 7.2's example has numbers only.
6. **A missing required field** gets the rule "required, and missing: <the field's rule>" and `got: ""`. 7.2
   shows no example of it.
7. **The default instruction file** quotes the scientist's answers with their numbers as written. Nothing is
   replaced by a variable: a number that merely equals a setting may mean something else ("the 3 salt levels"
   beside a held-out pick of 3), and a replaced number would look right until the setting changed.
   `DefaultInstructions.numbers` lists the numbers the draft quotes. The editor note asks the person editing it
   to write every number that is a setting as its variable; once the file is edited, F2 flags any number that
   equals a setting. "The system" (A3) is never copied, because it may hold hidden facts; the note asks for one
   sentence on what kind of system the agent studies, consistent with "The agent is told it is". It is a draft
   for the creator to edit (12.4, 15.4 rule 9).
8. **`describe`'s example report** is the one passed in (the repository's example, whose numbers are invented
   and labelled so). A real report from a check world would hand the agent a bought measurement for free.
9. **The example answer** in the answer format is the full nested object with `null` values (8.1: "generated
   from the declaration and the public lists, with empty values"); it is left out when the lists are not given.
10. **F2 "configured values"** are every number of the effective configuration except `enum`/`const` values
    inside a schema (allowed values, not quantities), `check_notes`, and a result's `range` (2026-11-22: its
    bounds -1, 0 and 1 matched "Pin 0, 1 or 2 genes" once gene-network declared its ranges).
11. **A variant with no instruction file and no specification** gives a problem with test id F1 and an empty
    task part; the contract names no test for it.
12. **The default Task text** quotes the scientist's Question under "The question this task asks:", so a
    question written in the third person ("can the agent learn...") reads correctly to the agent without
    rewriting the science.
13. **The evaluation text** lists, for each judged result whose rubric is shown to the agent, only the
    questions that count toward that result.
14. **File answers (built 2026-11-24).** A field handed in as a file (`Field.delivered_as_file`) gets "Write
    this field as the file `submission/<name>`" and a sentence on its format from `file_form`, read from the
    file name's suffix. The answer format names the folder beside `lab/` and the 64 MiB total; its example with
    empty values leaves file fields out. The `answer` argument's description says file fields are not in it.
15a. **Program answers (built 2026-11-24).** A `program` field gets "Write this field as the folder
    `submission/<folder>/`" and `program_form`: how the function is called (`predict(**request, n_samples=64,
    seed=<seed>)`), the prediction's rules (`prediction_schema` rendered, or the report format), that numpy
    arrays are kept, where it runs (the executor image's Python and packages, `docker.PACKAGES`, which the
    `local` executor does not match: its run check says it ran unisolated), every limit, the run check, how a
    failed case affects the result, and the example requests (`answer_format_text(..., example_requests=)`,
    passed by the box server and `serve` from `rt.example_requests()`). When every field is a file or a
    folder, the answer format says to send `answer` as `{}`. Refusals: `run_check_failed_message`;
    `executor_fault_message` for a platform failure, which says the fault is BroadBox's, not the program's.
15. **F2 compares only what the creator wrote or BroadBox states.** `configured_number_flags` compares a number
    with values under the entries the file wrote (`variant.written`) and with the limits BroadBox states to the
    agent (`budget`, `experiment.limit`, `limits.run_minutes`, `limits.report_bytes`, and the runner's run
    minutes when passed). A default the file did not write, such as `experiment.minimum` 0 or
    `experiment.price` 1, is never compared (`compared_values` in `numbers.py`).
16. **The run rules' tool list names each tool's arguments** (`run_experiment(request, rationale; optional:
    request_id)`), generated by `tool_signature` in `opening.py` from `tools.ARGUMENTS` and
    `tools.run_experiment_schema`, the definitions the box server serves, because some agent programs hide tool
    schemas behind a search step. Changing them changes the run rules, which are versioned (`RUN_RULES_VERSION`
    in `platform.py`).
17. **`describe`'s experiments section** says `request` and `rationale` are two separate arguments, that the
    rationale is not a field of the request, and shows one whole call's arguments as JSON, built from the
    example request (or the request's field names) with the placeholder
    "<why you run this experiment and what you expect>".
18. **Variables in all creator text, filled in one place** (`creator.py`). Contract 5.1 covers every piece of
    creator text the agent reads, so `fill_creator_text(variant, *, rubrics=None, runner=None) -> AgentText`
    fills variables in schema `description`s (request, report, notes; the replay kit's column descriptions
    arrive there), final-submission `description` and `used_for`, result `meaning`, and the question text of
    rubrics shown to the agent. It returns a variant whose typed views hold the filled text while
    `variant.effective` and `config_digest` stay exactly as configured (records and digests never see filled
    text), plus the B6 problems with their place (`sandbox.json: results[1].meaning`). It is idempotent. The
    opening message, `describe`, the answer format, the evaluation text, `tool_definitions` and the
    final-evaluation statement all call it, and `broadbox.runtime` holds the filled variant (one line in
    `runtime/facade.py`), so the box server's refusals (`about`) and submission problems use the same text.
    Composed-message problems include the new B6 problems, which is how `check` reports them. Code that scans
    creator text for F2 must read `variant.effective`, not the filled views. `{{run_minutes}}` in a description
    stays a placeholder outside the opening message and `describe` unless the runner's value is passed. The
    public description's data is not filled: it is the hidden instance's data, not creator prose.
19. **The drafted instruction file starts with a note to its editor**, `DRAFT_NOTE`, an HTML comment asking
    them to rewrite the quoted third-person answers in words addressed to the agent, with the scientist.
    HTML comments never reach the agent: `read_instructions` and `task_text` drop them (`strip_comments`). The
    note is part of the draft text, so `check`'s "still the draft" comparison holds while the file is
    unchanged; a file whose only change is deleting the note is counted as edited. `check` can compare with
    `strip_comments` applied to both sides if that should not count.
