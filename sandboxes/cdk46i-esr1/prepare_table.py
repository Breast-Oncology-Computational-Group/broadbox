"""Build the replay table, the held-out case file and the reference answer.

Reads the raw merged export in local/ (never shipped) and writes:

- private/expression.csv: one row per measured sample; key columns `patient` and
  `timepoint`, one value column per panel gene, and a `group` column (treatment
  arm and cancer type) that is the same for every sample of one patient.
- private/held_out_cases.json: the later sample of about a quarter of the
  treated patients who have both a pre-treatment and a later sample.
- private/reference.json: the measured panel values of those cases.
- local/patient_key.csv: the key from coded names to real sample ids; reused on
  re-runs so the coding is stable.
"""

import csv
import json
import random
from pathlib import Path

HERE = Path(__file__).parent

GENES = [
    "ESR1", "PGR", "FOXA1", "GATA3", "XBP1", "TFF1", "AR",
    "CDK4", "CDK6", "CDK2", "CCND1", "CCNE1", "CCNE2", "CCNB1",
    "RB1", "E2F1", "E2F3", "CDKN1A", "CDKN1B", "CDKN2A", "MKI67",
    "PLK1", "AURKA", "AURKB", "BUB1", "TTK",
    "MYC", "PIK3CA", "AKT1", "FGFR1", "ERBB2", "TP53", "EZH2", "MYBL2",
]

ARM = {
    "Capecitabine": "capecitabine",
    "Palbociclib": "palbociclib",
    "palbociclib + endocrine therapy": "palbociclib + endocrine therapy",
    "palbociclib, letrozole": "palbociclib + letrozole",
    "No treatment": "untreated",
}
TYPE = {
    "breast (HR+/HER2- MBC)": "HR+/HER2- metastatic breast cancer",
    "breast (DCIS)": "DCIS breast cancer",
}
COHORT_OF_DATASET = {
    "GSE223700": "A",
    "GSE186901": "B",
    "GSE317345": "C",
    "GSE317628": "C",
    "GSE324721": "D",
}

LATER = {"progression", "surgery"}
HELD_OUT_PER_COHORT = {"B": 6, "C": 2, "D": 2}


def main():
    meta = list(csv.DictReader((HERE / "local" / "raw_metadata.csv").open()))
    expr_rows = list(csv.DictReader((HERE / "local" / "raw_log2norm.csv").open()))
    gene_field = next(iter(expr_rows[0].keys() - set(GENES)))
    expr = {}
    for row in expr_rows:  # the file is genes x samples
        gene = row.pop(gene_field)
        if gene in GENES:
            for sample, value in row.items():
                expr.setdefault(sample, {})[gene] = value

    groups, cohort, later_of = {}, {}, {}
    for row in meta:
        p, c = row["patient_id"], COHORT_OF_DATASET[row["dataset"]]
        groups.setdefault(p, f"{ARM[row['treatment']]}, {TYPE[row['cancer_type']]}")
        cohort.setdefault(p, c)
        if row["timepoint"] in LATER:
            later_of[p] = row["timepoint"]

    # coded names, stable across re-runs through local/patient_key.csv
    key_path = HERE / "local" / "patient_key.csv"
    if key_path.exists():
        code_of = {r["patient_id"]: r["coded"] for r in csv.DictReader(key_path.open())}
    else:
        order = sorted(groups)
        random.SystemRandom().shuffle(order)
        code_of = {pid: f"Patient {i:03d}" for i, pid in enumerate(order, 1)}
        with key_path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["coded", "patient_id"])
            w.writerows(sorted(((c, p) for p, c in code_of.items())))

    with (HERE / "private" / "expression.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["patient", "timepoint", *GENES, "group"])
        for row in sorted(meta, key=lambda r: (code_of[r["patient_id"]], r["timepoint"])):
            e = expr[row["matrix_sample"]]
            w.writerow([code_of[row["patient_id"]], row["timepoint"],
                        *[e[g] for g in GENES], groups[row["patient_id"]]])

    # hold out the later sample of some treated paired patients, spread over the cohorts
    treated_paired = [p for p, tp in later_of.items() if ARM[
        next(r["treatment"] for r in meta if r["patient_id"] == p)] != "untreated"]
    cases = []
    for c, n in HELD_OUT_PER_COHORT.items():
        pool = sorted(p for p in treated_paired if cohort[p] == c)
        step = max(1, len(pool) // n)
        cases += [{"patient": code_of[p], "timepoint": later_of[p]}
                  for p in pool[::step][:n]]
    cases.sort(key=lambda c: json.dumps(c, sort_keys=True, separators=(",", ":")))
    case_file = [{"id": f"held_out_samples-{i}", "input": c} for i, c in enumerate(cases, 1)]
    (HERE / "private" / "held_out_cases.json").write_text(json.dumps(case_file, indent=1))

    real_of = {v: k for k, v in code_of.items()}
    reference = {}
    for case in case_file:
        pid = real_of[case["input"]["patient"]]
        sample = next(r["matrix_sample"] for r in meta
                      if r["patient_id"] == pid and r["timepoint"] == case["input"]["timepoint"])
        e = expr[sample]
        reference[case["id"]] = {g: round(float(e[g]), 4) for g in GENES}
    (HERE / "private" / "reference.json").write_text(
        json.dumps({"predictions": reference}, indent=1))

    print(f"{len(meta)} samples, {len(groups)} patients, "
          f"{len(case_file)} held-out cases of {len(treated_paired)} treated paired patients")


if __name__ == "__main__":
    main()
