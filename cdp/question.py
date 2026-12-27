"""The research question, plus three independent ways of doubting the answer."""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np

from .config import HBA1C, MIN_CELL, PREDIABETES, SHIFT_DAYS, TYPE_2_DIABETES
from .guard import Guard
from .normalize import age

QUESTION = ("Patients aged 18 or over when they first started metformin, with type 2 diabetes, "
            "and at least one HbA1c above 5.7% on a later day than that first metformin date")


def cohort(con, *, drug="list_contains(ingredients, 'metformin')", diagnosis=f"code = '{TYPE_2_DIABETES}'",
           diagnosis_timing="true", lab_test="o.value_num > 5.7", lab_timing="o.event_date > f.first_day",
           adult="f.age_at_first >= 18") -> set[str]:
    """Patients answering the question. Each argument is one decision that could be made differently."""
    return {r[0] for r in con.execute(f"""
        WITH f AS (SELECT patient_id, min(start_date) AS first_day, min(age_at_start) AS age_at_first
                   FROM medications WHERE {drug} GROUP BY patient_id)
        SELECT DISTINCT f.patient_id FROM f JOIN patients p USING (patient_id)
        WHERE {adult}
          AND EXISTS (SELECT 1 FROM conditions c WHERE c.patient_id = f.patient_id AND {diagnosis} AND {diagnosis_timing})
          AND EXISTS (SELECT 1 FROM observations o WHERE o.patient_id = f.patient_id
                      AND o.code = '{HBA1C}' AND {lab_test} AND {lab_timing})""").fetchall()}


def few(n: int) -> str:
    """Our own reports follow the same rule as the API: never print a count from 1 to 9."""
    return str(n) if n == 0 or n >= MIN_CELL else f"fewer than {MIN_CELL}"


def new_guard(con) -> tuple[Guard, dict[str, int]]:
    """A guard for this dataset, and each patient's position in its arrays."""
    position = {pid: i for i, (pid,) in enumerate(con.execute("SELECT patient_id FROM patients ORDER BY patient_id").fetchall())}
    return Guard(len(position)), position


def sensitivity(con, guard: Guard, position: dict[str, int]) -> list[dict]:
    """Answer the question again with one decision changed at a time.

    These counts are published too, so they pass through the same guard as API queries.
    """
    def allowed(people: set[str]) -> bool:
        group = np.zeros(len(position), dtype=bool)
        group[[position[p] for p in people]] = True
        return guard.decide(group).allowed

    base = cohort(con)
    allowed(base)
    variants = {
        "HbA1c on the same day as the first metformin also counts": dict(lab_timing="o.event_date >= f.first_day"),
        "HbA1c from any time counts, even before metformin": dict(lab_timing="true"),
        "HbA1c of exactly 5.7% also counts": dict(lab_test="o.value_num >= 5.7"),
        "HbA1c must reach the diabetes level, 6.5% or more": dict(lab_test="o.value_num >= 6.5"),
        "Diabetes must be diagnosed on or before the first metformin": dict(diagnosis_timing="c.start_date <= f.first_day"),
        "Prediabetes also counts as the diagnosis": dict(diagnosis=f"code IN ('{TYPE_2_DIABETES}', '{PREDIABETES}')"),
        "Patients under 18 at first metformin also count": dict(adult="true"),
        "Age recalculated from the shifted dates": dict(adult=f"{age('p.birth_date', 'f.first_day')} >= 18"),
    }
    rows = []
    for label, change in variants.items():
        other = cohort(con, **change)
        gained, lost = other - base, base - other
        shown = all(allowed(people) for people in (other, gained, lost) if people)
        rows.append({"decision": label, "answer": len(other) if shown else "withheld",
                     "patients_added": len(gained) if shown else "withheld",
                     "patients_removed": len(lost) if shown else "withheld"})
    return rows


def independent_answer(folder: Path) -> int:
    """The same question answered by plain Python on the raw files, sharing no code with the pipeline.

    If this and the pipeline agree, a bug would have to exist twice, in two different forms.
    """
    def rows(name):
        with (folder / f"{name}.csv").open(newline="", encoding="utf-8-sig") as f:
            yield from csv.DictReader(f)

    births = {r["Id"]: r["BIRTHDATE"][:10] for r in rows("patients")}
    diabetic = {r["PATIENT"] for r in rows("conditions") if r["CODE"] == "44054006"}
    first: dict[str, str] = {}
    for r in rows("medications"):
        if "metformin" in (r["DESCRIPTION"] or "").lower():
            first[r["PATIENT"]] = min(first.get(r["PATIENT"], "9999"), r["START"][:10])
    matched = set()
    for r in rows("observations"):
        pid = r["PATIENT"]
        if (r["CODE"] == "4548-4" and pid in diabetic and pid in births and r["DATE"][:10] > first.get(pid, "9999")
                and r["UNITS"] == "%" and float(r["VALUE"] or 0) > 5.7):
            born, start = births[pid], first[pid]
            if f"{int(born[:4]) + 18}{born[4:]}" <= start:     # ISO dates sort as text
                matched.add(pid)
    return len(matched)


def shift_proof(con_raw, trials: int = 200) -> dict:
    """Shift every metformin patient by many random amounts and see whose adult status changes.

    'Recalculated' is the obvious method (work out age from shifted dates); 'stored' is ours.
    """
    people = con_raw.execute("""
        SELECT p.birth_date, min(m.start_date) FROM clean_medications m
        JOIN clean_patients p ON p."Id" = m."PATIENT"
        WHERE list_contains(m.ingredients, 'metformin') GROUP BY p."Id", p.birth_date ORDER BY p."Id" """).fetchall()

    def years(born: date, on: date) -> int:
        return on.year - born.year - ((on.month, on.day) < (born.month, born.day))

    rng = random.Random(2026)
    trials_changed, ages_changed = 0, 0
    for _ in range(trials):
        flips = 0
        for born, start in people:
            back = timedelta(days=rng.randint(*SHIFT_DAYS))
            before, after = years(born, start), years(born - back, start - back)
            ages_changed += before != after
            flips += (before >= 18) != (after >= 18)
        trials_changed += flips > 0
    checks = trials * len(people)
    return {"trials": trials, "ages_changed_pct": round(100 * ages_changed / checks, 3) if checks else 0,
            "trials_where_recalculated_age_changes_an_adult": trials_changed}
