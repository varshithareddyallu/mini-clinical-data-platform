"""Rules that can be checked without any patient data. Run: python -m pytest"""
from datetime import date
from fractions import Fraction
from itertools import combinations

import duckdb
import numpy as np
import pytest

from cdp.config import MIN_CELL, SHIFT_DAYS
from cdp.drugs import ingredients
from cdp.guard import Guard
from cdp.ingest import parse_line
from cdp.normalize import age, day
from cdp.privacy import made_up_id, shift_days
from cdp.units import expected_ratio, verdict


def sql(expression):
    return duckdb.connect().execute(f"SELECT {expression}").fetchone()[0]


@pytest.mark.parametrize("text, expected", [
    ("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", ("metformin",)),
    ("Amoxicillin 250 MG / Clavulanate 125 MG Oral Tablet", ("amoxicillin", "clavulanate")),
    ("NDA020503 200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", ("albuterol",)),
    ("Acetaminophen 325 MG Oral Tablet [Tylenol]", ("acetaminophen",)),
    ("Potassium Chloride 8 MEQ Extended Release Oral Tablet", ("potassium chloride",)),
    ("Jolivette 28 Day Pack", ("norethindrone",)),
    ("Abuse-Deterrent 12 HR Oxycodone Hydrochloride 15 MG Extended Release Oral Tablet", ("oxycodone",)),
    ("Acetaminophen/Hydrocodone", ("acetaminophen", "hydrocodone")),
    ("Norinyl 1+50 28 Day Pack", ("mestranol", "norethindrone")),
    ("3 ML Amiodarone hydrocholoride 50 MG/ML Prefilled Syringe", ("amiodarone",)),
    ("", ()), (None, ()),
])
def test_drug_names(text, expected):
    assert ingredients(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("2015-03-01", date(2015, 3, 1)),
    ("2015-03-01T23:59:59Z", date(2015, 3, 1)),      # must not slide into 2 March in India
    ("2015-02-30", None), ("01/03/2015", None), ("", None),
])
def test_dates_are_read_as_written(text, expected):
    assert sql(day(f"'{text}'")) == expected


@pytest.mark.parametrize("on, expected", [("2018-05-09", 17), ("2018-05-10", 18), ("2018-05-11", 18)])
def test_age_changes_on_the_birthday(on, expected):
    assert sql(age("DATE '2000-05-10'", f"DATE '{on}'")) == expected


def test_ids_are_stable_and_need_the_key():
    assert made_up_id(b"k1", "patient", "a") == made_up_id(b"k1", "patient", "a")
    assert made_up_id(b"k1", "patient", "a") != made_up_id(b"k2", "patient", "a")
    assert made_up_id(b"k1", "patient", "a") != made_up_id(b"k1", "encounter", "a")


def test_shift_is_stable_and_never_zero():
    shifts = [shift_days(b"k", str(i)) for i in range(5000)]
    assert shifts[7] == shift_days(b"k", "7")
    assert min(shifts) >= SHIFT_DAYS[0] > 0 and max(shifts) <= SHIFT_DAYS[1]


@pytest.mark.parametrize("line, expected", [
    (b"a,b,c", ["a", "b", "c"]), (b'a,"b,b",c', ["a", "b,b", "c"]), (b"a,,", ["a", "", ""]),
    (b"a,b", None), (b"a,b,c,d", None), (b'a,"b,c', None), (b"a,\xff,c", None),
])
def test_only_well_formed_lines_are_loaded(line, expected):
    assert parse_line(line, 3) == expected


@pytest.mark.parametrize("label, other, expected", [
    ("g/L", "g/dL", 10), ("mg/dL", "g/L", 100), ("[iU]/L", "U/L", 1), ("mL/min", "%", None), ("mmol/L", "mg/dL", None)])
def test_what_the_labels_say(label, other, expected):
    assert expected_ratio(label, other) == (expected if expected is None else pytest.approx(expected))


@pytest.mark.parametrize("expected, actual, answer", [
    (None, 2.8, "cannot compare these units"),
    (1, 0.3, "same unit, two spellings"),
    (10, 0.82, "LABEL LOOKS WRONG"),                    # the globulin case in the real data
    (10, 9.1, "really different units, convert"),
    (0.1, 0.11, "really different units, convert")])
def test_unit_verdict(expected, actual, answer):
    assert verdict(expected, actual) == answer


def people(start, stop, total=1000):
    group = np.zeros(total, dtype=bool)
    group[start:stop] = True
    return group


def test_small_counts_are_refused():
    guard = Guard(1000)
    nobody, nine = guard.decide(people(0, 0)), guard.decide(people(0, MIN_CELL - 1))
    assert not nobody.allowed and not nine.allowed
    assert nobody.reason == nine.reason and nine.count is None
    assert guard.decide(people(0, MIN_CELL)).count == MIN_CELL


def test_two_large_counts_cannot_isolate_one_person():
    guard = Guard(1000)
    assert guard.decide(people(0, 400)).allowed
    assert not guard.decide(people(0, 399)).allowed
    assert guard.decide(people(0, 390)).allowed
    assert not guard.decide(people(0, 999)).allowed       # everyone except one person


def test_four_counts_cannot_isolate_a_small_group():
    """A - AB - AC + ABC = the 5 people in A who are in neither B nor C. No pair of counts reveals them."""
    a, b, c = people(0, 205), people(5, 125), people(105, 205)
    guard = Guard(1000)
    assert [guard.decide(g).allowed for g in (a, a & b, a & c)] == [True, True, True]
    assert not guard.decide(a & b & c).allowed


def test_repeating_a_question_is_always_fine():
    guard = Guard(1000)
    assert guard.decide(people(0, 400)).allowed and guard.decide(people(0, 400)).count == 400


@pytest.mark.parametrize("seed", range(40))
def test_guard_agrees_with_brute_force(seed):
    """On 12 patients, check every possible small group with exact fractions instead of our shortcut."""
    rng = np.random.default_rng(seed)
    guard, given = Guard(12, min_cell=3), [np.ones(12, dtype=bool)]
    small_groups = [np.isin(np.arange(12), c) for k in (1, 2) for c in combinations(range(12), k)]
    for _ in range(12):
        group = rng.random(12) < rng.choice([0.3, 0.5, 0.7])
        exposes = any(solvable(given + [group], s) for s in small_groups)
        assert guard.decide(group).allowed == (group.sum() >= 3 and not exposes)
        if group.sum() >= 3 and not exposes:
            given.append(group)


def rank(rows):
    rows, r = [[Fraction(int(x)) for x in row] for row in rows], 0
    for col in range(len(rows[0])):
        pivot = next((i for i in range(r, len(rows)) if rows[i][col]), None)
        if pivot is None:
            continue
        rows[r], rows[pivot] = rows[pivot], rows[r]
        for i in range(r + 1, len(rows)):
            factor = rows[i][col] / rows[r][col]
            rows[i] = [x - factor * y for x, y in zip(rows[i], rows[r])]
        r += 1
    return r


def solvable(equations, group):
    """A group's size follows from the equations if adding it as one more tells us nothing new."""
    return rank(equations) == rank([*equations, group])
