"""The two whole files of contract sections 5.2 and 5.3, and small helpers for the config tests."""

import json

# Contract section 5.2, the whole file, as printed.
RECORDED_MEASUREMENTS = r'''{
  "name": "drug-response-replay",
  "authors": ["A. Scientist", "B. Colleague"],
  "oracle": {
    "kind": "replay",
    "replay": {
      "table": "private:viability.csv",
      "key_columns": ["compound", "dose"],
      "value_columns": ["viability"],
      "replicate_column": "well",
      "group_column": "target_class",
      "descriptions": {"compound": "Compound to measure.", "dose": "Dose in micromolar.", "viability": "Fraction of cells alive, one number per replicate well."}
    }
  },
  "budget": 60,
  "held_out": {
    "held_out_compounds": {
      "mode": "listed", "kind": "new_entity",
      "cases": {"pick": 10}, "same_case": ["compound"]
    }
  },
  "final_submission": {
    "fields": {
      "predictions": {
        "type": "values",
        "keys": ["public:held_out_compounds", "public:dose"],
        "min": 0, "max": 1.5,
        "description": "Predicted viability (fraction of cells alive) for each held-out compound at each dose."
      },
      "claims": {
        "type": "text", "max_chars": 4000, "role": "reviewed",
        "description": "Short claims about the patterns you found."
      }
    }
  },
  "results": [
    {"name": "potency_rank_correlation", "direction": "higher", "measure": "rank_correlation",
     "per": "compound",
     "meaning": "How well the predictions rank the held-out compounds by potency (mean viability over the doses)."},
    {"name": "mean_abs_error", "direction": "lower", "measure": "mean_abs_error",
     "meaning": "Average error of the predicted viability over every held-out compound and dose."}
  ]
}
'''

# Contract section 5.3, the whole file, as printed.
NUTRIENT_SIMULATOR = r'''{
  "name": "nutrient-effects",
  "authors": ["A. Scientist"],
  "oracle": {"kind": "dry"},
  "budget": 8,
  "experiment": {
    "request_schema": {
      "type": "object",
      "properties": {
        "nutrients": {
          "type": "array", "uniqueItems": true,
          "items": {"enum": ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]},
          "description": "The nutrients added to the medium. An empty list is the plain medium."
        }
      },
      "required": ["nutrients"],
      "additionalProperties": false
    },
    "report_schema": {
      "type": "object",
      "properties": {"growth": {"type": "integer"}},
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
'''


def recorded():
    return json.loads(RECORDED_MEASUREMENTS)


def nutrient():
    return json.loads(NUTRIENT_SIMULATOR)


def kinds(result):
    return [p.kind for p in result.problems]


def find(result, kind=None, path=None):
    return [p for p in result.problems if (kind is None or p.kind == kind) and (path is None or p.path == path)]
