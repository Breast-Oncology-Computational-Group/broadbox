# `broadbox.runtime`, `broadbox.replay`, `broadbox.strategy`: creator code, worlds, held-out sets

Contract v3 sections 6 (functions), 5.6 to 5.8 (held-out sets, results, the replay kit), 9.1 to 9.5, 10.1 to
10.7, 11.2 and 11.3, and the changes after Arya Rao's reply in `src/broadbox/AGENTS.md`. Tests:
`uv run pytest tests/runtime tests/replay tests/strategy`.

This module loads and calls creator code (or the replay kit), holds hidden data, builds and stores worlds and
resolves held-out cases. It does **not** charge, keep the experiment log, check reports against the report
schema, write agent-facing text or loop over evaluation seeds: the box server does.

## Files

| File | What it holds |
|---|---|
| `broadbox/__init__.py` | What creator code imports: `InvalidInput`, `private_file`, `Result`, `Pending`, `File`, `Refused`, `scored`, `missing`, `invalid`, `not_comparable`, `abstained` |
| `runtime/api.py` | Those objects, `ResultValue`, and the `private_file` guard |
| `runtime/facade.py` | `open_runtime`, `Runtime`, `Call`, `Reference`, `canonical_request`, `evaluation_seeds` |
| `runtime/outcomes.py` | `Report`, `Refusal`, `PendingReport`, `Fault`, `Quote`, `Problems`, `Evaluation` |
| `runtime/worlds.py` | `World`, `WorldStore`, the world record, digests and fingerprints, the run-start lookup |
| `runtime/heldout.py` | `HeldOutSet`, case numbering, public lists, closed files, `HeldOutMatcher` |
| `runtime/context.py` | `Context` and the noise keying |
| `runtime/core.py` | `WorkerCore`: loads code and runs one call; never raises |
| `runtime/worker.py` | The sandbox worker process (JSON lines, one child per call) |
| `runtime/backends.py` | `inline` and `worker` backends |
| `runtime/docker.py` | `docker` backend, the default image recipe, the start-up probe and the image listing. Run on Linux arm64 only (below) |
| `runtime/wire.py`, `runtime/loader.py` | Values across the boundary (the markers, `ArrayFile`); loading files by path |
| `replay/` | The kit: `table.py`, `kit.py` (`ReplayKit`), `measures.py`, `strategies.py` |
| `strategy.py` | `@strategy`, `Box` interface, `discover`, `run_strategy` |

## The facade

```python
from broadbox.runtime import open_runtime, Call

rt = open_runtime(folder, task="default", variant="default", backend="inline" | "worker" | "docker",
                  store=None | path | WorldStore, host_secret=None | bytes, image_digest=None,
                  no_fork=False,            # worker backend only
                  image=None,               # docker backend only
                  gpus=None)                # worker and docker: "all", "1", "device=0"
```

One `Runtime` serves one sandbox folder, task and variant, and any number of runs. Close it (`rt.close()` or
`with`) to stop worker processes. Opening never raises for a bad sandbox except `RuntimeOpenError` (no readable
`sandbox.json`, or no such task or variant); everything else lands in `rt.problems`.

| Member | Meaning |
|---|---|
| `rt.problems` | `list[config.Problem]`: the reader's problems, plus files that fail to import, missing called-for functions (`config.function_problems`), replay-table problems, held-out sets that cannot be resolved |
| `rt.sandbox`, `rt.base_variant` | The configuration as read |
| `rt.variant` | The variant with derived entries applied by `config.derive`: the kit's request and report schemas (in the effective configuration and its digest) and the static public lists (`variant.public_lists`) |
| `rt.functions` | Callable functions, kit-supplied included: subset of `oracle`, `evaluate`, `instances`, `cost`, `validate_request`, `validate_submission`, `validate_prediction` |
| `rt.supplied` | `{function: "sandbox.py" \| "public.py" \| "replay kit"}` |
| `rt.has_instances` | Worlds are built from seeds |
| `rt.kit` | The `ReplayKit` (host side), or None |
| `rt.request_schema()` | The request schema as served: derived or written, `public:<name>` substituted |
| `rt.merged_variant()` | `context.variant` and the `variant` argument of `instances`: public settings and `private/variants.json` merged (`framing` left out; `task` added when the sandbox has several tasks) |
| `rt.build_world(seed=None, *, source="local", world_set=None, slot=0, verify_twice=True) -> World` | Build a world, or return the stored one with the same identity. With `instances` a seed is required and the build runs twice and is compared (mismatch: `WorldError`, test A2). Without it, the one fixed world: `public.json` (or `{}`) and the private upload |
| `rt.load_world(world_id) -> World` | A stored world after the run-start lookup of 11.2 (hidden digest unchanged; every declared held-out set committed). `WorldError` otherwise |
| `rt.public(world) -> dict` | `public` for public-only functions and for `describe`: the world's public description, the variant's public settings, and `task` |
| `rt.oracle(world, request, call=None, *, state=None)` | `Report` \| `Refusal` \| `PendingReport` \| `Fault` |
| `rt.evaluate(world, submission, call=None)` | `Evaluation` \| `Fault`. One evaluation seed |
| `rt.cost(request, public)` | `Quote` \| `Problems` \| `Fault`. Without `cost`, `Quote(experiment.price, "price")` |
| `rt.validate_request(request, public, history=(), notes=None)` | `Problems` \| `Fault`: the kit's public rules first, then `validate_request` |
| `rt.validate_submission(submission, public, history=())` | `Problems` \| `Fault` (empty when not defined) |
| `rt.validate_prediction(request, prediction, public)` | `Problems` \| `Fault` (empty when not defined): one prediction of a program answer (8.7). `prediction` must be plain JSON: replace each numpy array with `{"shape": [...], "dtype": "float64"}` first |
| `rt.held_out(world) -> {name: HeldOutSet}` | Each declared set with its cases and truths. **Host only** |
| `rt.matcher(world) -> HeldOutMatcher` | The same-case rule of the listed sets, from public information only |
| `rt.reference(world) -> Reference \| None` | `answer` (scored fields, the shape `evaluate` receives), `kind`, `ceiling` (kit only) |
| `rt.invalid_examples(world) -> [InvalidExample]` | The kit's derived requests that must be refused: `kind`, `request`, `code`, `reads_before` |
| `rt.information_classes()` | The kit's classes: `{"public": [...], "bought": [...], "never_shown": [...]}`, or None |
| `rt.strategies() -> [Strategy]` | `strategies/*.py`, then the kit's `global_mean` and `group_mean` that apply to this variant |
| `rt.strategy_availability() -> {name: None \| reason}` | For each kit strategy: None when it applies, else why not in plain words (for `check`: gate 1 unchecked with that reason). `{}` without the kit |
| `rt.canonical_request(request) -> str` | The canonical form of 7.8 (keys sorted, one number form, `unordered: true` lists sorted). Use it for repeat detection so it agrees with the noise keys |
| `rt.example_requests()` | `examples/request.json` as a list |
| `rt.sample_result_set() -> str \| None` | A wet sandbox's sample results as `evaluate` reads them: the text of `private/sample_results.<ext>`, as it is (14.1). None without such a file; `ValueError` with several |

Module functions: `canonical_request(request, schema)`, `evaluation_seeds(secret, world_set, scoring_version,
count)` (10.7: HMAC-SHA-256 of `["evaluation", world_set, scoring_version, i]`, cut to 63 bits).

### `Call`

What the box server passes with `oracle` and `evaluate`. Plain data; `to_dict()` / `Call.from_dict()`.

| Field | Default | Meaning |
|---|---|---|
| `mode` | `"experiment"` | `"final"` for a call after the lock. `evaluate` is always final |
| `log` | `[]` | The run's charged experiments: `{experiment, request, rationale, notes, report, cost}`. Creator code gets them without `rationale` and `notes`, in `oracle` and in `evaluate` alike (`_strip_log`): the agent's reasoning is never judged by code |
| `counts` | `{}` | The run's noise counts, `{key_id: earlier charged draws}` |
| `stage` | None | The current stage's name |
| `overlap` | None | Per secret set, ids the run also measured (final mode only) |
| `evaluation_seed` | None (0) | The seed of a final-mode call |
| `settings` | None | `context.settings` in final mode; None means `final_evaluation.settings` |
| `exclude` | `{}` | `{set: [case ids]}` removed from `hidden["held_out"]`: the second call for a secret set |
| `result_set` | None | A wet task's loaded results, handed to `evaluate` as `hidden["result_set"]` (10.3). None: no results are loaded, and the box server does not ask `evaluate` for the measured results |
| `files_dir` | None | The host path of a read-only folder of frozen `.npy` files, for `evaluate` and final-mode `oracle` (8.7). Each `wire.ArrayFile` in the call's arguments reaches creator code as that file's array (below). Ignored in experiment mode |

### Outcomes (`runtime/outcomes.py`)

Every call returns one of these and never raises for anything creator code did. Each has `kind` and `to_dict()`.

| Type | `kind` | Fields | Box server does |
|---|---|---|---|
| `Report` | `report` | `report` (dict; `File` objects inside), `cost` (Decimal or None = the quote), `hidden` (new state without reserved parts, or None), `draws` (`{key_id: n}`), `files` | Report check (schema, `limits.report_bytes`, cost <= quote), then store and charge; add `draws` to the run's counts **only when charged** |
| `Refusal` | `refused` | `problems` | Refuse free, `invalid_request` (7.7) |
| `PendingReport` | `pending` | `reference` | Keep the row `running` with its reference and the quote reserved; answer `state: "running"`; store and charge when the host delivers the report (`server/AGENTS.md`) |
| `Fault` | `fault` | `reason`, `detail` (**operator only**), `function`, `fault_id`; `agent_view()` = `{"code": "server_fault", "fault_id"}` | Free `server_fault`; `detail` to the operator's log only |
| `Quote` | `quote` | `price` (Decimal), `source` (`cost` \| `price`); a float from `cost` is rounded to `COST_DECIMALS` (9) places, so `0.1 * 3` quotes 0.3 | Budget test |
| `Problems` | `problems` | `problems` (sentences or `{field, message}`), `ok` | Refuse with `invalid_request` / `invalid_submission` when not `ok` |
| `Evaluation` | `evaluation` | `results` (`{name: ResultValue(status, value, n, of, reason)}`), `per_case`, `problems` (operator) | Steps 5 to 9 of 10.5 |

`Fault.reason`: `exception`, `invalid_input` (`InvalidInput` raised by `oracle`/`evaluate`/`instances`; its
message is in `detail`), `timeout`, `bad_return` (not JSON, NaN, not an object, negative cost, malformed
problems), `crashed` (the call's process died), `not_defined`, `worker_lost` (the worker stopped answering; it
is restarted on the next call). `InvalidInput` raised by a public-only function is not a fault: it is one
problem in `Problems`.

`Evaluation.results` holds exactly the declared computed results. A result `evaluate` left out is
`evaluation_error` ("left it out"); a non-finite value is `evaluation_error`; any undeclared name returned makes
every computed result `evaluation_error`. A bare number over a held-out set gets `n = of =` the number of cases
handed to `evaluate` (10.3). Judged results are never asked of `evaluate`; a task whose every result is judged
returns `Evaluation({})` without calling anything. Apply 10.5 step 6 (`missing` from `reads`, `abstained`,
`needs_experiments`) after, so it overrides what the runtime set.

## The hidden state each function sees (6.6)

| Call | `hidden` |
|---|---|
| `oracle`, `mode == "experiment"` | Stored state (or `state=`) without `held_out`, `reference`, `judge_questions`. A fixed world: `{}` |
| `oracle`, `mode == "final"` | The same plus `held_out` (minus `call.exclude`) |
| `evaluate` | All of it (minus `call.exclude`) |
| public-only functions, strategies | None |

A world that changes: `Result(report, hidden=...)` comes back as `Report.hidden` without reserved parts. Store it
with the charge and pass it back as `state=` on the run's next call. Reserved parts always come from the world.

`private_file(name)` resolves inside `<sandbox>/private` (no `..`, no absolute path, no link out; `{variant}` is
replaced). It raises `PrivateFileError` outside a call, in a public-only function (also at the import of
`public.py`), and, in experiment mode (`oracle` during a run, `instances`, the import of `sandbox.py`), for the
files a held-out set's `cases` names, the `private:` truth files its cases name, and `private/reference.json`
and `private/<variant>/reference.json`. Locally this is a guard; only the docker backend makes those files
physically absent.

**Closed files are decided by file identity, never by spelling** (`api.same_file`, `api.is_closed`): the
requested path is resolved (links followed) and compared with each closed file with `os.path.samefile` (device
and inode), so `HELD.json` on a case-insensitive disk (macOS), a hard link and a symbolic link to a closed file
are all closed. When either path does not exist, the two are compared case-folded. The same rule decides which
files the docker backend leaves out of the experiment mount (`stage_experiment_private`) and which top-level
folders stay out of the image (`private/`, `strategies/`, ...: also `Private/` or a link to `private/`).

## Noise keying (6.6, 11.3)

Each draw is `HMAC-SHA-256(world key, canonical_json([measurement key, k]))` cut to 63 bits.
`context.seed(name)` returns it; `context.rng(name)` returns `numpy.random.default_rng(it)`. Each call of either
takes one draw.

- **World key**: experiment mode, the world's noise key (`record["noise_key"]`, host only): `HMAC(host_secret,
  "noise:" + world_id)` with a host secret, else 32 random bytes stored in the record. Final mode: the
  evaluation seed.
- **Measurement key**: `"request:" + canonical request` with no name (notes and rationale are never part of it),
  `"name:" + canonical_json(name)` with one. `key_id` = first 32 hex digits of its SHA-256.
- **k**: `repeats: fresh` in experiment mode: `counts[key_id]` (passed in) plus this call's earlier draws under
  the key. Otherwise only this call's earlier draws, so `same` gives one result per request.
- `context.repeat_index` = `counts[key_id of the request]` under `fresh`, else 0.
- The box server owns the counts: pass the run's `counts` in every `Call`; after a **charged** report add
  `Report.draws` to them. A refusal, a fault or a report that fails the check moves nothing. Store key ids and
  `k` in host-only log columns.

## Worlds (6.5, 11.2)

`World`: `world_id`, `public` (the public description; exact decimals as in the configuration), `hidden`
(a copy; floats as creator code sees them; top-level `bytes` are binary parts), `record` (host only),
`shareable()` (fingerprints, public digest, held-out mode/version/count/fingerprint, status: what may leave
the host). `repr` never shows the seed.

The record (host only) has `world_id`, `sandbox`, `sandbox_version` (None: set by the version record),
`task`, `variant`, `world_set` (`ws_fixed_v1` for a fixed world, `ws_local` for a seed unless given), `slot`,
`source`, `image_digest`, `code_digest`, `private_upload_digest`, `seed`, `hidden_state`, `hidden_digest`,
`public_digest`, `fingerprint` + `fingerprint_random`, `held_out` (per set: `mode`, `version` 1, `count`,
`source`, `digest`, `fingerprint`, `random`, and for a pick `pick: {seed, drawn, strata}`), `noise_key`,
`world_card` None, `result_set` None, `committed_at`, `first_run_at` None, `status` `active`, `disclosure`
`private`, `changes` [], `identity`. The box server sets `first_run_at` and saves with `rt.store.save(world)`.

Identity (the store's key): sandbox, task, variant, seed, source, world set, slot, image digest, the digest of
the code (every file but `private/`, `strategies/`, `examples/` and `local/`, the folder that never leaves the
scientist's computer) and of the private upload. `WorldStore(folder)`
writes `<folder>/<world_id>/{record,hidden,public}.json` and `parts/`; `WorldStore()` keeps worlds in memory.

What a world holds: with `instances`, its `public` and `hidden` as returned, `hidden["held_out"]` replaced by the
numbered sets. Without it: `hidden` = only the reserved parts: `held_out` (each `private:` or pick set),
`reference` (`private/<variant>/reference.json`, else `private/reference.json`, else the kit's).

When the kit cannot form the reference answer (two scored `values` fields, say), `WorldError` carries `fix` and
`where`, and `check`'s A2 prints them. With the sandbox's own `evaluate` the fix is `REFERENCE_FILE_FIX`: write
`private/reference.json`. Only without one is it the kit's own `KitError.fix`, "Write `evaluate` in `sandbox.py`
instead" (`replay.kit.OWN_EVALUATE_FIX`), which the opening problem of a kit-scored sandbox also appends. The
kit's messages no longer end in that sentence, because it was printed to sandboxes that already had `evaluate`
(creator trials of 2026-11-20).

## Held-out sets (5.6, 9.2, 9.3)

- `{"pick": n}` (kit, listed mode), `private:<file>` (a JSON list or JSON Lines; `{variant}` allowed) and
  `instances` (from `hidden["held_out"][name]`; also when `cases` is absent and the sandbox has `instances`).
- Sorted by the canonical JSON of `input` (unless `order: as_given`); each case gets `id` = `<set>-1`, `<set>-2`,
  ... in that order, unless it already has one. Two cases with one case key (the `same_case` fields) fail (E5).
- The public list under the set's name: one field per input → the sorted values; several → `{"id", "input"}`
  items sorted by canonical input. Never the truths.
- `HeldOutMatcher(variant, public_description, request_schema).match(request) -> [Match]`. `Match`: `set`,
  `list_name`, `label` (the value, or the id), `case_id` (multi-field sets), `unit` (`request` or
  `request.conditions[2]`), `fields` (`[{field: "request.compound", got, about}]`: the material for a `held_out`
  refusal). Rules: lists equal in canonical form (sorted when `unordered: true`); numbers within `resolution`
  (`ratio`, `abs`) whether or not the field has a grid, equal without one; a `ratio` compares two negatives by
  size and matches 0 only to 0 (check E5 fails a `ratio` rule with a held-out case at 0); text equal, or within
  `hamming` / `edit` (`_within_edit`: lengths more than k apart stop at once, only the band of width k is
  computed). `new_world` and `new_rule` sets never match. Secret sets are not in it. (Code review, 2026-12-01:
  a grid used to override a declared resolution, and a `ratio` fell back to equality at or below 0.)
- **Text is compared by spelling key** (`heldout.fold_text`): Unicode compatibility form (NFKC), case folded,
  whitespace trimmed and every run of whitespace collapsed to one space; also for text inside lists, and before
  `hamming` / `edit`. `"brca1"`, `" BRCA1"`, `"BRCA1\n"`, `"Brca1"` and `"ＢＲＣＡ１"` all match the case `BRCA1`;
  `"BRCA 1"` and `"BRCA2"` do not. Refusing a listed case is free and public, so the rule errs toward refusing
  the spellings a careless creator's code would treat as one name. Numbers are compared by value, as before.
  Test E5's case key uses the same folding, so two cases that differ only in spelling are one case key.

### The pick algorithm (listed mode)

1. **Seed**: `s = SHA-256(canonical_json([sandbox name, task]))` (32 bytes). No variant, so every variant of a
   task holds out the same cases.
2. **Entities**: the distinct values of the `same_case` columns in the table, as inputs such as
   `{"compound": "Compound 31"}` (numeric keys as numbers).
3. **Exclusion**: drop every entity that `examples/request.json` names (all its `same_case` fields equal).
4. **Strata**: group the rest by `group_column` (one stratum without it). A group must be constant per entity.
5. **Allocation** (largest remainder): quota_g = n × size_g / eligible; take floor; give the remaining places
   one each to the strata with the largest fractional part, ties broken by ascending
   `SHA-256(s ‖ canonical_json({"group": g}))`.
6. **Members**: in each stratum, the entities with the smallest `SHA-256(s ‖ canonical_json(input))` (hex).
7. Cases sorted by canonical input; truth = the entity's measurements nested over the remaining key columns
   (`{"0.01": {"viability": [0.41, 0.44, 0.42]}, ...}`), replicates in replicate order.

The recorded example draws Compound 03, 06, 07, 13, 15, 16, 23, 25, 29, 38 (classes A 2, B 2, C 1, D 3, E 1,
F 1; Compound 17, class C, excluded). It uses only `hashlib`, so every machine draws the same list.

## The replay kit (5.8)

- **Request format**: one field per key column, `enum` of its values in sorted order (numeric order for a
  numeric column), `type` `string` or `number`, every field required, nothing else allowed, `description` from
  `descriptions` (else the column's name).
- **Numeric keys** (decision 1 below): a key column whose every value is a decimal number is numeric. In a
  request and in the public lists its values are **JSON numbers** (`{"compound": "Compound 17", "dose": 1}`);
  in the schema `int` when whole, `Decimal` otherwise. In answer keys and truth keys they are **text in the
  shortest decimal form** (`"0.01"`, `"1"`): `broadbox.replay.key_text(value, numeric=True)`.
- **Report format**: one field per value column; `repeats: same`: the list of every replicate in replicate
  order (by `replicate_column`, numeric-aware, else file order); `fresh`: one number, the k-th replicate in a
  fixed order keyed to the world (each read takes one draw, so `repeat_index` counts reads).
- **Refusals**: public rules in `rt.validate_request` (step 6): unknown key value, a condition never measured,
  and with `fresh` a read after the last replicate (counted from `history`). The kit's `oracle` also returns
  `Refused` for these if they reach it. Held-out cases: the matcher.
- **Public lists** (`variant.public_lists`, then every world's description): one per key column under its name;
  `measured_conditions` (list of key objects) when the table is not a full grid; `replicates` (a number, or
  per-condition objects) with `fresh`; the group mapping under the group column's name (below); each listed
  set under its name; `<set>_cells` (`{"id": "<set>_cells-i", "input"}`) when not
  a full grid.
- **The group column** groups the held-out entities (5.8). The kit finds the key column it groups: a held-out
  set's one `same_case` column if the group is constant on it, else the first key column (in order) that has one
  group per value. The public mapping is keyed by that column's values (`{"Source A": "fermentable sugar", ...}`),
  whatever the held-out set's `same_case`. When no key column has one group per value, the problem says what the
  column is for and to change or remove it; `group_mean` is then unavailable.
- **Held-out cases in a `private:` file** (kit sandboxes): a JSON list (or JSON Lines). A case is
  `{"input": {...}, "truth": ...}`, `{"input": {...}}` alone, or the key values as a plain object. `input` names
  key columns (every `same_case` column) with values of the table. Without a truth the kit takes it from the
  table. A truth is one number, a list of replicates, `{value column: number or list}`, or that nested over the
  key columns the input leaves out (keys: shortest decimal text). Every case is stored in the kit's form (below).
  Every problem in the file is reported at once, as the creator's, with one correct case built from this
  sandbox's table. Outside the kit a case may also be its input alone as a plain object of request fields.
- **Information classes**: key columns and group column public, value columns bought, held-out rows and every
  other column never shown.
- **`evaluate`**: compares the one scored `values` field with the truths of the result's `over` set (or the only
  set). Its `keys` map to key columns: a column's list by name, a listed set's list by its `same_case`
  column (or by case id with several), `<set>_cells` by cell id. A cell's truth is the mean (or median) of its
  replicates (`final_evaluation.reference.replicates`). `per`: one number per distinct value of those columns,
  the mean over the rest, of predictions and truths alike. Measures: `rank_correlation` (Spearman, average ranks,
  computed in whole numbers so a perfect ranking is exactly 1.0), `kendall_tau_b`, `mean_abs_error`, `rmse`,
  `top_k_overlap` (top = largest values; items tied across the k-th place share). Rank measures give 0 when a
  side is constant. Each measure's possible values are `measures.RANGES` (the rank correlations -1 to 1, the two
  errors 0 or more, `top_k_overlap` 0 to 1), which the review sheet states (`spec/AGENTS.md` item 27). Returns `scored(value, n, of)`; no answer → `missing`; a gap → `not_comparable`. A
  `sandbox.py` `evaluate` replaces it **for every result**: a `measure` written beside it is a problem at load
  (decision 19), and a declared result the sandbox's `evaluate` leaves out is `evaluation_error` naming it.
- **What `per` means** (5.7, 5.8): `per` names the key columns whose values become the compared items. The kit
  first averages predictions and truths over every other key column, giving one number per distinct value of the
  `per` columns, and then compares those numbers as one list; it never splits the comparison into groups.
  `"per": "compound"` ranks the compounds by their mean over the doses; `"per": ["temp_C", "NaCl_M"]` ranks the
  temperature-and-salt combinations by their mean over the carbon sources. To compare inside groups, use
  `within`.
- **What `within` means** (an addition to 5.7 and 5.8, below): `within` names key columns; the kit splits the
  compared cases by each combination of their values, computes the result's `measure` inside each group over the
  remaining cases, and reports the mean over the groups, each group counted once. `"within": ["dose"]` ranks the
  held-out compounds against each other at each dose and averages the eight doses. A group where the measure
  says nothing is left out: fewer than two cases or every true value tied (rank measures), no more cases than `k`
  (`top_k_overlap`); error measures use every group. A group whose predictions are all tied is kept and scores 0
  on a rank measure, so a constant answer cannot dodge it. `n` is the number of groups used, `of` the number of
  groups; with no usable group the result is `not_comparable`. `within` and `per` in one result fail at load
  (config reader); a `within` column the answer's keys do not cover fails at load (runtime, `results[i].within`).
  Recorded example with `"within": ["dose"]`: reference 1.0 (8 of 8 doses), `global_mean` exactly 0,
  `group_mean` 0.70, noise ceiling 0.93.
- **Reference answer**: the truths in the answer's shape. **Ceiling** (`Reference.ceiling[result]`): for each
  replicate i, the score of "replicate i of every cell" against "the mean of the other replicates":
  `per_replicate`, `range`, `mean`. Recorded example: rank correlation [1.0, 0.988, 1.0] (mean 0.996), mean
  absolute error 0.033 to 0.035.
- `oracle.gap_rule: model` is reported by the reader as not available in this version.

## Strategies (6.9, 13.6) and the box interface

`@strategy(role=, knows=, expect=None)` marks `play(box, rng)`; `role` in `reference`, `shortcut`,
`uninformed`. `expect` is accepted and no longer read: test D4's `reach` part, which compared it with the
strategy's scaled score, was removed on 2026-11-21 (`check/AGENTS.md`). `discover(folder, kit=None)` loads
`strategies/*.py` by path (one `Strategy` per marked function; a file that fails to import gives a `Strategy`
with `load_error`). `run_strategy(strategy, box, seed=0)` plays it
with `numpy.random.default_rng(seed)`, then calls `box.submit(answer)`; it returns
`StrategyRun(name, role, answer, receipt, ok, error)` and never raises.

**The box a strategy plays through** (the box-server builder writes the real adapter):

| Method | Must return (the 7.2 result as a dict) |
|---|---|
| `describe(section=None)` | Must carry the public description (`rt.public(world)`) under `"public"` (or `experiments.public`), and `budget` with `experiments_left` |
| `run_experiment(request, rationale=None)` | The tool's result. **A strategy sends no rationale**: the adapter fills it with fixed text naming the strategy |
| `status(**paging)`, `write_notebook(entry)`, `check_submission(answer)`, `submit(answer)` | The tools' results |

The adapter also writes the two platform notebook entries with fixed text: one before the first experiment, one
after the last charged experiment before `submit` (unless the strategy wrote one there). The contract 6.9
example `one_at_a_time.py` runs unchanged; `tests/strategy/fakebox.py` is a minimal reference adapter.

Kit strategies (`replay/strategies.py`). The entity column is the column the group column groups (else the
held-out set's one `same_case` column, else the first key column). Reads: the open conditions (measured, from
`measured_conditions` or the key lists, and not matching a listed case) grouped by entity; each entity read at
budget / entities of its conditions (at least one), rotating by a stride coprime with their number; stop at
`over_budget`/`limit_reached`. Each item the answer asks for is a condition; its setting is its values of the
other key columns. `global_mean` predicts the mean of the reads at that setting, else the mean of every read
(so every held-out entity at one setting ties: rank correlation exactly 0 with `per` over the entity).
`group_mean` predicts the mean of its group's reads at that setting, else its group's mean, else `global_mean`'s
value. Values clipped to the field's range; required `text` fields get a fixed sentence. This serves held-out
entities (`new_entity`) and held-out conditions named by several key columns (`new_condition`) alike.
`group_mean` does not apply without a group column, when the group column groups no key column, or when the
answer's keys do not name the grouped column; neither applies when the answer has other than one scored `values`
field ("they fill exactly one scored table of numbers ..., and this answer has 2 (`a` and `b`)").
`rt.strategy_availability()` says which, in words `check` prints beside its score tables. Recorded example, budget
60: `group_mean` 0.883 / 0.120, `global_mean` 0.000 / 0.208 (rank correlation / mean absolute error).

## What a replay sandbox's own `evaluate` receives

`evaluate(hidden, submission, context)` in a sandbox served by the replay kit:

- `hidden == {"held_out": {set name: [case, ...]}, "reference": {values field: answer}}`. Nothing else: the
  table stays with the kit (open it with `private_file` if you need it).
- Each case is `{"id": "<set>-<n>", "input": {key column: value}, "truth": T}` (plus your `tags` if you wrote
  any). Cases are sorted by the canonical JSON text of `input` (its keys in alphabetical order), and `id`s are
  numbered in that order: read ids from `hidden`, never count them yourself.
- `T` is nested over the key columns `input` leaves out, in `key_columns` order, keyed by each value's shortest
  decimal text (`"0.01"`, `"37"`), and ends in `{value column: [replicates in replicate order]}`. When `input`
  names every key column, `T` is that last object itself. A truth you gave as one number is `[that number]`.
- `hidden["reference"]` is the answer that scores best: each item the mean (or median, by
  `final_evaluation.reference.replicates`) of its replicates, keyed exactly like `submission`.
- `submission == {values field: answer}`: scored fields only (`reviewed` and `recorded` fields are removed).
  The answer is nested in the order of the field's `keys`: a listed set with one `same_case` column is keyed by
  that column's value, a listed set with several by case `id`, a key column by the value's shortest decimal
  text.
- Numbers are plain Python numbers: `float`, and `int` where whole (`0.0` arrives as `0`).

Recorded example: `hidden["held_out"]["held_out_compounds"][0] == {"id": "held_out_compounds-1", "input":
{"compound": "Compound 03"}, "truth": {"0.01": {"viability": [w1, w2, w3]}, ..., "30": {"viability": [...]}}}`
and `submission == {"predictions": {"Compound 03": {"0.01": 0.98, ...}, ...}}`. A `new_condition` set named by
three key columns: `{"id": "held_out_37C-1", "input": {"NaCl_M": 0, "carbon_source": "Source A", "temp_C": 37},
"truth": {"growth_rate": [r1, r2, r3]}}` and `submission == {"predictions": {"held_out_37C-1": 0.31, ...}}`.

## Backends and the worker protocol (6.1, 7.5)

Three channels per backend: `sandbox` (`oracle` in experiment mode, `instances`; private upload without closed
files), `public` (public-only functions; no private upload), `evaluation` (`evaluate` and final-mode `oracle`;
a fresh process per call with the whole private upload).

- `inline`: one `WorkerCore` in the caller's process; every call still goes through a JSON encode and decode
  so creator code receives what it would from a worker. A call past its limit returns a `timeout` fault but its
  thread cannot be stopped. For `check` quick mode only, never for agent runs.
- `worker`: `python -m broadbox.runtime.worker --sandbox DIR --task T --variant V --role sandbox|public
  --access full|experiment|none [--no-fork | --in-process]`. Three modes (the `hello` reply says which, as
  `mode`):
  - `fork` (default): it imports the code once, then forks one child per call (a model loaded at import is
    loaded once; nothing a call changes survives it). Calls run side by side: requests carry ids and replies
    may come back in any order (`_Process` keeps one reply slot per id), so slow experiments are measured at
    the same time. The worker kills a child at its limit (SIGKILL) and answers `timeout`.
  - `spawn` (`--no-fork`, or where `fork` does not exist): each call is a fresh process that imports again, one
    at a time.
  - `in_process` (`--in-process`, chosen by the backend when `gpus` is set, for the `sandbox` and `evaluation`
    channels only): each call runs in the worker's own process, one at a time in arrival order, because a CUDA
    context does not survive a fork. What a call loads or changes stays for the next call (a deliberate
    difference from 6.2, recorded in `src/broadbox/AGENTS.md`). A call cannot be killed inside the process: at
    its limit the worker answers it `timeout` and every waiting call `worker_lost`, each reply marked
    `"exiting": true`, then exits; the backend drops it (`_retire`, counted in `restarts`) and the next call
    starts a fresh worker. A call that waited in line past its own limit is answered `timeout` without running.
    The backend sends an in-process channel one call at a time (`WorkerBackend._serial`), so a call's limit
    starts when it runs, not while it waits; and a worker it starts, a replacement included, answers `hello`
    (imports the sandbox) within `startup_seconds` before its first call is timed. `startup_seconds`: the
    backend's argument, else the environment variable `BROADBOX_STARTUP_SECONDS`, else 60; raise it for a model
    that takes longer to load. (Code review, 2026-12-01: calls queued inside the worker timed out, and a slowly
    loading replacement worker was answered `worker_lost` on every call.)
  The host waits limit + 5 s and treats silence as `worker_lost` (the worker is restarted on the next call).
  Creator output on standard output is redirected to standard error, which the backend drains to the
  `broadbox.runtime.worker` logger (host only).
- `docker`: the same worker in the sandbox's image: `docker run -i --rm --network none --read-only --tmpfs /tmp
  --cap-drop ALL --security-opt no-new-privileges --name broadbox-<sandbox>-<channel>-<random> [--gpus SPEC]
  [--volume <copy>:/sandbox/private:ro] <image> python -m broadbox.runtime.worker ... [--in-process]`. `--gpus`
  (and with it `--in-process`) is given to the `sandbox` and `evaluation` containers only, never `public`; it
  needs the NVIDIA container toolkit on the host. **Not run on a GPU**: `tests/runtime/test_runtime_docker.py`
  checks the command only. No `--cpus` or `--memory` is passed. The `sandbox` channel mounts a
  copy of `private/` without the closed files; `evaluation` mounts a copy of all of `private/`; `public` mounts
  nothing. Image: `DOCKERFILE` in `docker.py` (`python:3.12-slim`, the `broadbox` wheel, `requirements.txt`,
  the code at `/sandbox` without `private/`, `strategies/` and `local/`); `prepare_context(sandbox, wheel, out)`,
  `build_command`, `image_tag`, `probe_command` (test A1), `listing_command` (test E15).
  A sandbox that writes `sandbox_network` (2026-12-01) gets Docker's default network on its `sandbox` and
  `evaluation` containers (no `--network` flag; `DockerBackend.network`); `public`, `probe_command` and
  `listing_command` keep `--network none` always. A configuration that cannot be read gives no network.
- A call with `Call.files_dir`: `inline` and `worker` hand the worker the host path in the call's context.
  `docker` stages the folder for that one call (`stage_files`, in a `files-*` folder beside the private copies)
  and adds `--volume <copy>:/broadbox/files:ro` to that call's `evaluation` container; the context then names
  `/broadbox/files`. The copy is removed when the call ends, whatever its outcome. Only regular files named
  `<sha256 hex>.npy` are staged. A file is hard-linked when it is on the same file system as the temporary folder
  (`TMPDIR`) and already readable by other users, since a hard link shares the frozen file's mode; otherwise it
  is copied with mode 0644. The folder is 0755. A folder that cannot be listed is `Fault("bad_return")`
  without a container. **Not run in a container**: the build Mac has no Docker, so
  `tests/runtime/test_runtime_docker.py` checks the command, the staging and the call's plumbing with a stand-in
  `docker` that runs the local worker.

### The docker backend: where it has run, and what the first run found

Run on 2026-11-19 on one Linux machine: aarch64 (arm64), Ubuntu with Docker Engine 29.2.1 (root daemon), Python
3.12.3 on the host, `python:3.12-slim` in the image. `check --full` passed there on the four examples and the
two nutrient fixtures, and the claims below were confirmed by hand with `docker inspect`, `docker exec` and
`docker run ... find`. **Not run**: Docker Desktop on macOS, Windows (WSL2), amd64, rootless Docker, Podman.
The build Mac has no Docker, so `tests/runtime/test_runtime_docker.py` holds what the run found as tests of the
commands, mounts and build context.

What broke on the first run, and the rules that came of it:

- **Both mounts are copies.** The worker runs as uid 65534 (`USER` in the recipe), and a bind mount keeps the
  host's owner and mode: the experiment copy, made by `mkdtemp` (mode 0700), could not be read in the container
  (`PermissionError` on `/sandbox/private/viability.csv`, reported as the creator's A3). The `evaluation`
  channel mounted `private/` itself, which the root daemon could not reach on a network disk with root squash
  (`error while creating mount source path ... permission denied`). Now `stage_private` copies into a
  `mkdtemp` folder that only the user may open, and the mounted folder inside it is 0755 with files 0644; the
  copies are made once per runtime and removed by `close()`. Do not mount a creator's folder directly.
- **The build context is made readable by all** (`readable`), since `COPY` keeps a file's mode and makes root
  its owner: a creator's 0600 `sandbox.py` would be unreadable by uid 65534.
- **Containers are named** `broadbox-<sandbox>-<channel>-<random>`. Killing the `docker run -i` client does not
  stop its container, so `_Container.stop` removes the container by name when the client did not end cleanly.
- A fresh container for every `evaluate` call costs about 0.5 s to start on that machine; it dominates full
  mode's time (957 evaluation containers in one run of the `nutrient-effects` fixture).
- Confirmed by hand: the sandbox container's `NetworkMode` is `none`, with only `lo`, and connections to an
  address or a name fail; its root file system and the mount are read-only; the closed files (a held-out
  `cases` file, `reference.json`) are absent from the experiment mount and present in the evaluation mount;
  the public container has no `/sandbox/private`; no file of `private/` or `strategies/` is in the image, by
  name or by content hash; an `oracle` call past `experiment.max_seconds` is killed at the limit inside the
  container and the next call is answered by the same worker.

JSON lines, one object per line:

```
-> {"id": 1, "op": "hello"}
<- {"id": 1, "functions": [...], "supplied": {...}, "load_faults": {file: traceback}, "pid": 123, "fork": true,
    "mode": "fork"}
-> {"id": 2, "op": "call", "function": "oracle", "args": {"request": ..., "hidden": ...}, "context": {...}, "limit": 60}
<- {"id": 2, "outcome": {"kind": "report", "report": ..., "cost": ..., "hidden": ..., "draws": {...}}}
-> {"id": 3, "op": "shutdown"}
```

`args`: `instances` `{seed, variant}`; `oracle` `{request, hidden}`; `evaluate` `{hidden, submission}`; `cost`
`{request, public}`; `validate_request` `{request, public, history, notes?}`; `validate_submission`
`{submission, public, history}`; `validate_prediction` `{request, prediction, public}`. `context`: `variant,
task, mode, settings, log, stage, overlap, repeats, noise_key (hex), request_key, counts, evaluation_seed`, and
`files_dir` for a final-mode call with a files folder. Outcome kinds: `return` (`value`), `report`, `refused`,
`pending`, `invalid_input` (public-only), `fault` (`reason`, `detail`). A `File` travels as
`{"__broadbox_file__": {name, media_type, data (base64)}}`, a binary hidden part as
`{"__broadbox_bytes__": base64}`, an `ArrayFile` as `{"__broadbox_array_file__": {"name": "<sha256 hex>.npy"}}`.

Time limits (6.2 rule 6): `oracle` `experiment.max_seconds`; final-mode `oracle` and `evaluate`
`final_evaluation.max_minutes` × 60; public-only functions (`cost`, `validate_request`, `validate_submission`,
`validate_prediction`) 2 s; `instances` 300 s.

## Values across the boundary

Creator code receives plain JSON values: exact decimals (from `parse_json`) arrive as `float`, whole numbers as
`int`. What it returns must be JSON with finite numbers; numpy scalars are accepted. Reports come back with
floats; `Report.cost` is a `Decimal` read by its shortest form.

**Frozen arrays (program answers, 8.7).** A prediction's numpy arrays are frozen by the caller as `.npy` files
named `<sha256 hex of the file's bytes>.npy` in one folder per run. Put `wire.ArrayFile(name)` where the array
goes in `evaluate`'s submission (or a final-mode `oracle`'s arguments) and pass the folder as `Call.files_dir`:
only the name crosses the worker's standard input. Creator code receives a read-only numpy array,
`numpy.load(<folder>/<name>, mmap_mode="r", allow_pickle=False)` (a `numpy.memmap`; writing to it raises
`ValueError`). The name must match `^[0-9a-f]{64}\.npy$` both when the host encodes the marker and when the
worker opens it, so no name reaches outside the folder. A bad name, a missing file, or a file numpy cannot open
without unpickling ends the call as `Fault("bad_return")` whose detail begins "the call's arguments", before any
creator code runs. Without a files folder the marker is left as the plain mapping it is.

## Not built in this version

`notes_feedback`, `case_key`, `uninformed`, `stage_inputs`, `parse_results` are not
called (a sandbox that defines them is not refused here). Also not built: a `{"pick": n}` in secret mode (needs
the host's seed secret and the world set); the world record's `marker` and `world_card`; `context.cohort`;
`judge_questions` from a private rubric; the loop over evaluation seeds, aggregation, statuses across seeds and
the second call for secret sets (the box server, using `Call.evaluation_seed` and `Call.exclude`); the
two-fresh-containers build inside `build_world(verify_twice=True)` (it builds twice in one backend; `check`'s
A2 opens a second runtime instead, which with Docker is a second set of fresh containers); caching hidden states
in the worker (every call carries its hidden state); `oracle.gap_rule: model`.

## Decisions where the contract is silent or contradicts itself

1. **Numeric key values.** 5.8: "Numeric key values are written as text in their shortest decimal form (`1`,
   `0.01`), the same in the table, the requests and the keys." 2.5 and 7.2 show the request
   `{"compound": "Compound 17", "dose": 1}` and the refusal rule "one of 0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30".
   Followed the worked examples: requests and public lists use JSON numbers; text in the shortest decimal form
   is used for answer keys (JSON object keys are always text, as in `examples/submission.json`) and table cells.
2. **Names of derived lists** the contract describes without naming: `measured_conditions`, `replicates`, and
   the group mapping under the group column's name (5.8: "The measured combinations, when the table is not a full
   grid. The number of replicates per condition, with `repeats: fresh`. The group of each entity").
3. **The kit's refusals are public rules.** 5.8 lists them as refusals with `invalid_request`; 9.5: "For the
   replay kit BroadBox guarantees the rule itself: it generates the public list of measured conditions from the
   table's key columns and refuses from that list." So they run in `rt.validate_request` at step 6, before any
   quote, and `oracle` refuses them only as a fallback.
4. **`repeat_index` with names.** 6.6: "How many earlier charged draws this run has made under the same name, or
   for this exact request when no name is passed". An attribute cannot take a name, so it is the count of the
   exact request; named counts drive `rng(name)` / `seed(name)` directly.
5. **`seed` and `rng`.** 6.6: `context.seed` is "The same thing as one whole number"; 11.3: "The generator is
   numpy's `SeedSequence` seeded with the HMAC of the three values." Here `rng(name)` is
   `default_rng(seed(name))` and `seed` is the HMAC cut to 63 bits, so the two are literally the same draw;
   each call of either takes a draw.
6. **Undeclared names from `evaluate`.** 10.4 makes "an undeclared one is present" an `evaluation_error` without
   saying which results; here every computed result is `evaluation_error`, since a function returning names it
   should not is likely miskeyed.
7. **Local world identity.** 11.2: identity is "(image digest, private upload digest, variant, seed)". With no
   image (inline, worker) a digest of the sandbox's code stands in for the image digest.
8. **Pick seed bytes.** 11.2: "in listed mode by the SHA-256 of (sandbox, task)". The pair is written as the
   canonical JSON `["<sandbox>", "<task>"]`.
9. **Case ids.** 9.2: the box server "orders it by input, assigns ids in that order"; 5.6 gives `<set>-1`, ...
   for multi-field listed sets. Every set gets those ids; a case that already has an `id` (such as CodonBox's
   `S017`) keeps it.
10. **Truth files** (9.2: "BroadBox loads it for the evaluation only") are left as `private:` text in the hidden
    state; `evaluate` opens them with `private_file`, which allows it only in final mode. Loading `.npz` would
    need a format rule the contract does not give.
11. **`instances` runs with experiment-mode access** (held-out, truth and reference files closed). 6.5 opens
    those files only to "evaluation jobs and final-mode calls".
12. **The report check is split.** The runtime checks what only it can see (a JSON object, finite numbers, a cost
    of 0 or more); the box server checks the report schema, `limits.report_bytes` and cost <= quote (7.5 step 11).
13. **The kit's `fresh` order.** 11.3: "the k-th read of a condition returns the k-th recorded replicate in a fixed
    order keyed to the world": the order sorts replicate positions by `HMAC(world noise key, [condition, i])`.
14. **`top_k_overlap`** counts the largest values as the top; the contract does not say which end.
15. **Kit strategy reads.** 5.8: "read measurements spread evenly"; the algorithm is the one above (it matches
    `maintainers/make_drug_response_table.py`'s `even_reads`).
16. **After Arya Rao's reply**: `run_experiment(request, rationale=None)` on the strategy box (the adapter fills
    the rationale and the two notebook entries); `Call.log` items carry `rationale`, which the runtime removes,
    together with `notes`, before any creator function sees `context.log` (`oracle` and, since 2026-11-20,
    `evaluate` too, so the reasoning is never judged by code); judged results and `oracle.kind: none` need no
    function and nothing here assumes an oracle or a computed result.

17. **A wet sandbox's result set.** 14.1: "`evaluate`, which reads the results from `hidden["result_set"]` ... At the
    hackathon BroadBox puts the sample results file there as it is". The contract names no entry or path for
    that file. Convention: exactly one file `private/sample_results.<ext>`; `hidden["result_set"]` is its text,
    passed with `Call(result_set=...)`. The world record's `result_set` stays None.
18. **Spelling variants and file identity** (after the adversarial review). 9.2: "a text ... field matches when
    the values are equal in canonical form". Canonical form is read, for text, as the folded spelling key above,
    because an exact comparison let `brca1` through to an oracle that upper-cases it and returned the held-out
    truth. 6.5's closed files are decided by file identity, because a set of exact paths let `HELD.json` through
    on macOS.

19. **A sandbox's own `evaluate` beside a `measure`.** 5.8: "If `sandbox.py` defines `evaluate`, it replaces
    the kit's, the kit still supplies `oracle`, and `measure` is optional." Kept as written (one function
    computes every result; splitting results between the kit and the sandbox would leave which one computed a
    result to a reader's memory). A `measure` beside an own `evaluate` is reported once when the sandbox opens
    (`results[i].measure`, a contradiction), because it is never used and the result would otherwise come back
    `evaluation_error` on every answer.
20. **Held-out files for the kit** accept the natural forms above (an input alone, a truth as a number or a list)
    and store them in the kit's form, so `evaluate`, the reference answer and the ceiling see one shape.
21. **The group mapping** is keyed by the key column the group column groups, not by the held-out set's
    `same_case` columns (5.8 lists "the group of each entity" without saying which column is the entity).
22. **The kit's strategies** are generalised to held-out conditions named by several key columns (5.8 and 13.6
    describe them for held-out entities at doses): "setting" is read as the values of the other key columns.

23. **`within`: an addition to contract 5.7 and 5.8, made after the creator trials (2026-11-19).** In two
    independent trials on the same recorded table the scientist asked for held-out items ranked inside each
    condition, or each item's own conditions ranked. `per` averages first and then compares one list; nothing
    said "compare inside groups, then average", so both assistants wrote their own `evaluate` for a recorded
    table, which defeats "a recorded table needs no code" for the commonest request. `within` says it with no
    code. It is not combined with `per`: "average over some columns, then compare inside groups of others" has
    no clean single meaning, and two results say either part plainly.

24. **Program answers' arrays** (8.7 says arrays are frozen as `.npy` files and that `validate_prediction`
    exists; it does not say how they reach creator code). An array reaches `evaluate` as a read-only
    memory-mapped array and never as data on the protocol stream, which a prediction of about 114 MiB per case
    would fill. The worker does not check a file's digest against its name: the name is the freezer's, and
    reading every byte would undo the memory map. `files_dir` is ignored in experiment mode, where no prediction
    exists yet and the docker `sandbox` container has no files mount. A final-mode `oracle` request holding an
    `ArrayFile` is keyed for noise by its marker, that is by the file's digest. `validate_prediction` runs on the
    `public` channel like `validate_request` and receives no arrays, only the caller's shape-and-dtype
    descriptors.

## Easy to get wrong in the box server

- Parse requests with `broadbox.config.parse_json` before validating against the served schema: its numeric
  `enum` holds `Decimal`/`int`, and `Decimal("0.01") != 0.01` (float) in jsonschema's `enum`.
- A `values` answer is keyed by text: map a numeric public list item to its key with `replay.key_text(v, True)`.
- Use `rt.canonical_request` for repeat detection, so repeats and noise keys agree. Rationale and notes are never
  part of it.
- Add `Report.draws` to the run's counts only in the store-and-charge write; pass the whole `counts` with every
  `oracle` call of the run. Faults, refusals and failed report checks move nothing.
- Step 6 is `rt.validate_request` (kit rules and the creator's) and `rt.matcher(world).match`; validator
  problems and held-out matches together give `invalid_request`, matches alone `held_out`.
- `Fault.detail` and `Evaluation` reasons/problems are operator-only. A `Refusal`'s problems come from creator code
  that saw hidden data (7.7); send them, but they are the creator's responsibility.
- A final-mode `oracle` call needs `Call(mode="final", evaluation_seed=...)`; `evaluate` is one seed per call.
- `World.record` is host only (seed, noise key, random values). Copy `world.shareable()` into run records.
- Never use the `inline` backend for an agent's run: creator code would share the server's process.
- `rt.public(world)` is both what `describe` shows (with the configuration's text) and what the kit's strategies
  read under `"public"`.
- Replace every numpy array in a prediction with `{"shape": [...], "dtype": ...}` before
  `rt.validate_prediction`; an array left in is a `bad_return` fault. For `evaluate`, freeze it and pass
  `wire.ArrayFile(name)` with `Call(mode="final", files_dir=...)`.
- A mapping whose only key is a marker (`__broadbox_array_file__`, `__broadbox_bytes__`, `__broadbox_file__`,
  `__broadbox_upload__`) is read as that marker on the worker side wherever it sits in the arguments (an array
  file only when the call has a files folder). Agent-written JSON (an answer, a request) can hold one; refuse or
  escape such keys before they reach the runtime.
