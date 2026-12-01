# `broadbox.config`: the `sandbox.json` reader

Implements contract section 5 (contract v3), as changed by "Changes after Arya Rao's reply of 2026-11-18" in
`src/broadbox/AGENTS.md`, which wins where the two disagree. Tests: `tests/config/` (`uv run pytest tests/config`).

## API (import from `broadbox.config`)

| Name | Meaning |
|---|---|
| `read_sandbox(folder) -> ReadResult` | Read `<folder>/sandbox.json`. Never raises on a bad file |
| `read_sandbox_text(text, folder=None)`, `read_sandbox_data(data, folder=None)` | The same from text, or from data parsed with `parse_json` |
| `ReadResult` | `.sandbox` (None only when the file is unreadable, not JSON, or not an object), `.problems`, `.ok`, `.hard_failures`; unpacks as `sandbox, problems = result` |
| `Problem` | `kind`, `severity` (`hard_failure`), `test` (H5, H4, B6), `path` (JSON path as written: `variants[0].experiment.limit`; `$` for the whole file), `message`, `suggestion`; `.to_dict()` |
| `Sandbox` | `name`, `authors`, `folder`, `tasks`, `task(name="default")`, `variants` (all), `check_notes`, `raw`, `with_variant(v)` |
| `Task` | `name`, `variants`, `variant(name)` |
| `Variant` | `executor` (an `Executor`: the policy with defaults, Decimals), `failed_request`, `name`, `task`, `settings`, `budget`, `oracle` (`kind`, `replay`, `gap_rule`, `model`), `experiment` (`price`, `request_schema`, `report_schema`, `limit`, `minimum`, `max_seconds`, `one_at_a_time`), `final_submission.fields` / `.scored_fields`, `results`, `result(name)`, `held_out`, `repeats`, `framing`, `instructions`, `web_access`, `sandbox_network`, `giveaway_words`, `told_hints`, `elsewhere`, `headline`, `final_evaluation`, `results_to_agent`, `one_shot`, `report_is_evaluation`, `effective` (a fresh copy each access), `config_digest`, `written` (entry path -> JSON path where the file wrote it), `public_lists` |
| `derive(variant, request_schema=, report_schema=, public_lists=)` | The replay kit's (or `check`'s) way to supply derived entries; see below |
| `required_functions(sandbox) -> {"oracle": reason, ...}` | Functions the configuration calls for (`oracle`, `evaluate`, `instances`) |
| `function_problems(sandbox, defined)` | Missing called-for functions; `cost` with `experiment.price`; functions with `oracle.kind: none` |
| `private_variants_problems(sandbox, private_variants)` | A variant's `framing` in both `sandbox.json` and `private/variants.json` |
| `reference_file_problems(sandbox, has_instances, sandbox_dir=None)` | `private/<variant>/reference.json` for some variants and not others |
| `read_rubric(path_or_pointer, sandbox_dir, variant="default") -> (Rubric \| None, [Problem])` | Reads a judged result's rubric file (JSON; TOML on Python 3.11+). Never raises. Problems carry test G4 and the path `<rubric as written>#<entry>`. Checks where the rubric lives (10.14): shown to the agent, in the repository (a path relative to the sandbox folder); not shown or with knowledge questions, in the private upload (`private:<file>`, `{variant}` allowed) |
| `Rubric`, `RubricQuestion` | `pointer`, `path`, `private`, `judges_who`, `judges_per_submission`, `shown_to_agent`, `reads`, `answers`, `questions` (`id`, `result`, `text`), `truth_shown_to_judges`, `raw`, `digest` |
| `rubric_problems(sandbox, sandbox_dir=None)` | Test G4 for every judged result of every variant: the rubric exists and reads clean, states `shown_to_agent`, `judges.who` and `judges.per_submission`, has a question, every question names a judged result that uses this rubric, `reads` names declared fields, every judged result has a question. Also 10.10 rule 5: a model-judged result is never primary (no test id) |
| `parse_pointer`, `PrivatePointer`, `PublicPointer`, `resolve_private(spec, sandbox_dir, variant)`, `resolve_public(spec, description)`, `substitute_public(schema, settings)`, `PointerError` | The two pointers of section 5.1. `resolve_private` refuses any path that leaves `private/`, also by `..`, an absolute path, a variant name or a symbolic link |
| `parse_json`, `canonical_json`, `digest` | Exact-decimal JSON reading; RFC 8785 writing; `sha256:<hex>` |
| `entry_paths()`, `availability()`, `VARIANT_ENTRIES`, `NOT_AVAILABLE`, `KINDS` | The catalogue: every entry of section 5.4, its built mark, the V list, the exact not-available sentence, the problem kinds |

Problem kinds: `unreadable`, `malformed_json`, `wrong_type`, `unknown_entry`, `unknown_value`, `duplicate_entry`,
`missing_entry`, `invalid_value`, `contradiction`, `not_available`, `override_not_allowed` (H4),
`misplaced_entry`, `schema_keyword` (B6). Every problem is a hard failure. `not_available` messages contain the
exact sentence "this entry is not available in this version".

## How it works

- `entries.py` holds the catalogue (`CATALOGUE`): one spec per entry with its type, the V mark and the built
  mark. A spec checks a value and returns a cleaned copy; an unusable value is dropped, so its default applies
  and no later check trips over it. Change the built marks there when a later version builds an entry.
- `reader.py` merges (file, then the task's entries, then the variant's overrides), fills defaults and
  generated entries, and runs the checks that need the merged configuration. A finding that holds for every
  variant is reported once; one that holds for some names them. A `missing_entry` is not reported where a
  problem already sits at that path.
- Merging is per entry of section 5.4: namespaces (`oracle`, `experiment`, `framing`, `limits`, `told`,
  `report`, `notebook`, `final_submission`, `final_evaluation`, `release`) merge key by key; every other entry
  is replaced whole. So a task's `held_out` replaces the whole top-level `held_out` map, and
  `final_submission.fields` and `elsewhere` are replaced whole. `giveaway_words` of a variant extends the task's.

## Numbers in the effective configuration

`Variant.effective` is plain JSON data whose numbers are `int` (written without a fraction or exponent) or
`decimal.Decimal` (anything else), exactly as in the file. Write it with `canonical_json`, which puts each number
in the ECMAScript form RFC 8785 uses (`0.5`, `1000`, `1e-7`), and read it back with `parse_json`. `8` and `8.0`
have the same canonical form and digest. Typed attributes for credits, prices and bounds are always `Decimal`.

## Entries derived later (replay kit, `check`)

At read time a replay sandbox has no `experiment.request_schema` or `experiment.report_schema`, and no public
lists. The kit calls `derive(variant, request_schema=..., report_schema=..., public_lists=...)`, which returns a
new `Variant`: the two schemas go into the effective configuration (so `config_digest` changes), the public
lists go to `variant.public_lists` only (they belong to the public description, which has its own digest in
test F4). `sandbox.with_variant(new_variant)` returns a sandbox holding it. `check` drafting a report schema uses
the same call.

## `local/`

A sandbox's top-level `local/` holds files that never leave the scientist's computer (the key from coded names to
real names, a raw lab export): `pack` leaves it out of both archives and the image leaves it out. So an entry that
names a file the sandbox reads when it runs may not point there: `instructions` (`entries.SandboxFile`) and a
rubric (`RubricPath`) naming `local/...`, in any case, are invalid values (H5). Private files are named with
`private:` and cannot reach `local/` at all.

## Deliberate differences from the contract, with reasons

1. **Exact numbers in the digest.** RFC 8785 rounds numbers to IEEE doubles; `canonical_json` writes Decimals
   exactly. Identical for every number that survives a double round trip; never lets two credit amounts share
   a digest.
2. **`check_notes` is left out of the effective configuration.** `check` writes `measured` into it, which would
   change `config_digest` without changing anything a run does.
   A note is `{test, variant, note, by, measured}`; `by` (an addition of 2026-11-21, not in contract v3) accepts
   only `"assistant"` (`entries.NoteBy`): the coding assistant answered a technical flag itself and the scientist
   never saw the note. Without `by` the scientist confirmed it; any other value is an H5 problem whose message
   says to leave `by` out. What a note by the assistant answers is `check`'s rule (`check/AGENTS.md`).
3. **"A task that sets `name`" cannot be detected.** Section 5.11 writes a task as `{name, ...entries}`, so a
   task's `name` is its own name. The other four (`authors`, `release`, `check_notes`, `tasks`) are detected.
4. **Rules from the entry tables, not only from the 5.1 list**, are hard failures (H5): `oracle.gap_rule` only
   with kind `replay`; `measure`, `per`, `within`, `column`, `k` only with `oracle.replay`; `k` only and always with
   `top_k_overlap`; `column` required with several value columns; `from_report` only when the report is the
   evaluation, and then exactly one scored field; `{"pick": n}` only with the kit; secret-only held-out
   settings in listed mode; `when_missing` only with `range`; `executor` only with a `program` field;
   `headline` must name a primary result; `over` required with several held-out sets; `truth` required for
   damp; `same_case` required for `new_entity`; with `stages`, no top-level `final_submission`.
5. **Test B6's keyword rules on `experiment.request_schema`** (section 5.4) run in the reader, because they need
   the file alone. A `json` field's schema is held to JSON Schema 2020-12 keywords (H5).
6. **Required settings by field type**: `from` (choice, selection), `of` (ranking), `keys` (values), `schema`
   (json), `k` (selection). The contract lists them as the type's settings without a default.
7. **`oracle.model` requires `trained_on`, `heldout_accuracy`, `heldout_in_training`**; `valid_range` is
   optional (its absence sets `out_of_range` to `answer`).
8. **`oracle` is required by a `request` field only without `oracle.replay`**, since the kit supplies `oracle`
   (5.8). Section 5.1 states the `request` clause without that condition.
9. **`missing_cases: impute` with no finite range** is checked only for fields with `incomplete: accept`; the
   10.2 table says the setting applies only to those. A `number` field cannot set `incomplete`, so the
   "`number` field" half of the 5.1 sentence never triggers.
10. **The framing-in-both-files rule** looks at a variant's own `framing` override, not a top-level `framing`.
11. **Defaults not filled** because they are not knowable from the file: `limits.run_minutes` (the runner's),
    a field's `as` (by size), a held-out set's `unit` and the `new_condition` `same_case` (the request schema's
    fields), `experiment.limit` (none). `limits.report_bytes` is filled as 5,000,000 (5 MB, decimal).
12. **Result names** are ASCII letters, digits and underscores.
13. **`notebook.entry_before_first_experiment` is `false` in a budget-0 variant**, which has no experiments for
    the gate to precede; the third platform rule ("`submit` needs at least one entry") is
    `entry_before_submit: any`.
14. **A judged result takes no `over` default**: 10.2 says a result with `truth: none` has no key. The standard
    `notebook_review` result (10.14) is not added to the effective configuration: its rubric is being redrawn
    (package AGENTS.md, item 5) and no module consumes it yet.
15. **Rubric checks beyond G4's wording:** `answers` is required (the judges' closed answers), question ids are
    unique, and `rubric` paths may not leave the sandbox folder or name `private/` without the pointer.
16. **Result `within`** (an addition after the creator trials, not in contract v3): a key column or a list of
    them; the kit compares inside each group of their values and averages the groups. Read as
    `Result.within` (a tuple). Each name must be a key column (with a spelling suggestion), it applies only with
    `oracle.replay`, and `within` together with `per` in one result is a contradiction whose message says what
    each does. That the answer's keys cover the named column is checked by the runtime, which knows the
    answer's key lists (`runtime/AGENTS.md`).
17. **Result `range` is `[low, high]`** (built on 2026-11-22, for the review sheet; `spec/AGENTS.md` item 27).
    Contract 5.7 writes it `[worst, best]`, two numbers, for `when_missing: worst`. This version reads the
    lowest and the highest value the result can take, either of which may be `null` for an end with no bound
    (an error is `[0, null]`): a scientist states a range that way, and the direction already says which end is
    worst. `[null, null]` and a low end above the high end are invalid values; anything but a list of two numbers
    or `null`s is a wrong type (H5). Read as `Result.range`, a tuple. `when_missing` stays not available, and still
    needs `range`. A result scored by a replay kit `measure` needs none: the kit knows its measure's range, and a
    declared one wins over it.

18. **`executor.output_mib`** (2026-11-24): the most one prediction may send back, default 128, ceiling 512. 8.7
    has the host read the output "with a size cap" and gives the cap no entry; 128 MiB holds physim's largest
    prediction (about 114 MiB of float64). The ceilings 8.7 does not name (CPU seconds, the folder and file caps)
    are this version's.

## Built or not available: decisions beyond the assignment's list

Rule used: an entry marked Dec 1 is built only if a starter example of contract 15.2 / 18.3 needs it.

| Entry or value | Decision | Reason |
|---|---|---|
| `oracle.kind`: `dry`, `damp`, `wet` | built | 5.4: "Dec 1 for the others, each with its starter example" |
| `oracle.kind: none` | built (2026-11-18) | A task with budget 0, judged results only and no function. Enforced: budget above 0, a computed result, `oracle.replay`/`oracle.model`, any function (`function_problems`) |
| `budget: 0` | built | `small-model` and `wet-design` are one-round (18.3) |
| `budget_advisory` | not available | No example sets it; budget-0 examples do not use it (E16) |
| `experiment.price` | built (2026-12-01) | Number, 0 or more, exact decimal, variant-overridable, default 1. With `cost` in `public.py` it must be left out (`function_problems`); the runtime's `derive(price_rule=...)` then drops the fixed price from the effective configuration and sets `experiment.price_rule` (the docstring of `cost`, `""` without one), read as `Experiment.price_rule` / `Experiment.prices_vary` |
| `experiment.minimum` | not available | Kevin, 2026-12-01: not wanted. Default 0 stays in the effective configuration and in the 5.1 checks |
| `experiment.one_at_a_time` | built (2026-12-01) | Decision D24 of 2026-11-19 (slow experiments). Boolean, `false` in the effective configuration, a variant may override it (the entry table of section 5 marks it V). Read as `Experiment.one_at_a_time`; the box server refuses with `experiment_running` while one runs |
| `sandbox_network` | built (2026-12-01) | The starter's own entry (package AGENTS.md): `false`, or `{"reason": "..."}` (`true` alone and a missing reason are hard failures, as for `web_access`). Top level only, not variant-overridable; `false` in the effective configuration. Read as `Variant.sandbox_network`; the `docker` backend gives the `sandbox` and `evaluation` containers Docker's default network |
| `experiment.max_seconds` | built, no ceiling (2026-12-01) | D24: an experiment may take hours. The old ceiling of 240 is gone; the reader reports a contradiction (H5) when it is longer than `limits.run_minutes` |
| `report.scores_hidden_sets` | built | The small-model example's variant with experiments declares the preprint's form (10.1); with it, that variant no longer contradicts the 5.1 rule. Not a V entry |
| `report.granularity` | not available | No example needs it |
| `repeatability` | not available | 18.3 names seeds and tie width for small-model, not this entry |
| `withholds`, `after`, `carries` | not available | 18.6 places `after`/`carries` in step 6; the gene-network variants use `told.hints` (5.9 example) |
| `stages` | built (2026-12-01) | 5.10 and 8.6. `Variant.stages` holds `Stage(name, number, budget, instructions, final_submission, reveals, results_to_agent, declaration)`, each stage's `final_submission` with its own field names; the variant's combined `final_submission` names each field `<stage>.<field>` (`model.build_variant`), as `reads` does, and the reader checks `reads` against those names and gives stage fields their defaults. `stage_view(variant, n)` is the variant as the agent sees it at stage n (that stage's fields, the results shown so far); `first_stage_view`, `flatten_by_stage` and `nest_by_stage` convert. Stage names are letters, digits and `_`, unique; the first stage takes no `instructions`. `stages[].reveals` and `stages[].results_to_agent` stay not available |
| `held_out.<set>.resolution` | built (2026-12-01) | 5.6 and 9.2: one rule per field, exactly one of `ratio` (above 1), `abs` (above 0), `hamming` or `edit` (whole, from 1) (`entries.ResolutionRule`); a field outside `same_case` is a contradiction. The matcher (`runtime.heldout._same`) compares by distance; E5 fails a numeric `same_case` field with no grid and no resolution and a rule of the wrong kind for the field's type; E6 sends copies moved by half the resolution (and, for text, up to `k` characters changed); E7's `near_copy` probes just outside it. The secret sets' `nearest` audit is not built |
| `held_out` `mode: secret`, `strict: report_only` (2026-11-24) | built | A program answer predicts a secret set (8.7). The request path never consults one (the matcher and the public lists hold listed sets only) and its files are closed in experiment mode. A secret set must write `strict: report_only`: `zero_overlap`, the contract's default, needs the overlap audit, which is not built, so leaving `strict` out is reported as not available. `reveal_inputs` and `audit` stay not available |
| Field type `program`; `executor` (2026-11-24) | built | 8.7. `entry` (`<file>.py:<function>`, the file at the top of the folder) and `predicts` (a declared set with `mode: secret`) are required; `folder` defaults to the field's name (one plain name, no dots); `arguments` (default `{}`) keys and `seed_argument` are Python names, never a request field's name, and the seed is not also an argument; `prediction_schema` is a report-kind schema. One program field per variant. `executor` takes the contract's entries plus `output_mib` (difference 18), each above 0 and at most its ceiling (`model.EXECUTOR_CEILINGS`: 4 CPUs, 8 GiB, 2,400 CPU seconds, 600 seconds, 256 MiB folder and file, 512 MiB output, 7,200 scoring seconds); `file_mib` not above `artifact_mib`; `isolation: per_batch` not available. With a program field the effective configuration holds every `executor` entry with its default (in the digest) and `final_evaluation.failed_request: invalid`; `uninformed` is not available. `final_evaluation.seeds` must be 1 |
| `held_out.cases: "instances"` and `private:{variant}/...` | built | `instances`-related; per-variant files (5.9) |
| Field `as: file`, `file`; types `table` and `file` (2026-11-24) | built | `set`, `table` and `file` are always files; `values`, `text` and `request` with `as: file`; `number`, `choice`, `json`, `ranking` and `selection` are inline only (8.1's table). A file name is one plain name (`[A-Za-z0-9][A-Za-z0-9._-]*`, at most 100 characters), with a suffix of `model.FILE_FORMATS` for its type, optionally `.gz`; two fields may not share one (compared without case). This narrows 8.5, which only forbids a path that leaves the folder. `table.columns` maps a column name to `{type: text \| number \| choice, ...}`; `max_rows` defaults to 100,000 (8.13 says "a generic `max_rows`" and names no default). `file.max_mib` is capped at 256; raising it above 20 is not flagged yet (8.5: "raise it with a reason, which is flagged") |
| Field `abstain`, `incomplete: accept`, `placeholders` | not available | Step 6 and step 2 (placeholder tags); defaults filled |
| Result `method: judged`, `rubric`, `role: reasoning`; the rubric file | built (2026-11-18) | A judged result has `truth: none` (default; any other value contradicts), a `rubric`, and no `measure` or `from_report`. `rubric` on a computed result, and `role: reasoning` on a computed result, contradict |
| Rubric `truth_shown_to_judges: true` | not available | Knowledge questions stay an extension |
| `notebook.entry_before_first_experiment`, `notebook.entry_before_submit` | not available to write; effective configuration carries the platform's values | Platform rules since 2026-11-18: `true` and `after_last_experiment` in a variant with a budget above 0; `false` and `any` with a budget of 0. Any written value is reported and ignored |
| `rationale` | not an entry | The standard `run_experiment` argument is the box server's, not `sandbox.json`'s |
| Missing reference strategy (test D6) | nothing in config | It is a `check` flag in every profile; no config entry makes it a hard failure |
| Result `range` | built (2026-11-22) | The review sheet states each result's possible range; written `[low, high]` (difference 17) |
| Result `when_missing`, `needs_experiments`, `parts`, `group`, `non_overlap`, `depends_on`, `missing_cases` | not available | Placed in steps 5 and 6 (10.6, 10.8, 10.12) or unplaced, and no example uses them |
| Result `within` | built (2026-11-19) | Added after the creator trials: "compare inside groups, then average", which `per` cannot say; difference 16 |
| Result `ties_within`, `over`, `reads` | built | Small-model's tie width (C9, step 3); `over` and `reads` are first-workflow defaults (10.2) |
| `final_evaluation.reference.kind` | built: `true_answer`, `best_known`, `sample` | Default unchanged: `sample` for `wet`, `true_answer` otherwise. Every kind is accepted with every oracle kind: 5.4 and 10.7 restrict none, and 13.6's table describes the usual pairing (dry and replay `true_answer`, damp design `best_known`, wet `sample`) rather than a rule |
| `final_evaluation.reference.chosen` | built | Required with `kind: best_known` (5.4 "with `chosen`", 13.6 "with `chosen` saying how it was picked"); a contradiction with any other kind. `replicates: median` stays not available |
| `tasks` with exactly one task | built | Only more than one task is excluded |
| `pending` | nothing to recognise | It is a status BroadBox sets (10.4), not an entry of `sandbox.json` |
