"""Turn the lab's export into one row per measurement for the replay kit.

Drops the blank (medium only) control wells and the rows noted as contaminated,
replaces each carbon source by a code (the key is written to private/), and
writes one row per replicate.
"""

import csv
import json
import random
import string
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "private" / "growth_screen_isolate_Y7_Nov2026.csv"
TARGET = HERE / "private" / "growth.csv"
KEY = HERE / "private" / "carbon_source_key.csv"
HELD_OUT = HERE / "private" / "held_out_cases.json"
HELD_OUT_TEMP = "37"
REPLICATES = {"1": "rep1_mu_per_h", "2": "rep2_mu_per_h", "3": "rep3_mu_per_h"}


def main() -> None:
    with SOURCE.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    kept = [
        row for row in rows
        if row["notes"].strip().lower() != "blank control" and "contaminated" not in row["notes"].lower()
    ]
    # The private key fixes the codes. Without it, codes are drawn afresh from an unseeded shuffle, so this
    # public script cannot be used to rebuild the key from a guessed list of names.
    if KEY.exists():
        with KEY.open(newline="") as f:
            codes = {row["carbon_source"]: row["code"] for row in csv.DictReader(f)}
    else:
        names = sorted({row["carbon_source"] for row in kept})
        random.SystemRandom().shuffle(names)
        codes = {name: f"Source {string.ascii_uppercase[i]}" for i, name in enumerate(names)}
        with KEY.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["code", "carbon_source"])
            writer.writerows(sorted((code, name) for name, code in codes.items()))
    out = []
    for row in kept:
        for rep, column in REPLICATES.items():
            out.append({
                "carbon_source": codes[row["carbon_source"]],
                "carbon_class": row["carbon_class"],
                "temp_C": row["temp_C"],
                "NaCl_M": row["NaCl_M"],
                "replicate": rep,
                "growth_rate": row[column],
            })
    with TARGET.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)
    print(f"wrote {len(out)} rows to {TARGET.relative_to(HERE)}")

    # Held-out cases: every carbon source at 37 °C, at each salt level that was measured.
    readings = {}
    for row in out:
        if row["temp_C"] == HELD_OUT_TEMP:
            readings.setdefault((row["carbon_source"], float(row["NaCl_M"])), []).append(float(row["growth_rate"]))
    cases = [{"input": {"carbon_source": source, "temp_C": int(HELD_OUT_TEMP), "NaCl_M": salt},
              "truth": {"growth_rate": values}}
             for (source, salt), values in sorted(readings.items(), key=lambda item: (item[0][1], item[0][0]))]
    HELD_OUT.write_text(json.dumps(cases, indent=1))
    print(f"wrote {len(cases)} held-out cases to {HELD_OUT.relative_to(HERE)}")


if __name__ == "__main__":
    main()
