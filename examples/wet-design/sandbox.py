import csv
import io
from statistics import mean

from broadbox import not_comparable


def lab_results(hidden):
    """The lab's results file as rows: one row per well, in the lab's own format."""
    return list(csv.DictReader(io.StringIO(hidden["result_set"])))


def measured_viability(rows, design):
    """The mean viability of the wells that hold exactly this combination, or None if none do."""
    # The lab writes a combination as "Drug F + Drug A + Drug C", in any order; control wells say "vehicle".
    wells = [float(row["viability_pct"]) / 100 for row in rows
             if {name.strip() for name in row["treatments"].split("+")} == set(design)]
    return mean(wells) if wells else None


def evaluate(hidden, submission, context):
    measured = measured_viability(lab_results(hidden), submission["design"])
    if measured is None:
        # Never a number for a design the lab did not measure (contract 14.5).
        return {"measured_viability": not_comparable("not_measured"),
                "prediction_error": not_comparable("not_measured")}
    return {"measured_viability": measured,
            "prediction_error": abs(submission["predicted_outcome"] - measured)}
