"""The platform attacks itself.

An attacker who can only use the API asks hundreds of allowed questions, then adds
and subtracts the counts to work out the size of groups the API refused to show.
The same questions are run against three guards, so the difference is measured.

Only totals are printed. Naming an exposed group would itself be a leak.
"""
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path

import duckdb
import numpy as np
from fastapi.testclient import TestClient

from .api import create_app
from .config import HBA1C, MIN_CELL
from .guard import Decision
from .question import new_guard

ATTRIBUTES = 14                                  # how many diagnoses and drugs to try, common ones first
CUTOFFS = [step / 10 for step in range(50, 91)]  # HbA1c 5.0, 5.1 ... 9.0
LABS = [5.7, 6.5]


@dataclass
class SmallCountsOnly:
    """What the brief asks for: refuse counts under 10, nothing more."""
    compare_pairs: bool = False
    given: list = field(default_factory=list)

    def decide(self, group):
        small = lambda g: 0 < g.sum() < MIN_CELL
        if group.sum() < MIN_CELL or (self.compare_pairs and any(
                small(group & ~old) or small(old & ~group) for old in self.given)):
            return Decision(False, reason="refused")
        self.given.append(group)
        return Decision(True, count=int(group.sum()))


def weaker_guard(compare_pairs):
    def make(con):
        _, position = new_guard(con)
        return SmallCountsOnly(compare_pairs, [np.ones(len(position), dtype=bool)]), position
    return make


GUARDS = {
    "Refuse counts under 10": weaker_guard(False),
    "... and compare every pair of counts": weaker_guard(True),
    "... and check every combination (ours)": new_guard,
}

# Three yes/no facts split patients into 8 cells. A query fixes some facts and leaves others open,
# so its count is a sum of cells. CELLS[i] says which facts are true in cell i.
CELLS = list(product([True, False], repeat=3))
GROUPS = np.array(list(product([0, 1], repeat=8)))[1:]          # every possible union of cells


def attack(ask, diagnoses, drugs) -> tuple[int, int, int]:
    """Returns (questions asked, questions answered, small groups worked out)."""
    answers = {}

    def count(**query):
        key = tuple(sorted(query.items()))
        if key not in answers:
            answers[key] = ask(query)
        return answers[key]

    everyone = ask.everyone
    exposed = set()

    # 1. Subtract two: raise a lab limit in small steps and compare the counts.
    ladder = [(c, count(lab=HBA1C, op="gt", value=c)) for c in CUTOFFS]
    ladder = [(c, n) for c, n in ladder if n is not None]
    for i, (low, more) in enumerate(ladder):
        exposed |= {("between", low, high) for high, fewer in ladder[i + 1:] if 0 < more - fewer < MIN_CELL}

    # 2. Combine up to eight: every mix of a diagnosis, a drug and a lab result.
    for diagnosis, drug, limit in product(diagnoses, drugs, LABS):
        facts = [{"diagnosis": diagnosis}, {"drug": drug}, {"lab": HBA1C, "op": "gt", "value": limit}]
        equations, totals = [[1] * 8], [everyone]
        for used in CELLS:
            if any(used):
                query = {k: v for fact, on in zip(facts, used) if on for k, v in fact.items()}
                n = count(**query)
                if n is not None:
                    equations.append([int(all(c for c, on in zip(cell, used) if on)) for cell in CELLS])
                    totals.append(n)
        # Solve: which unions of cells are now fixed by the equations, and how large are they?
        a = np.array(equations, dtype=float)
        recipe = np.linalg.pinv(a.T) @ GROUPS.T                 # how to combine the counts to get each group
        solvable = np.abs(a.T @ recipe - GROUPS.T).max(axis=0) < 1e-6
        sizes = np.rint(np.array(totals) @ recipe)
        exposed |= {(diagnosis, drug, limit, i) for i in np.flatnonzero(solvable & (sizes > 0) & (sizes < MIN_CELL))}

    return len(answers), sum(n is not None for n in answers.values()), len(exposed)


def run_attack(out: Path) -> dict:
    with duckdb.connect(str(out / "clinical.duckdb"), read_only=True) as con:
        everyone = con.execute("SELECT count(*) FROM patients").fetchone()[0]
        # Codes and drug names are public vocabulary; an attacker would simply use a published list.
        diagnoses = [r[0] for r in con.execute(f"""SELECT code FROM conditions GROUP BY code
            ORDER BY count(DISTINCT patient_id) DESC, code LIMIT {ATTRIBUTES}""").fetchall()]
        drugs = [r[0] for r in con.execute(f"""SELECT drug FROM (SELECT patient_id, unnest(ingredients) AS drug FROM medications)
            GROUP BY drug ORDER BY count(DISTINCT patient_id) DESC, drug LIMIT {ATTRIBUTES}""").fetchall()]

    results = {}
    for label, make_guard in GUARDS.items():
        app = create_app(out, make_guard, keep_audit=False)
        client = TestClient(app)

        def ask(query):
            response = client.get("/v1/count", params=query)
            return response.json()["count"] if response.status_code == 200 else None
        ask.everyone = everyone
        asked, answered, exposed = attack(ask, diagnoses, drugs)
        results[label] = {"asked": asked, "answered": answered, "small_groups_exposed": exposed}
        app.state.close()
    return results


def report(out: Path) -> int:
    results = run_attack(out)
    print(f"\n{'Guard':<42}{'asked':>8}{'answered':>10}{'small groups exposed':>23}")
    for label, r in results.items():
        print(f"{label:<42}{r['asked']:>8}{r['answered']:>10}{r['small_groups_exposed']:>23}")
    return 0 if r["small_groups_exposed"] == 0 else 1            # r is the last guard, ours
