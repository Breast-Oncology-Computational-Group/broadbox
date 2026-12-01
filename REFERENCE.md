# Reference for writing a sandbox's files

This file is for the coding assistant. Open it when you write `sandbox.json`, `sandbox.py`, a strategy, a
held-out file or a rubric. `AGENTS.md` holds the rules; this file holds the formats, each with a snippet that
`check` accepts. Every JSON snippet below marked `sandbox.json`, `fields`, `results` or `held_out` is read by
BroadBox's own configuration reader in the test `tests/docs/test_reference_snippets.py`, so a snippet that
stops working fails a test.

Words are those of `AGENTS.md`. The **agent** is the AI under test; **public** means treated as visible to the agent;
**hidden** means what it never sees.

## Where to look when something fails

| File, in the sandbox's folder | What it holds |
|---|---|
| `.broadbox/check-report.txt` | The last `check` report: the review sheet, hard failures (each with its exception request, if any), flags (each with its question for the scientist or its task for you), the baselines |
| `.broadbox/check-report.json` | The same report as data |
| `.broadbox/agent-view/<variant>/` | What the agent will read: `opening-message.txt` (its first message) and `describe.txt` (what the tool `describe` returns) |
| `.broadbox/check-faults.log` | The full error of creator code that failed during `check`. Read it instead of printing values yourself |
| `.broadbox/drafts/` | Drafted instruction files, when variants need different text |

Never raise an error or print a value in order to see what `hidden`, `context` or a submission holds. Their
shapes are below. A message you print can end up in your context, and you must not see hidden values.

## The files of a sandbox

| File | Written by | Public | What it is |
|---|---|---|---|
| `SPECIFICATION.md` | The scientist | Yes | The sandbox in words |
| `sandbox.json` | You | Yes | The settings |
| `instructions.md` | `check` drafts it, you edit it with the scientist | Yes | What the agent is told |
| `.broadbox/drafts.json` | `check` | No | Which files are still `check`'s own drafts, which it may write again |
| `sandbox.py` | You | Yes | `oracle`, `evaluate`, `instances`, when needed |
| `public.json` | You | Yes | The public description of a sandbox with one fixed hidden system and no `instances` |
| `examples/` | You | Yes | `request.json`, `report.json`, `submission.json`, `refused/*.json`; per variant `examples/<variant>/` |
| `strategies/*.py` | You | Yes | Scripted strategies |
| `baselines/*.json` | You, from the scientist or a model's reply | Yes | Human-designed baselines, and a model's answer without experiments (`AGENTS.md`, rule 12) |
| `rubrics/*.json` | You, from the scientist | Yes | The questions of a judged result |
| `requirements.txt` | You | Yes | Python packages beyond `numpy` |
| `prepare_table.py` | You | Yes | Turns the lab's file into the replay table |
| `reviewer-answers.json` | The reviewer; you save it | Yes | The reviewer's answers (`AGENTS.md`, rule 13) |
| `.broadbox/reviewer-idea.json` | The reviewer; you save it | No | The idea review's answers, on the drafted specification |
| `private/` | You | No | The hidden files BroadBox needs: data, `HIDDEN.md`, `reference.json`, held-out files, `variants.json`, sample results |
| `local/` | You and the scientist | No, and never packed | What stays on the scientist's computer: the key from coded names to real names, raw lab exports with real names or notes, anything else they want kept there. Git ignores it |

"Public" means treated as visible to the agent, and read by BroadBox's reviewers. Everything outside `private/`
and `local/` is public, `sandbox.py` and the strategies included. `pack` puts the strategies in the public
archive; BroadBox's runs leave them out of the sandbox's image, yet treat them as read by the agent. The ranges
and noise that `instances` and `oracle` draw from therefore go in `private/variants.json` (see "Variants"),
never in public code. "Public" never means published on the web. `check` reads public
Python code for hidden values like any public file: a run of hidden numbers, a text value of the reference
answer or the held-out truths, or a sentence of a private text file found in a `.py` file is a flag (E3, part
`in_code`), never a hard failure. With one fixed hidden system, a number in `examples/report.json` or the
specification's Example line that equals the real report of the example request is also a flag (E3, part
`example_values`): examples hold invented numbers.

## `sandbox.json`

One JSON object. An absent entry means its default. An entry BroadBox does not know, or one it knows and does
not build in this version, is a hard failure with a suggestion.

### A whole file

A small simulator with three functions (the agent picks nutrients and reads growth):

```json sandbox.json
{
  "name": "nutrient-effects",
  "authors": ["A. Scientist"],
  "oracle": {"kind": "dry"},
  "budget": 8,
  "experiment": {
    "request_schema": {
      "type": "object",
      "properties": {
        "nutrients": {
          "type": "array", "uniqueItems": true, "unordered": true,
          "items": {"enum": ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]},
          "description": "The nutrients added to the medium. An empty list is the plain medium."
        }
      },
      "required": ["nutrients"],
      "additionalProperties": false
    },
    "report_schema": {
      "type": "object",
      "properties": {"growth": {"type": "number", "description": "Growth after one day, in optical density."}},
      "required": ["growth"],
      "additionalProperties": false
    }
  },
  "final_submission": {
    "fields": {
      "effects": {
        "type": "values", "keys": ["public:nutrients"], "min": -1, "max": 1,
        "description": "The effect of each nutrient on growth, from hinders to helps."
      }
    }
  },
  "results": [
    {"name": "effect_error", "direction": "lower",
     "meaning": "Average distance between the stated and the true effect of each nutrient."}
  ]
}
```

### Every entry built in this version

| Entry | Default | Meaning |
|---|---|---|
| `name`, `authors` | Required | The sandbox's name and its authors. Changing `name` changes which cases BroadBox picks to hold out |
| `oracle.kind` | Required | `replay`, `damp`, `dry`, `wet` or `none`. The feedback is wet, damp or dry; `replay` is its own kind and sits in the damp track at the hackathon. `none` means nothing is measured: there is no oracle, and it is not a fifth kind |
| `oracle.replay` | None | A recorded table (see "Recorded tables") |
| `oracle.gap_rule` | `refuse` | A request for a combination never measured is refused free. Only with `replay` |
| `oracle.model` | None | Required for `damp` (see "A predictive model") |
| `framing.origin`, `framing.context` | From the kind | What the hidden system is; what the agent is told it is. Written only when they differ from the default |
| `budget` | Required | Experiments the agent may run before its final answer. `0`: none |
| `experiment.request_schema` | Derived for `replay` | The format of one request (below) |
| `experiment.report_schema` | Drafted by `check` | The format of one report: any JSON Schema |
| `experiment.price` | 1 | The credits each experiment costs, 0 or more, as an exact decimal (`0.5` is one half). The budget is then in credits, and the agent is told the price. A variant may set its own. Left out when `public.py` defines `cost` (below) |
| `experiment.limit` | None | A cap on charged experiments, beside the budget |
| `experiment.max_seconds` | 60 | Time limit of one `oracle` call. No fixed ceiling, but not longer than the run (`limits.run_minutes`). A call still going after 30 seconds answers the agent "running" and goes on (see "Slow experiments") |
| `experiment.one_at_a_time` | `false` | `true`: while one experiment is running, a new one is refused free with `experiment_running`. A variant may set it |
| `experiment.bulk_fields` | None | Report fields always delivered as files in the lab folder: `[{"field": "...", "format": "json" \| "csv" \| "npz"}]` (see "Files in a report") |
| `repeats` | `same` | `same`: an identical request returns the earlier report free; with a recorded table, one report holds every replicate of the condition. `fresh`: each request is a new measurement, charged; with a recorded table, it reads the condition's next replicate, a request after the last is refused free, and the public list `replicates` tells the agent how many each condition has |
| `report.scores_hidden_sets` | `false` | `true` when an in-run report carries scores on hidden test material |
| `instructions` | `instructions.md` | The instruction file of a variant |
| `web_access` | `false` | `{"reason": "..."}` turns web access on. With `elsewhere.reports` `published` or `computable`, `check` flags E16 and asks whether the agent may look results up |
| `sandbox_network` | `false` | `{"reason": "..."}` lets the sandbox's own code (`oracle`, `evaluate` and the functions they call) reach the network: an online model, database or service. Its containers then run on Docker's default network; the public-only functions and the agent never get it. A variant cannot change it. `check` flags A15 for the scientist: an outside service that changes or goes down changes or fails experiments. Any key the code needs goes in `private/` and is read with `private_file`, never written in public code |
| `final_submission.fields` | Required | The parts of the answer (below) |
| `held_out` | None | Sets of cases kept back for scoring (below) |
| `elsewhere` | Absent | `{"reports": "no" \| "published" \| "computable", "held_out": "no" \| "published", "rule": "secret" \| "public"}` |
| `giveaway_words` | `[]` | Words that would give the answer away; `check` searches the agent's text for them |
| `told.hints` | None | Each hint, word for word; each must appear in the instruction file |
| `results` | Required | The numbers the evaluation returns (below) |
| `stages` | None | The answer in parts, each locked before the next is shown (see "Stages"); the top-level `final_submission` is then absent |
| `executor` | Defaults per entry | Limits for running an answer that is a program; only with a `program` field ("An answer that is a program") |
| `headline` | The only primary result | The one result a task ranks by, or `none` |
| `final_evaluation.seeds` | 1 | How many times one answer is scored, when scoring is random |
| `final_evaluation.settings` | None | `context.settings` in a final-mode call |
| `final_evaluation.reference` | Kind from the oracle | `{"kind": "true_answer" \| "best_known" \| "sample", "chosen": "..."}`; `chosen` is required with `best_known` |
| `results_to_agent` | `after_lock` | After the lock the agent sees each result, except a result that rests on fewer than 10 cases, which is kept back until BroadBox stops using those hidden answers for scoring, and a judged result or one waiting for a lab, which shows as pending |
| `variants` | One variant, `default` | Versions of the task (see "Variants") |
| `tasks` | One task | One task only in this version: more than one is not available. A second question is a second sandbox folder |
| `check_notes` | None | The answers to flags, exception requests on hard failures, and the answers to the reviewer's questions (`V1` to `V17`): `{"test", "variant", "note"}`. A note without `by` was confirmed by the scientist; a note you wrote yourself on a flag for the assistant, which the scientist never saw, adds `"by": "assistant"`. `check` adds `measured` to a note on a flag or a hard failure |
| `limits.run_minutes` | The runner's standard limit (`serve`: 180) | Wall-clock minutes the sandbox asks for one run. A request: the runner may lower it, and the agent is told the value that applies. `{{run_minutes}}` in the instruction file shows it |

Not available in this version (a hard failure if written): `budget_advisory`,
`experiment.minimum`, `experiment.notes_schema`, `experiment.request_file`,
`repeatability`, `report.granularity`, `notebook.*`, `limits.report_bytes`, `executor.isolation: per_batch`,
`never_shown`, `bought`, `withholds`, `after`, `carries`, `final_evaluation.max_minutes`,
`final_evaluation.check_settings`, `final_evaluation.alternatives`, `final_evaluation.failed_request:
uninformed`, `evaluation_unit`, `summary`, `stages[].reveals`, `stages[].results_to_agent`, `lab_batch`. `executor` applies only with a `program` field
("An answer that is a program").

### The request format

`experiment.request_schema` is a JSON Schema that BroadBox turns into words for the agent, so it allows only
these keywords: `type`, `properties`, `items`, `required`, `additionalProperties` (only `false`), `enum`,
`const`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `multipleOf`, `minLength`, `maxLength`,
`minItems`, `maxItems`, `uniqueItems`, `oneOf`, `anyOf`, `description`, `unordered` (BroadBox's own: the order
of a list carries no meaning) and `pattern` (with a `description` beside it).

A request uses `minimum` and `maximum`. A final-submission field uses `min` and `max`. Give every property a
`description` of one short sentence.

```json sandbox.json
{
  "name": "inhibition-kinetics",
  "authors": ["A. Scientist"],
  "oracle": {"kind": "dry"},
  "budget": 20,
  "repeats": "fresh",
  "experiment": {
    "request_schema": {
      "type": "object",
      "properties": {
        "substrate_um": {"type": "number", "minimum": 0.1, "maximum": 100,
                         "description": "The substrate concentration, in micromolar."},
        "inhibitor_um": {"type": "number", "minimum": 0, "maximum": 50,
                         "description": "The inhibitor concentration, in micromolar; zero means none."}
      },
      "required": ["substrate_um", "inhibitor_um"],
      "additionalProperties": false
    },
    "report_schema": {
      "type": "object",
      "properties": {"rate": {"type": "number"}},
      "required": ["rate"],
      "additionalProperties": false
    }
  },
  "final_submission": {
    "fields": {
      "km": {"type": "number", "min": 0.01, "max": 1000,
             "description": "Your estimate of the Michaelis constant, in micromolar."}
    }
  },
  "results": [
    {"name": "km_error", "direction": "lower", "meaning": "Distance between the stated and the true constant, on a log scale."}
  ]
}
```

### Pointers and variables

- `private:<file>` names a file inside `private/`, such as `"private:viability.csv"`. `{variant}` in it is
  replaced by the variant's name: `"private:{variant}/cases.json"`.
- `public:<name>` names a list of the public description: what `instances` returns under `public`, what
  `public.json` holds, a list the replay kit derives, or a listed held-out set. Inside the request schema,
  `public:<name>` may also stand for a variant's public setting: `"items": {"enum": "public:genes"}`.
- Text the agent reads may hold variables: `{{budget}}`, `{{experiment_limit}}`, `{{run_minutes}}`, or any
  entry by its path, such as `{{held_out.held_out_compounds.cases.pick}}` or `{{settings.genes}}`. BroadBox
  fills them in the instruction file, in every `description` and `used_for`, in each result's `meaning`, and in
  a rubric shown to the agent. An unknown variable is a hard failure. A literal number equal to a value you
  configured is flagged for you (F2); if it only happens to be equal, say so in your own note.

## Final-submission fields

Each field has a `type` and a `description`. Every field may also have:

- `role`: `scored` (the default: read by the evaluation), `reviewed` (read by reviewers, never scored) or
  `recorded` (kept only);
- `used_for`: one sentence on what the evaluation does with the field. The default is "compared with the hidden
  truth". Write it whenever the use is anything else;
- `required`: `true` by default.

Give every number its `min` and `max`: the lowest and highest sensible value from the scientist's answer to the
Final submission question (`HELPER.md`, A8). `check` draws answers made with no knowledge of the system between
them, and the agent is told them, so never take them from the data's own lowest and highest values.

```json fields
{
  "growth_rate": {"type": "number", "min": 0, "max": 2,
                  "description": "Your predicted growth rate, per hour."},
  "colonies": {"type": "number", "integer": true, "min": 0, "max": 500,
               "description": "Your predicted number of colonies."},
  "mechanism": {"type": "choice", "from": "public:mechanisms",
                "description": "The kind of inhibition.", "used_for": "compared with the true mechanism."},
  "claims": {"type": "text", "max_chars": 4000, "role": "reviewed",
             "description": "Short claims about the patterns you found."},
  "predictions": {"type": "values", "keys": ["public:compound", "public:dose"], "min": 0, "max": 1.5,
                  "description": "Predicted viability for each compound at each dose."},
  "design": {"type": "selection", "from": "public:treatments", "k": 3,
             "description": "The treatments to plate together, by their ids."},
  "order": {"type": "ranking", "of": "public:compound",
            "description": "The compounds from most to least potent."},
  "sequences": {"type": "set", "count": 20, "unique": true,
                "item": {"type": "string", "minLength": 8, "maxLength": 8},
                "description": "Twenty sequences to test."},
  "model": {"type": "json",
            "schema": {"type": "object", "properties": {"slope": {"type": "number"}}, "required": ["slope"]},
            "description": "The fitted model's parameters."}
}
```

- `choice` takes one item of a public list (`from`). There is no `enum` type and no `options` setting.
- `values` is a table of numbers keyed by one or more public lists (`keys`), nested in the order of `keys`. A
  numeric list's items are keys written as text in their shortest form (`"0.01"`, `"1"`).
- `selection` takes `k` different items of a public list; `ordered: true` makes their order count.
- `ranking` orders every item of a public list (`of`).
- `set` is a list of `count` items, each matching the JSON Schema `item`. It is always handed in as a file
  (below).
- `json` is any value matching a JSON Schema 2020-12 `schema`.
- `request` is one request in the experiment's own format, for a one-round design whose report is the
  evaluation. It takes no setting of its own:

```json fields
{
  "design": {"type": "request",
             "description": "The panel you recommend, in the request format of the experiments.",
             "used_for": "The model reports on it once more, and that report is the evaluation."}
}
```

**A final answer of several items when one experiment is a single item.** The `request` type above fits
when one experiment already holds the whole design (a panel of eight recipes). When one experiment tests one
item and the final answer is several, use a `set` whose `item` repeats the request's schema, and score it in
the sandbox's own `evaluate` (for a model, by asking the model about each item):

```json fields
{
  "design": {"type": "set", "count": 3, "unique": true,
             "item": {"type": "object",
                      "properties": {"level": {"enum": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]}},
                      "required": ["level"], "additionalProperties": false},
             "description": "Three different levels for the lab to adopt, each in the form of one experiment.",
             "used_for": "The model predicts the yield of each level, and the result is their mean."}
}
```

```python
def evaluate(hidden, submission, context):
    return {"mean_yield": float(np.mean(predict([item["level"] for item in submission["design"]])))}
```

**Answers handed in as files.** An agent can type at most 8 KB into one call. A larger answer is a file: the
agent writes it in the folder `submission/` of its working folder, beside `lab/`, and calls `submit` without
it; BroadBox copies the file when the agent calls, reads it, and checks it exactly like a typed answer. `set`,
`table` and `file` fields are always files. A `values`, `text` or `request` field becomes one with
`"as": "file"`. `file` names the file; without it the name is the field's name with its type's first format:

| Type | Formats BroadBox reads (the first is the default) |
|---|---|
| `values` | `.csv` (one column per key list, then one named after the field), `.json` (the nested object), `.npy` (a NumPy array, one axis per key list) |
| `set` | `.jsonl` (one member per line), `.json` (a list), `.txt` (one text member per line) |
| `table` | `.csv` (a header with the columns), `.jsonl` (one row object per line), `.json` (a list of rows) |
| `text` | `.md`, `.txt` |
| `request` | `.json` |

Any of these may end in `.gz` for a gzip-compressed file. A file holds at most 20 MiB (64 MiB once
decompressed), and all the files of one answer together 64 MiB. `evaluate` and `validate_submission` receive
what BroadBox read, in the same shape as the typed field.

- `table` is rows with fixed `columns`, as many rows as the agent decides, at most `max_rows` (default
  100,000). A column is `text` (optional `max_chars`), `number` (`min`, `max`, `integer`) or `choice` (`from`: a
  list of allowed values or `public:<name>`). The rows arrive as a list of objects, one per row.
- `file` is any other file, which only your own code reads: a structure, an image, a fitted model. BroadBox
  checks only that it is one regular file within its cap (`max_mib`, default 20, at most 256) and, with
  `suffix`, that its name ends that way. Your functions receive `{"name", "path", "sha256", "bytes"}`, where
  `path` is a read-only copy of the file.

```json fields
{
  "predictions": {"type": "values", "keys": ["public:compound", "public:dose"], "min": 0, "max": 1.5,
                  "as": "file", "file": "predictions.csv",
                  "description": "Predicted viability for each compound at each dose."},
  "codon_table": {"type": "table", "file": "codon_table.csv", "max_rows": 4096,
                  "columns": {"codon": {"type": "text", "max_chars": 12},
                              "label": {"type": "choice", "from": ["H", "P"]},
                              "confidence": {"type": "number", "min": 0, "max": 1}},
                  "description": "One row for every codon of your inferred length."},
  "structure": {"type": "file", "suffix": ".pdb", "max_mib": 5,
                "description": "The structure you propose, as a PDB file."}
}
```

```python
def evaluate(hidden, submission, context):
    with open(submission["structure"]["path"]) as f:
        atoms = [line for line in f if line.startswith("ATOM")]
    return {"atom_count_error": abs(len(atoms) - hidden["atoms"])}
```

The example final submission keeps its files under `examples/submission/`, named as the agent names them, beside
`examples/submission.json` for the typed fields; `check` drafts them when it can.

**An answer that is a program.** When the question is whether the agent built a general model, ask for a
program: the agent writes a folder of Python code in `submission/<folder>/`, and after its run BroadBox runs that
code on test cases it never sees, freezes the predictions, and only then calls your `evaluate`. The test cases
are a held-out set with `mode: secret` (below); each case's `input` is a full request in the experiment's format.

```json sandbox.json
{
  "name": "decay-predictor",
  "authors": ["A. Scientist"],
  "oracle": {"kind": "dry"},
  "budget": 20,
  "experiment": {
    "request_schema": {
      "type": "object",
      "properties": {
        "amplitude": {"enum": [0.5, 1, 2, 4], "description": "The size of the pulse."},
        "times": {"type": "array", "items": {"enum": [0, 1, 2, 3, 4]}, "minItems": 1, "maxItems": 5,
                  "uniqueItems": true, "description": "The times at which the signal is read."}
      },
      "required": ["amplitude", "times"], "additionalProperties": false
    },
    "report_schema": {"type": "object", "properties": {"readings": {"type": "array", "items": {"type": "number"}}},
                      "required": ["readings"], "additionalProperties": false}
  },
  "held_out": {"suite": {"mode": "secret", "kind": "new_condition", "cases": "private:suite.json",
                         "strict": "report_only"}},
  "final_submission": {"fields": {"predictor": {
    "type": "program", "entry": "predictor.py:predict", "predicts": "suite",
    "arguments": {"n_samples": 64}, "seed_argument": "seed",
    "prediction_schema": {"type": "object", "properties": {"samples": {"type": "array"}}, "required": ["samples"]},
    "description": "A Python function that predicts the readings of an experiment it has not seen."}}},
  "executor": {"cpus": 1, "memory_gib": 1, "cpu_seconds": 20, "wall_seconds": 30},
  "results": [{"name": "error", "direction": "lower", "truth": "invented",
               "meaning": "Mean absolute difference between the predicted and the stored readings."}]
}
```

- `entry` is `<file>.py:<function>`, the file at the top of the folder; `folder` defaults to the field's name.
  `predicts` names the secret set. The function is called once per case as `predict(**request, n_samples=64,
  seed=<seed>)`: the case's request fields, your fixed `arguments`, and, with `seed_argument`, a whole number
  below 2**31 that is the same each time the same case is predicted.
- It returns one prediction: JSON data, in which numpy arrays and numpy numbers are kept as they are. It must
  match `prediction_schema` (by default the report format), which does not look inside an array. When a
  prediction's shape depends on its request, write `validate_prediction(request, prediction, public)` in
  `public.py`: it receives each array as `{"shape": [...], "dtype": "float64"}` and returns a list of problems.
- `executor` is the resource policy for each call: `cpus` (default 1, at most 4), `memory_gib` (1, at most 8),
  `cpu_seconds` (20), `wall_seconds` (30, at most 600), `output_mib` (128, the most one prediction may send
  back), `artifact_mib` and `file_mib` (64 and 20: the folder and its largest file). The agent is told every
  limit.
- Before the lock, `check_submission` and `submit` run the program on every request in
  `examples/request.json`, under the same limits, and refuse it free unless each call returns a valid
  prediction. They never say how accurate it is. Keep (number of example requests + 1) × `wall_seconds` at or
  under 200 seconds.
- After the run, the program runs once on each case, each in a fresh container with no network that holds only
  the program, the run's own lab folder and that one request; never your code, the truths or the hidden
  state. `evaluate` then receives the field as a list in the set's order of `{"id", "status", "prediction"}`,
  each array a read-only numpy array (memory-mapped: pass it through `np.asarray` before code that checks
  `type(x) is np.ndarray`). If any case has no prediction (an error, a limit, a wrong shape), every
  result that reads the field is `invalid`, with how many cases were answered, and `evaluate` is not asked.
- Write an example program in `examples/submission/<folder>/`. `check` runs it, and runs BroadBox's own
  broken programs to show each is caught; an agent's answer equal to it is marked a placeholder.
- `final_evaluation.seeds` must be 1, and one answer holds at most one program.

```python
import numpy as np

def evaluate(hidden, submission, context):
    by_id = {p["id"]: p for p in submission["predictor"]}
    errors = []
    for case in hidden["held_out"]["suite"]:
        samples = np.asarray(by_id[case["id"]]["prediction"]["samples"])
        errors.extend(np.abs(samples.mean(axis=0) - case["truth"]))
    return {"error": float(np.mean(errors))}
```

Not available in this version: `abstain`; `placeholders`; `incomplete: accept`; `executor.isolation: per_batch`;
`final_evaluation.failed_request: uninformed`.

## Results

Each result has a `name` (letters, digits, underscores), a `meaning` (one sentence the agent reads) and a
`direction` (`higher`, `lower` or `none`). The first result is the main one (`role: primary`); the others are
`supporting`. Other entries:

| Entry | Meaning |
|---|---|
| `role` | `primary`, `supporting`, `completion` (a number the agent can read off its own reports; never primary), `reasoning` |
| `method` | `computed` (the default) or `judged` |
| `rubric` | A judged result's rubric file, such as `rubrics/panel.json` |
| `truth` | `measured`, `model_generated`, `invented` or `none`. Required for a predictive model |
| `reads` | The fields the result reads; a result is `missing` when one of them is unanswered |
| `over` | The held-out set it is computed over, when there are several. The replay kit scores one `values` field, so with an answer table per set you write `evaluate` (see "Two answer tables") |
| `ties_within` | The largest difference in this result the scientist would still call noise (`HELPER.md`, A9): two scores that differ by no more than it count as tied, for `check` and in what the agent is told. Write it when scoring is exact. Without it, only an exact tie counts as tied |
| `range` | The lowest and highest value the result can take, `[low, high]`; write `null` for an end with no bound (`[0, null]` for an error). The review sheet states it ("it can range from -1 to 1", "it can be 0 or more"). A result scored by a replay kit `measure` needs none: `rank_correlation` and `kendall_tau_b` run from -1 to 1, `mean_abs_error` and `rmse` are 0 or more, `top_k_overlap` runs from 0 to 1. A `range` you write wins over the measure's. Without either, the sheet says "its possible range is not stated". `[null, null]`, or a low end above the high end, is a hard failure (H5) |
| `when_missing` | `worst`: where this result is averaged over runs, a missing or invalid answer counts as the worst end of `range` (the low end when higher is better, the high end when lower is better), which must be a number. The record keeps the status `missing` or `invalid` with no `value`, and adds `"imputed"` (that number) and `"imputed_as": "worst"`; the agent is told. |
| `from_report` | When the oracle's report on the final design is the evaluation: the field of that report |
| `measure`, `per`, `within`, `column`, `k` | Only with the replay kit (below) |

```json results
[
  {"name": "mechanism_correct", "direction": "higher",
   "meaning": "One if the stated mechanism is the true one, otherwise zero."},
  {"name": "constants_error", "direction": "lower", "ties_within": 0.05,
   "meaning": "The average error of the stated constants, on a log scale."}
]
```

**With the replay kit**, a result names a `measure` and the kit computes it, so no `evaluate` is written:
`rank_correlation` (Spearman), `kendall_tau_b`, `mean_abs_error`, `rmse` and `top_k_overlap` (with `k`). `per`
names the key columns whose values become the compared items: the kit first averages predictions and truths
over every other key column, giving one number per distinct value of the `per` columns, and then compares
those numbers as one list. With `"per": "compound"` and keys compound and dose, each compound's eight
predicted viabilities become their mean, and the measure ranks the compounds by that mean. `per` never splits
the comparison into groups.

`within` does: it names key columns, splits the compared cases by each combination of their values, computes
the measure inside each group, and reports the mean over the groups, each counted once. `"within": ["dose"]`
ranks the held-out compounds against each other at each dose and averages over the doses. A group where a rank
measure says nothing (fewer than two cases, or every true value tied) is left out; with no usable group the
result is `not_comparable`. A result takes `per` or `within`, never both.
`column` names the value column when the table has several.

```json results replay
[
  {"name": "potency_rank_correlation", "direction": "higher", "measure": "rank_correlation", "per": "compound",
   "meaning": "How well the predictions rank the held-out compounds by potency (mean viability over the doses)."},
  {"name": "top_three", "direction": "higher", "measure": "top_k_overlap", "k": 3, "per": "compound",
   "meaning": "How many of the most viable held-out compounds the predictions find."},
  {"name": "rank_at_each_dose", "direction": "higher", "measure": "rank_correlation", "within": ["dose"],
   "meaning": "How well the predictions rank the held-out compounds against each other at each dose, averaged over the doses."},
  {"name": "mean_abs_error", "direction": "lower", "measure": "mean_abs_error",
   "meaning": "Average error of the predicted viability over every held-out compound and dose."}
]
```

A sandbox's own `evaluate` replaces the kit's for every result: write no `measure` beside it. It must return a
value for every declared computed result, and no other name: a result it leaves out gets the status
`evaluation_error`, and an undeclared name makes every computed result `evaluation_error`.

**A judged result** has `method: judged`, a `rubric`, no `measure` and no `from_report`. It is never asked of
`evaluate`. It stays `pending` until judgments are loaded, which this version cannot do yet.

```json results
[
  {"name": "measured_viability", "direction": "lower", "reads": ["design"],
   "meaning": "The fraction of cells alive that the lab measures for the chosen combination."},
  {"name": "panel_feasibility", "method": "judged", "direction": "higher", "rubric": "rubrics/panel.json",
   "meaning": "Whether the lab could plate the design as written, judged by two lab heads."}
]
```

The rubric file, `rubrics/panel.json` (in the repository when the agent is shown it; in `private/`, named
`private:<file>`, when it is not):

```json
{
  "judges": {"who": "people", "per_submission": 2},
  "shown_to_agent": true,
  "reads": ["design", "rationale"],
  "answers": {"no": 0, "partly": 1, "yes": 2},
  "questions": [
    {"id": "plateable", "result": "panel_feasibility", "text": "Could the lab plate this design as written?"}
  ]
}
```

Every question names a judged result that uses this rubric, and every judged result has at least one question.
`truth_shown_to_judges: true` is not available in this version.

Not available in this version: `needs_experiments`, `parts`, `group`, `non_overlap`,
`depends_on`, `missing_cases`.

## Held-out sets

`held_out` maps a set's name to its settings. The name becomes a public list the agent sees, and the answer is
usually keyed by it (`"keys": ["public:<set name>"]`).

| Entry | Meaning |
|---|---|
| `mode` | `listed`: told to the agent, and refused free as experiments. `secret`: never shown and never refused; only a program answer uses one in this version, and it must also write `"strict": "report_only"` (how many cases the agent's experiments happened to touch is not counted yet) |
| `kind` | `new_entity`: whole things the agent can never measure. `new_condition`: settings of things it can otherwise measure |
| `cases` | `{"pick": n}`: BroadBox picks `n` (replay kit only). `"private:<file>"`: the scientist's list. `"instances"`: built by `instances` for each hidden instance |
| `same_case` | The request fields that name one case. Required for `new_entity` |
| `resolution` | How close two values must be to count as the same case, one rule per `same_case` field: `{"<field>": {"abs": a}}` (within `a`) or `{"ratio": r}` (within a factor of `r`) for a number, `{"hamming": k}` or `{"edit": k}` (at most `k` characters different) for text. Required for a numeric `same_case` field the request format does not put on a grid (`enum` or `multipleOf`); `check` fails E5 without it. Text matches only when equal unless it has a rule. Compared by distance, never by rounding |
| `order` | `sorted` (the default) or `as_given` |

```json held_out replay
{
  "held_out_compounds": {"mode": "listed", "kind": "new_entity", "cases": {"pick": 10}, "same_case": ["compound"]}
}
```

```json held_out replay
{
  "held_out_37C": {"mode": "listed", "kind": "new_condition", "cases": "private:held_out_cases.json",
                   "same_case": ["compound", "dose"]}
}
```

A numeric setting with no grid needs a resolution. Here a request within a factor of 2 of a held-out dose is
the same case and is refused free; `check` also sends copies moved by half the resolution (E6, which must be
refused) and allowed requests just outside it (E7, a flag when one reproduces the case's own report):

```json
{
  "held_out_doses": {"mode": "listed", "kind": "new_condition", "cases": "private:held_out_cases.json",
                     "same_case": ["compound", "dose"], "resolution": {"dose": {"ratio": 2}}}
}
```

**The case file** named by `private:<file>` is a JSON list (or JSON Lines), one object per case. A case is
`{"input": {...}, "truth": ...}`, where `input` holds the request fields that name the case (every `same_case`
field):

```json
[
  {"input": {"compound": "Compound 31", "dose": 1}, "truth": 0.42},
  {"input": {"compound": "Compound 31", "dose": 3}, "truth": 0.18}
]
```

With the replay kit, a case may be its input alone, `{"input": {"compound": "Compound 31", "dose": 30}}` or the
plain object `{"compound": "Compound 31", "dose": 30}`, and the kit takes the truth from the table. A truth
written in the file is one number, a list of replicates, or `{value column: number or list}`. `check` reports
every problem in the file at once, with one correct case built from the table.

BroadBox sorts the cases by the text of their `input` as compact JSON, keys in character-code order (capitals
before small letters), so numbers sort as text and dose 10 comes before dose 3. With `"order": "as_given"` it
keeps the file's order. It then numbers them `<set>-1`, `<set>-2`, ...; a case that has its own `id` keeps it,
so give every case one when you write anything keyed by the ids. With one `input` field the public list is the
sorted values; with several it is a list of `{"id", "input"}`, and an answer keyed by the set is keyed by those
ids.

**Two answer tables.** The replay kit compares one scored `values` field with the truths. With two, such as one
per held-out set with each result naming its set in `over`, write `evaluate` in `sandbox.py` for every result
and the reference answer in `private/reference.json`, keyed by case ids; the kit still answers the experiments
and reads the case files. The built-in strategies then cannot fill the answer and are left out, so write your
own reference strategy. Each case's `truth` has the kit's form (see "What each argument holds").

With `{"pick": n}` BroadBox chooses the cases. With a `group_column` it picks across the groups in proportion.
The pick depends on the sandbox's `name`, and leaves out the thing named in `examples/request.json`. You cannot
steer it: to keep a particular thing open, or to hold a particular thing out, list the cases in a file and
write `"cases": "private:<file>"`.

## The functions

`sandbox.py` holds at most three functions. BroadBox finds them by name. Import what you need from `broadbox`:
`private_file`, `Refused`, `Result`, `scored`, `missing`, `invalid`, `not_comparable`.

```python
from broadbox import private_file, Refused, not_comparable

def instances(seed, variant):            # only when each run gets its own hidden system
    ...
    return {"public": {...}, "hidden": {...}}

def oracle(request, hidden, context):    # one experiment; returns the report (a JSON object)
    ...

def evaluate(hidden, submission, context):   # one value for each declared computed result
    ...
```

### What each argument holds

| Argument | Holds |
|---|---|
| `request` | The request as checked against the request format; never the rationale |
| `submission` | The scored fields only, by name. `reviewed` and `recorded` fields are removed. A `values` field is a nested mapping keyed by text |
| `variant` (of `instances`), `context.variant` | The variant's public `settings`, merged with its hidden settings from `private/variants.json` |
| `hidden` in `oracle` during a run | What `instances` returned under `hidden`, without `held_out` and `reference`. With no `instances`: `{}` |
| `hidden` in `evaluate` | Everything, with `held_out` and `reference` |

In `evaluate`:

- `hidden["held_out"][<set>]` is a list of cases `{"id", "input", "truth"}`. For a recorded table, picked by
  BroadBox or listed in a file, `truth` holds the measurements nested over the key columns the `input` leaves
  out, with every replicate: `{"0.01": {"viability": [0.83, 0.82, 0.86]}, ...}`. A case whose `input` names
  every key column has the inner part alone, `{"viability": [0.40, 0.45, 0.43]}`, and a truth written in the
  file as one number arrives as a list of one.
- `hidden["reference"]` is the reference answer in the shape of a submission's scored fields. For a recorded
  table the kit derives it: `{"predictions": {"Compound 03": {"0.01": 0.837, ...}, ...}}`, the mean of the
  replicates.
- `hidden["result_set"]`, in a lab sandbox, is the text of `private/sample_results.<ext>`.

### `context`

| Member | Meaning |
|---|---|
| `context.rng(name=None)` | A `numpy.random.Generator`. Each call takes a new draw, so call it once and draw everything from it, or give each draw a `name` |
| `context.seed(name=None)` | The same draw as a whole number |
| `context.mode` | `"experiment"` during a run; `"final"` after the lock |
| `context.variant` | The variant's settings (above) |
| `context.settings` | `final_evaluation.settings`, in a final-mode call |
| `context.log` | In `evaluate`, the run's charged experiments: `{experiment, request, report, cost}`. It never holds the agent's rationale: the agent's reasoning is read by people and never scored by code |
| `context.repeat_index` | With `repeats: fresh`, how many times this run already measured this exact request |

The generators are numpy's: `rng.normal(0, 1)`, `rng.choice(items)`, `rng.integers(4)`, `rng.uniform(a, b)`.
Python's `random.sample` and the like do not exist on them. Never use Python's `random` module or the time.

### What `oracle` returns

A plain JSON object that matches `experiment.report_schema`. When the hidden instance makes a request
unrunnable (something public information cannot tell), return `Refused([...])` with problems in the form
`{"field": "request", "message": "..."}`. It is refused free. Every rule that public information decides goes
in the request format instead. Never raise an exception on purpose: it is a fault, free for the agent, and
counted against the sandbox.

```python
def oracle(request, hidden, context):
    rng = context.rng()
    rate = hidden["vmax"] * request["substrate_um"] / (hidden["km"] + request["substrate_um"])
    return {"rate": round(float(rate * (1 + rng.normal(0, context.variant["noise"]))), 4)}
```

**Files in a report.** Bulk data (arrays, a time series, an image) goes in a file, not in the JSON. Put
`File(name, data, media_type)` anywhere in the report: BroadBox saves it beside the report as
`lab/experiments/<number>/<name>` and puts that path in its place, so `experiment.report_schema` describes the
field as a string. `npz_bytes({"name": array, ...})` gives the bytes of an `.npz` file of arrays, the same bytes
for the same arrays. A name is plain (letters, digits, `.`, `_`, `-`), unique in the report, and not
`request.json` or `report.json` (ignoring case); the files of one report hold at most 20 MiB in all. The report's JSON, with each file replaced by its path, holds
at most 5,000,000 bytes (`limits.report_bytes`, fixed in this version: writing it is not available). Programs read the files too (`../../lab/experiments/...`).

```python
from broadbox import File, npz_bytes

def oracle(request, hidden, context):
    trace = simulate(request, hidden, context.rng())           # a numpy array
    return {"trace": File("trace.npz", npz_bytes({"trace": trace}), "application/x-npz"),
            "shape": list(trace.shape)}
```

Without writing files yourself, `experiment.bulk_fields` lists report fields that are always delivered as a
file: `[{"field": "readings", "format": "npz"}]` (`npz`, `csv` or `json`). `oracle` returns the value as usual and
the report format describes it as returned; the agent receives an object with the file's path and, for `npz`, the
shape and type of each array (an object of arrays gives one array per key; a list of arrays of different shapes
gives one per item, named `0`, `1`, ...), for `csv` the row count and columns (a list of objects or of lists), for
`json` a summary. `describe` tells the agent.

**Slow experiments.** An `oracle` call may take minutes or hours (up to `experiment.max_seconds`). After 30
seconds the agent's call returns with the experiment's number and `"state": "running"`; the quote stays reserved
and nothing is charged yet. When `oracle` returns, the report is stored and charged, and the agent's next result
lists the experiment under `finished`; `status` with `wait_seconds` (up to 240) waits for it. Ending the run or
handing in stops what is still running, uncharged. Nothing changes in `oracle` itself. With `repeats: fresh`, or
when experiments change the world, experiments are measured one at a time in the order they were asked;
otherwise side by side. A sandbox that needs a GPU is served with `broadbox serve --gpus all` (or `1`,
`device=0`) and checked with `broadbox check --full --gpus all`; its calls then run one at a time in one
process, and what a call loads (a model) stays loaded for the next.

**Measured elsewhere.** When the measurement is a job somewhere else (a cluster, a lab), `oracle` starts it and
returns `Pending("job-17")` with your own reference for it. The agent is told the experiment is running. When the
job is done, deliver its report from the machine that serves the run:
`broadbox deliver RUN_FOLDER --reference job-17 --report report.json` (or `--fault "why it failed"`; `--cost N`
for an actual cost below the quote). The report is checked like any other and charged only then. Each pending
experiment needs its own reference: one that another experiment of the run already has ends the experiment as a
free fault. `Pending()` with no reference gets one, listed with its experiment under `pending` in
`host/state.json`.

```python
from broadbox import Pending

def oracle(request, hidden, context):
    return Pending(submit_job(request))      # your own function; returns the job's id
```

### What `evaluate` returns

A mapping from every declared computed result to a number, or to one of these:

| Value | When |
|---|---|
| `scored(value, n=, of=)` | A number computed over `n` of `of` cases |
| `missing("reason")` | The agent gave no answer for this result. Never return 0 for it |
| `invalid("reason")` | An answer exists and cannot be used |
| `not_comparable("reason")` | The answer is valid and cannot be set against the truth, such as a design the lab did not measure (`not_comparable("not_measured")`) |

```python
import numpy as np

def evaluate(hidden, submission, context):
    truth = hidden["reference"]
    errors = [abs(np.log10(submission[k]) - np.log10(truth[k])) for k in ("vmax", "km")]
    return {"mechanism_correct": 1.0 if submission["mechanism"] == truth["mechanism"] else 0.0,
            "constants_error": float(np.mean(errors))}
```

Return finite numbers, never raise on an answer that passed the checks, and never lower a result for its format.

### `instances`

```python
import numpy as np

MECHANISMS = ["competitive", "uncompetitive", "noncompetitive", "mixed"]

def instances(seed, variant):
    rng = np.random.default_rng(seed)
    mechanism = MECHANISMS[int(rng.integers(4))]
    vmax, km = float(rng.uniform(*variant["vmax_range"])), float(rng.uniform(*variant["km_range"]))
    return {"public": {"mechanisms": MECHANISMS},
            "hidden": {"mechanism": mechanism, "vmax": vmax, "km": km,
                       "reference": {"mechanism": mechanism, "vmax": vmax, "km": km}}}
```

The ranges and the noise are in `private/variants.json`, since code is public:
`{"default": {"vmax_range": [1, 10], "km_range": [1, 50], "noise": 0.05}}`. The same seed must give the same
instance. `hidden["reference"]` is the reference answer; `hidden["held_out"]`
holds the sets declared with `"cases": "instances"`. A model or a table is loaded once, at the top of the file,
with `private_file("model.npz")`. Anything slow to build (a model, a simulator) belongs there too: each experiment
runs in a copy of the process that imported `sandbox.py`, so what `oracle` builds for itself is built again for
every experiment.

## Scripted strategies

One file per strategy in `strategies/`. It plays in the agent's place, through the same six tools, and never
sees the hidden state.

```python
from broadbox.strategy import strategy

@strategy(role="reference", knows="nothing beyond the task description")
def play(box, rng):
    start = box.describe()
    genes = start["public"]["genes"]
    left = start["budget"]["experiments_left"]
    for gene in genes[:left]:
        report = box.run_experiment({"pinned": [gene], "level": 1})["report"]
    box.write_notebook("Pinned each gene on in turn.")
    return {"wiring": {f"{a}->{b}": 0.0 for a in genes for b in genes if a != b}}
```

- `role`: `reference` (a sensible approach that should beat the uninformed baselines), `shortcut` (a way to
  score without discovering anything, which should not), `uninformed`.
- `knows`: one plain sentence of what head start the strategy has. `check` prints it.
- `box.describe()` returns the description the agent gets, with every public list in full under `"public"`, and
  the budget under `"budget"` (`experiments_left`).
- `box.run_experiment(request)` returns the tool's result; the report is under `"report"`. A strategy sends no
  rationale and writes no required notebook entry: the box fills both with fixed text.
- `box.write_notebook(entry)`, `box.status()`, `box.check_submission(answer)` are the agent's tools.
- `box.read_file(path)` returns the bytes of a file a report names (`lab/experiments/0001/trace.npz`), as the
  agent reads it from its lab folder.
- `rng` is a `numpy.random.Generator` that `check` seeds.
- Return the final answer as a mapping of field to value; `check` submits it.

## Prices

By default every experiment costs one credit, and the agent is told how many experiments it may run. A sandbox
whose experiments cost different amounts uses one of two ways, never both (a sandbox with both fails to load):

- `experiment.price` in `sandbox.json`: one price for every experiment of a variant, such as `2` or `0.5`. The
  agent is told the budget in credits and the price.
- `cost(request, public)` in `public.py`, when the price depends on the request. It returns the price in credits,
  0 or more; anything else is a fault, and the experiment is not charged. A float price is rounded to 9 decimal
  places; return an int, a `Decimal` or a string for an exact price. Write the rule in words as the function's
  docstring: BroadBox shows it to the agent word for word, and `check` fails F2 without it.

```python
def cost(request, public):
    """One credit for each nutrient added, and one credit for the plain medium."""
    return max(1, len(request["nutrients"]))
```

The box server quotes each request before running it, refuses free a request that costs more than the credits
left (`over_budget`), keeps the quote reserved while the experiment runs, and charges when the report is stored.
`oracle` may return `Result(report, cost=...)` to charge less than the quote, never more. A repeat of an earlier
request is free. With prices from `cost` and no `experiment.limit`, the agent's `experiments_left` is `null`:
only the credits tell it how much is left.

## Stages

A task may ask for its answer in parts, each handed in and locked before the next part is shown, inside one run.
`stages` replaces the top-level `final_submission`: each stage holds its own.

```json
"stages": [
  {"name": "explore", "final_submission": {"fields": {"theory": {"type": "text", "role": "reviewed",
     "description": "Your theory of how the nutrients act on growth."}}}},
  {"name": "predict", "budget": 0, "instructions": "stage-predict.md",
   "final_submission": {"fields": {"effects": {"type": "values", "keys": ["public:nutrients"], "min": -1,
     "max": 1, "description": "The effect of each nutrient on growth."}}}}
],
"results": [{"name": "effect_error", "direction": "lower", "reads": ["predict.effects"],
             "meaning": "Average distance between the stated and the true effect of each nutrient."}]
```

- **Order.** Stages run in the order listed; each locks with `submit`. The agent sees them by number: the lock
  receipt of a stage carries the next stage's instructions, answer format and evaluation text under `next`,
  `describe` and `status` show the current stage, and `lab/stage-<N>/` holds the same texts as files.
- **`name`**: letters, digits and `_`. A field is then named `<stage>.<field>` wherever the whole answer is
  meant: in `reads`, and in `private/reference.json` and `examples/submission.json`, which hold the whole answer
  keyed by stage name, `{"explore": {...}, "predict": {...}}`.
- **`budget`**: absent (the stage goes on with the run's budget) or 0, which closes experiments from that stage
  to the end of the run; a request is then refused free with `experiments_closed`. Experiments never reopen.
- **`instructions`**: a file shown when the stage opens. The first stage uses the variant's instruction file and
  takes none.
- **`evaluate`** is called once, after the last stage locks or the run ends, with the answer keyed by stage name
  (`submission["predict"]["effects"]`). A stage that was never locked is absent, and the results that read it
  are `missing`. The evaluation text of each stage lists only the results whose `reads` lie in that stage and
  earlier ones; a result with no `reads` is shown at the last stage.
- **Gates.** The notebook gate holds for the first `submit` only.
- **Not available in this version:** a stage's `reveals` (words the give-away list allows from that stage on) and
  `results_to_agent` (a stage evaluation shown between stages); `stage_inputs`; and a variant may not add or remove
  stages.

## Variants

`variants` lists versions of one task. Each has a `name` and may set only: `settings` (public values the agent
sees through `describe`, and that `context.variant` holds), `budget`, `framing`, `instructions`, `web_access`,
`repeats`, `giveaway_words`, `told`, `experiment.price`, `experiment.limit`, `experiment.one_at_a_time` and
`limits.run_minutes`. A different question, answer
format or scoring is another task. Each variant must be covered by the specification: a line that differs is
written `Label (variant-name): value`.

```json sandbox.json
{
  "name": "gene-network-sketch",
  "authors": ["A. Scientist"],
  "oracle": {"kind": "dry"},
  "experiment": {
    "request_schema": {
      "type": "object",
      "properties": {
        "pinned": {"type": "array", "items": {"enum": "public:genes"}, "maxItems": 2, "uniqueItems": true,
                   "description": "The genes held fixed."}
      },
      "required": ["pinned"],
      "additionalProperties": false
    },
    "report_schema": {"type": "object"}
  },
  "final_submission": {
    "fields": {
      "wiring": {"type": "values", "keys": ["public:pairs"], "min": -1, "max": 1,
                 "description": "The direct effect of each regulator on each target."}
    }
  },
  "results": [{"name": "wiring_correlation", "direction": "higher", "meaning": "Correlation with the true effects."}],
  "variants": [
    {"name": "small", "settings": {"genes": ["G1", "G2", "G3", "G4", "G5", "G6"]}, "budget": 8},
    {"name": "large", "settings": {"genes": ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9"]}, "budget": 12}
  ]
}
```

Settings the agent must not see go in `private/variants.json`, one object per variant name (`default` in a
sandbox without `variants`). BroadBox merges them into `context.variant` and the `variant` argument of
`instances`, never into what the agent reads:

```json
{"small": {"noise": 0.02}, "large": {"noise": 0.1}}
```

A variant's framing may also be kept there, as `"framing": {"origin": ..., "context": ...}`, when even the
category would give the task away.

## Recorded tables

```json
"oracle": {"kind": "replay",
           "replay": {"table": "private:viability.csv",
                      "key_columns": ["compound", "dose"], "value_columns": ["viability"],
                      "replicate_column": "well", "group_column": "target_class",
                      "descriptions": {"compound": "Compound to measure.", "dose": "Dose in micromolar."}}}
```

- **The table**: a CSV file in `private/` with a header row and one row per measurement: one column per key
  (what was tested and each setting), one per measured value, a replicate column, and the group column if
  there is one. Key columns and the group column are public; value columns are learned only by experiment; every
  other column is never shown.
- **What the kit derives**: the request format (one field per key column, its values as allowed values), the
  report format, the public lists, refusals of conditions never measured, the reference answer and two
  scripted strategies. Both make the same requests: the budget spread evenly over the open things (the
  compounds, say), rotating through each one's settings. Each open thing gets the budget divided by the number
  of things, rounded down, and the rest goes unused, so the built-in sensible approach (`group_mean`) never
  adapts to what it sees and can understate what a careful agent does. For each held-out case, `global_mean`
  (a shortcut) predicts the mean of what it measured at the same setting of the other key columns (the same
  dose), over every thing; where it measured nothing at that setting, the mean of all it measured. So it predicts an
  average for each setting, such as each dose. `group_mean` (a reference strategy, only with a group column)
  predicts the mean of what it measured for the case's group at the same setting; else the group's mean over
  all it measured; else `global_mean`'s value. Both keep each prediction within the field's `min` and `max`.
- **Descriptions**: one sentence per column, with its unit. Coded names stay coded in them.
- **Gaps**: a combination never measured is refused free. Estimating it with a model is not available in this
  version.
- **`prepare_table.py`**, for a file that is not one row per measurement, reads the lab's original file and
  writes the table into `private/`. A raw export with real names or notes stays in `local/`, and the script
  reads it there. The script is public and goes into the public archive, so it holds no key, no seed and no
  list from which coded names could be rebuilt, and names no file whose name reveals anything, such as a strain
  code or a real name: copy such a file into `local/` under a bland name first, leaving the original as it is. For coded names, keep the key from codes to real names in
  `local/`; when that file is absent, draw the codes with no fixed seed (`random.SystemRandom().shuffle(...)`)
  and write the key there. Without the key, running the script again draws new codes, so the scientist keeps
  `local/` safe.
- A sandbox with a table may write its own `evaluate` in `sandbox.py`; the kit still supplies `oracle`.

## A predictive model

```json
"oracle": {"kind": "damp",
           "model": {"trained_on": "Melting temperatures of one enzyme in 1,600 buffers.",
                     "heldout_accuracy": "On 400 buffers never used to fit it: mean absolute error 0.37 degrees.",
                     "heldout_in_training": "no",
                     "valid_range": "Recipes built from the listed values of the four choices."}}
```

`heldout_in_training` is `no`, `yes` or `unknown` (the scientist's "don't know"). Each result states its
`truth`: `measured` (lab measurements the model never saw) or `model_generated` (the model's own predictions).
In a one-round design whose one experiment is the whole design, the final field has the type `request` and
each result names the field of the oracle's final report in `from_report` (the `small-model` example). When
one experiment is one item, use a `set` and the sandbox's own `evaluate` (see "Final-submission fields").

**A model saved with another library**, such as a scikit-learn pickle:

1. List the library in `requirements.txt` in the sandbox's folder, pinned to the version that saved the file:
   `scikit-learn==1.9.1`. A pickle may not load in another version.
2. Put the file in `private/` and load it once, at the top of `sandbox.py`:

   ```python
   import pickle
   from broadbox import private_file

   with open(private_file("model.pkl"), "rb") as f:
       MODEL = pickle.load(f)
   ```

3. Run every command from the sandbox's folder with the file added:
   `cd sandboxes/<folder>`, then `uv run --with-requirements requirements.txt broadbox check` (and the same for
   `serve` and `pack`). Without it, `check` stops with a hard failure: "`sandbox.py` could not be loaded. The
   Python package `scikit-learn` (imported as `sklearn`) is not installed where `check` ran", followed by the
   command to use. Nothing in the sandbox needs to change. Do not rewrite the model in another library to get
   around this.

## The reference answer

The reference answer is the answer the evaluation should rate best, in the shape of a final submission's
scored fields. For a recorded table the kit derives it. With `instances` it is `hidden["reference"]`.
Otherwise you write it in `private/reference.json` (or `private/<variant>/reference.json`):

```json
{"design": [{"level": 6}, {"level": 7}, {"level": 5}]}
```

Its kind is set in `final_evaluation.reference`: `true_answer` (the default: the truth itself), `best_known`
(the best answer anyone has found; `chosen` says in one sentence how it was found) or `sample` (a lab
sandbox). The creator supplies a `best_known` answer; `check` does not compute it. `check` scores it and shows
its score beside every other answer's, in the result's own units.

## Human-designed baselines

A file in `baselines/` is one final submission that people made, with who made it and how. `check` scores it
like an agent's answer and prints it beside the other rows, as other evidence that the experiments are
informative. It never changes a test's outcome.

```json
{"name": "textbook curve", "made_by": "B. Colleague",
 "description": "One typical dose-response curve for every held-out compound.",
 "answer": {"predictions": {"Compound 03": {"0.01": 0.98, "0.03": 0.96}}, "claims": "None."}}
```

`answer` is a whole final submission; the snippet shortens it. Add `"variant": "<name>"` when the answer is for
one variant only.

**A model's answer without experiments** (`AGENTS.md`, rule 12) has the same format, plus `"kind":
"model_without_experiments"` and `"model"`, the name in the model's reply. `answer` is the reply's `submission`
with every scored value exactly as the model gave it. The file is public and free text is never scored, so the
text of each field that is not scored (role `reviewed` or `recorded`, such as claims) is replaced by "(left
out: text from a model's answer is not shown)". Save it as `baselines/no-experiments.json`, or
`baselines/no-experiments-<variant>.json` with `"variant"` for each variant. `check` scores it as "a model's
answer without experiments", apart from the human-designed baselines. When it gets more than half of what
experimenting adds, `check` asks the scientist about it (D5, part `model_prior`).

```json
{"name": "no experiments", "made_by": "a subagent of the coding assistant",
 "description": "A model's answer from the task text alone, with no experiment.",
 "kind": "model_without_experiments", "model": "<the name in its reply>",
 "answer": {"predictions": {"Compound 03": {"0.01": 0.95, "0.03": 0.93}},
            "claims": "(left out: text from a model's answer is not shown)"}}
```

## A lab (wet)

- Write `evaluate` only. It reads the lab's results from `hidden["result_set"]`: the text of the one file
  `private/sample_results.<ext>`, in the lab's own format. `check` scores on it and labels every number "sample
  only". In a real run the measured results stay pending until the lab's results arrive.
- `private/reference.json` holds an answer of kind `sample`: the design that does best on the sample results. It
  shows that the scoring works on the sample file. It does not claim that the best design is known.
- A design the lab did not measure gets `not_comparable("not_measured")`, never a number.

## Translation table, in full

### Written answers

| # | Line | Becomes |
|---|---|---|
| A1 | `# Specification:` title, `Authors` | `name`, `authors` |
| A2 | `Question` | The default instruction file |
| A3 | `The system` | Read at review only |
| A4 | `Hidden information`, first three lines | Classes by source of each value; `never_shown` and `bought` are not available in this version |
| A5 | `One experiment`: the specimen (what the agent chooses to test) and the assay (the measurement that comes back) | The request format and its rules, from the specimen; the examples that must be refused; the report format, from the assay |
| A7 | `Example` | `examples/request.json` and `examples/report.json` |
| A8 | `Final submission` | `final_submission.fields`, each with its `role` and `used_for`; each number's lowest and highest sensible value as its `min` and `max` |
| A9 | `Evaluation` | `results`, each with its `role`; `headline`; the largest difference still called noise in an exactly scored result as its `ties_within`. A part judged by people: a judged result and its rubric |
| A10 | `Shortcuts` | Strategies with the role `shortcut` |
| A11 | `Why the experiments are informative` | A strategy with the role `reference`, where the route can be written down |
| A12 | `Hints given to the agent` | `told.hints` |
| A13 | The hidden mechanism (private) | `private/HIDDEN.md` |
| A14 | `What a well-read agent could guess with no experiments` | Read at review |

### Choice lines

| # | Line, and where it stands | Options (default in bold) | Becomes |
|---|---|---|---|
| B1 | `Oracle (where the feedback comes from)`, heading 2 | `recorded measurements` (replay, in the damp track) / `a predictive model` (trained on experimental data; damp) / `rules we wrote` (dry) / `a real lab` (wet) / `nothing is measured` (no oracle; people judge the answer). The tag in brackets may be kept or left out. No default | `oracle.kind`: `replay`, `damp`, `dry`, `wet`, `none` |
| B2 | `Results before the final answer`, heading 3 | **`yes, after each experiment`** / `no` (one design, or predictions, with no report first) | `no`: `"budget": 0` |
| B3 | `Budget`, heading 3 | A number. `not sure` gives a quarter of everything the agent could ask for, where that can be counted; otherwise it must be answered. With B2 `no`: `Budget: 0` or absent | `budget` |
| B4 | `Held-out cases`, heading 5 | `none` / `told to the agent` (it cannot request them) / `hidden from the agent` (not available in this version), then how many and what is new. Default for recorded measurements: **`told to the agent, a quarter of the <specimens>, whole, picked by BroadBox`**; otherwise **`none`** | No `held_out` / `"mode": "listed"`; `kind` `new_entity` (whole things) or `new_condition` (settings); `cases` |
| B6 | `The hidden system is`, heading 2. Per variant | `a real physical system` / `a real pattern that is not physical` / `invented, modelled on a real field` / `invented`. **`a real physical system`**; **`invented`** for rules we wrote | `framing.origin`: `real_physical`, `real_pattern`, `invented_modelled`, `invented` |
| B7 | `The agent is told it is`, heading 2. Per variant | `the real thing, with real names` / `the real thing, with coded names` / `another real system` / `an abstract description` / `nothing beyond the question`. **real names** for tables, models and a lab, **abstract description** for rules we wrote. Choose **coded names** only when the data or results are published, or the model's answer without experiments shows the names give the answer away | `framing.context`: `real_names`, `coded_names`, `other_system`, `abstract`, `nothing` |
| B8 | `Where else this exists`, the last line of Hidden information | `nowhere` / `published` / `measured by others` / `don't know`. No default. `don't know`: web access off, one flag | `nowhere`: no `elsewhere`. Otherwise `elsewhere` from the three follow-up questions; for `don't know`, `published` for `reports` and `held_out`, and `rule` from the scientist's answer |

### Further settings

Raised only from the trigger list in `HELPER.md`; the answer goes into `sandbox.json`. C9 and C25 have no
default, and `not sure` is not accepted for them.

| # | Setting | Becomes |
|---|---|---|
| C2 | How close two values must be to count as the same case | `same_case` and `resolution`, or a grid in the request format |
| C3 | Who picks the held-out cases | `cases`: `{"pick": n}` (tables), `"private:<file>"`, or `"instances"` |
| C6 | A request for something never measured | `oracle.gap_rule: refuse`; `model` is not available in this version |
| C7 | The same experiment asked again | `repeats`: `same`, `fresh` |
| C8 | The model questions | `oracle.model`; the range of valid specimens and the number per experiment in the request format |
| C9 | What each number is compared with | `truth` on each result: `measured` or `model_generated` |
| C10 | What one report shows | `report.scores_hidden_sets`; `report.granularity` is not available in this version |
| C12 | Something written with each experiment | Every experiment already carries a rationale; `experiment.notes_schema` is not available in this version |
| C13 | Starting ideas before the first experiment | Required in every sandbox; no entry |
| C14 | A minimum number of experiments | Not available in this version |
| C15 | Experiments that cost more | `experiment.price` for one price per variant, or `cost(request, public)` in `public.py` when the price depends on the request ("Prices") |
| C16 | Internet access | `web_access`: `{"reason": "..."}` |
| C17 | Answering "undetermined" | Not available in this version |
| C18 | An answer that is itself a program | A `program` field and a `mode: secret` held-out set ("An answer that is a program") |
| C19 | An answer in parts | `stages` ("Stages") |
| C20 | Versions | `variants` |
| C21 | Words that would give the answer away | `giveaway_words` |
| C22 | Scoring that can change on a second try | `final_evaluation.seeds` |
| C23 | A part judged by people or a model | A judged result and its rubric file |
| C24 | Whether the agent sees the criteria | `shown_to_agent` in the rubric |
| C25 | Allowed designs and sample results, for a lab | The public list of designs; `private/sample_results.<ext>`. `lab_batch` is not available in this version |
| C26 | What a fair comparison requires | Not available in this version |
| C27 | The sandbox's own code needs the network | `sandbox_network`: `{"reason": "..."}` |
| C28 | The sandbox's code needs a GPU | No entry; the scientist answers "Yes" to the form's GPU question (`AGENTS.md` rule 8, "A GPU") |
