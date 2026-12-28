"""The unit detective: finds lab tests whose unit labels do not fit their values.

If one test is recorded under two unit labels, the labels tell us how far apart
the values should be. "g/L" numbers should be 10 times "g/dL" numbers, because a
litre is 10 decilitres. We compare that with how far apart the values really are.

It only reports. A person decides, because the numbers show that a label is wrong
but not which of the two it is.
"""
import math

from .config import MIN_CELL, UNIT_CONVERSIONS

AMOUNTS = {f"{prefix}{unit}": (unit, size) for unit in ("g", "mol", "u")
           for prefix, size in (("k", 1e3), ("", 1), ("m", 1e-3), ("u", 1e-6), ("n", 1e-9), ("p", 1e-12))}
VOLUMES = {"l": 1, "dl": 1e-1, "ml": 1e-3, "ul": 1e-6}


def read_unit(label: str) -> tuple[str, float] | None:
    """'mg/dL' -> ('g', 0.01), meaning 0.01 g per litre. None if we cannot read the label."""
    amount, _, volume = label.lower().replace("[iu]", "u").replace("iu", "u").partition("/")
    if amount not in AMOUNTS or volume not in VOLUMES:
        return None
    kind, size = AMOUNTS[amount]
    return kind, size / VOLUMES[volume]


def expected_ratio(label: str, other: str) -> float | None:
    """How many times larger the numbers under 'label' should be than under 'other'."""
    a, b = read_unit(label), read_unit(other)
    if a is None or b is None or a[0] != b[0]:
        return None
    return b[1] / a[1]


def verdict(expected: float | None, actual: float) -> str:
    """Compare what the labels say with what the values show."""
    if expected is None:
        return "cannot compare these units"
    if math.isclose(expected,1):
        return "same unit, two spellings"
    if abs(math.log(actual)) < abs(math.log(actual / expected )):
        # On a log scale, "10 times larger" and "10 times smaller" are equally far from 1.
        return "LABEL LOOKS WRONG"
    return "really different units, convert"


def inspect(con) -> list[dict]:
    """Every pair of unit labels used for the same test: the most common label against each other one."""
    rows = con.execute("""
        SELECT "CODE", "UNITS", count(*), count(DISTINCT "PATIENT"), median(TRY_CAST("VALUE" AS DOUBLE))
        FROM raw_observations WHERE "TYPE" = 'numeric' AND "UNITS" IS NOT NULL AND TRY_CAST("VALUE" AS DOUBLE) > 0
        GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2""").fetchall()
    tests = {}
    for code, *label in rows:
        tests.setdefault(code, []).append(label)

    targets = {code: target.lower() for (code, _), (target, *_) in UNIT_CONVERSIONS.items()}
    found = []
    for code, labels in tests.items():
        (main, main_rows, main_patients, main_middle), *others = labels
        for other, n, patients, middle in others:
            expected, actual = expected_ratio(main, other), main_middle / middle
            handled = all((code, u.lower()) in UNIT_CONVERSIONS or u.lower() == targets.get(code) for u in (main, other))
            enough = min(patients, main_patients) >= MIN_CELL        # no figures from a handful of patients
            found.append({"test": code, "label": main, "rows": main_rows, "other_label": other, "other_rows": n,
                          "labels_say": expected, "values_show": round(actual, 2) if enough else "withheld",
                          "verdict": verdict(expected, actual), "rule_in_config": handled})
    return found


def describe(found: list[dict]) -> list[str]:
    times = lambda x: "?" if x is None else x if isinstance(x, str) else f"{x:g}x"
    lines = [f"  {f['test']:<9}{f['label']} ({f['rows']:,} rows) and {f['other_label']} ({f['other_rows']:,} rows): "
             f"labels say {times(f['labels_say'])}, values show {times(f['values_show'])}\n"
             f"           {f['verdict']}{'' if f['rule_in_config'] else '  <- no rule in config.py yet, a person must decide'}"
             for f in found]
    return lines or ["  every test uses one unit"]
