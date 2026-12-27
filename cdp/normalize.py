"""Clean the raw tables. Every rejected row goes to the ledger with one reason;
every rule that changes a value is counted.

A row that breaks several rules is logged under the first one, so that
    rows in file = rows kept + rows in the ledger
holds exactly for every file.
"""
from datetime import date

import duckdb

from .config import PLAUSIBLE_RANGE, REQUIRED_COLUMNS, UNIT_CONVERSIONS
from .drugs import ingredients


def day(column: str) -> str:
    """SQL for the calendar date as written. Text such as 2019-02-30 gives NULL.

    The first ten characters are used on purpose: converting the timestamp to
    another time zone could move an event to a different day.
    """
    return (f"CASE WHEN regexp_matches({column}, '^\\d{{4}}-\\d{{2}}-\\d{{2}}([T ].*)?$') "
            f"THEN TRY_CAST(substr({column}, 1, 10) AS DATE) END")


def age(birth: str, on: str) -> str:
    """SQL for completed years of age on a date."""
    return (f"(date_diff('year', {birth}, {on}) - CASE WHEN (month({on}), day({on})) "
            f"< (month({birth}), day({birth})) THEN 1 ELSE 0 END)")


def normalize(con: duckdb.DuckDBPyConnection, as_of: date) -> dict[str, dict[str, int]]:
    """Create clean_<name> tables and return {file: {rule: rows changed}}."""
    for name in REQUIRED_COLUMNS:
        _trim(con, name)
    changes = {
        "patients": _patients(con, as_of),
        "conditions": _conditions(con, as_of),
        "medications": _medications(con, as_of),
        "observations": _observations(con, as_of),
    }
    return {name: {r: n for r, n in rules.items() if n} for name, rules in changes.items()}


# ---------------------------------------------------------------- shared steps

def _trim(con, name):
    """Strip spaces and turn empty text into NULL, so 'blank' has one meaning."""
    columns = [r[0] for r in con.execute(f"DESCRIBE raw_{name}").fetchall() if r[0] != "source_line"]
    cleaned = ", ".join(f'nullif(trim("{c}"), \'\') AS "{c}"' for c in columns)
    con.execute(f"CREATE OR REPLACE TABLE raw_{name} AS SELECT source_line, {cleaned} FROM raw_{name}")


def _split(con, name, reason_sql):
    """Send rows with a reason to the ledger, then remove exact repeats from the rest."""
    columns = [r[0] for r in con.execute(f"DESCRIBE raw_{name}").fetchall() if r[0] != "source_line"]
    every_column = ", ".join(f'"{c}"' for c in columns)
    con.execute(f"""
        CREATE TEMP TABLE judged AS
        WITH checked AS (SELECT *, {reason_sql} AS reason FROM staged)
        SELECT * REPLACE (CASE
            WHEN reason IS NOT NULL THEN reason
            WHEN row_number() OVER (PARTITION BY {every_column}, reason ORDER BY source_line) > 1
            THEN 'exact_duplicate' END AS reason)
        FROM checked""")
    con.execute(f"INSERT INTO ledger SELECT '{name}', source_line, reason FROM judged WHERE reason IS NOT NULL")
    con.execute(f"CREATE TABLE clean_{name} AS SELECT * EXCLUDE (reason) FROM judged WHERE reason IS NULL")
    con.execute("DROP TABLE judged; DROP TABLE staged")


def _count(con, name, **rules):
    selected = ", ".join(f"count(*) FILTER (WHERE {sql})" for sql in rules.values())
    return dict(zip(rules, con.execute(f"SELECT {selected} FROM clean_{name}").fetchone()))


def _event_reason(date_column, as_of, no_code='"CODE" IS NULL'):
    """Checks shared by conditions, medications and observations, most basic first."""
    return f"""
        WHEN "PATIENT" IS NULL THEN 'blank_patient_id'
        WHEN NOT listed THEN 'unknown_patient'
        WHEN birth_date IS NULL THEN 'patient_was_rejected'
        WHEN {no_code} THEN 'blank_code'
        WHEN {date_column} IS NULL THEN 'bad_event_date'
        WHEN {date_column} > DATE '{as_of}' THEN 'future_date'
        WHEN {date_column} < birth_date THEN 'before_birth'"""


def _stage_events(con, name):
    con.execute(f"""
        CREATE TEMP TABLE staged AS
        SELECT r.*, p.birth_date,
               r."PATIENT" IN (SELECT "Id" FROM raw_patients WHERE "Id" IS NOT NULL) AS listed,
               {day('r."START"')} AS start_date, {day('r."STOP"')} AS stop_date
        FROM raw_{name} r LEFT JOIN clean_patients p ON p."Id" = r."PATIENT" """)


# ------------------------------------------------------------------- the files

def _patients(con, as_of):
    con.execute(f"""CREATE TEMP TABLE staged AS
        SELECT *, {day('"BIRTHDATE"')} AS birth_date, {day('"DEATHDATE"')} AS death_date,
               row_number() OVER (PARTITION BY "Id" ORDER BY source_line) AS nth
        FROM raw_patients""")
    _split(con, "patients", f"""CASE
        WHEN "Id" IS NULL THEN 'blank_patient_id'
        WHEN nth > 1 THEN 'duplicate_patient_id'
        WHEN birth_date IS NULL OR birth_date > DATE '{as_of}' THEN 'bad_birth_date' END""")
    bad_death = '"DEATHDATE" IS NOT NULL AND (death_date IS NULL OR death_date < birth_date)'
    changed = _count(con, "patients", bad_death_date=bad_death)
    con.execute(f"UPDATE clean_patients SET death_date = NULL WHERE {bad_death}")
    return changed


def _conditions(con, as_of):
    _stage_events(con, "conditions")
    _split(con, "conditions", f"CASE {_event_reason('start_date', as_of)} END")
    return _fix_stop_dates(con, "conditions")


def _medications(con, as_of):
    con.create_function("generic_names", lambda text: list(ingredients(text)),
                        ["VARCHAR"], "VARCHAR[]", null_handling="special")
    con.execute("""CREATE TEMP TABLE drug_names AS
        SELECT "DESCRIPTION" AS description, generic_names("DESCRIPTION") AS ingredients
        FROM (SELECT DISTINCT "DESCRIPTION" FROM raw_medications)""")
    _stage_events(con, "medications")
    # The research question finds metformin by name, so a row with a name but no code is still usable.
    no_code = '"CODE" IS NULL AND "DESCRIPTION" IS NULL'
    _split(con, "medications", f"CASE {_event_reason('start_date', as_of, no_code)} END")
    con.execute("""CREATE OR REPLACE TABLE clean_medications AS
        SELECT m.*, d.ingredients FROM clean_medications m
        LEFT JOIN drug_names d ON d.description IS NOT DISTINCT FROM m."DESCRIPTION" """)
    changed = _count(con, "medications", drug_name_to_generic="len(ingredients) > 0")
    return changed | _fix_stop_dates(con, "medications")


def _fix_stop_dates(con, name):
    bad = '"STOP" IS NOT NULL AND (stop_date IS NULL OR stop_date < start_date)'
    changed = _count(con, name, bad_stop_date=bad, blank_stop_date='"STOP" IS NULL',
                     timestamp_to_date='length("START") > 10')
    con.execute(f"UPDATE clean_{name} SET stop_date = NULL WHERE {bad}")
    return changed


def _observations(con, as_of):
    con.execute("CREATE TEMP TABLE conversions (code VARCHAR, unit VARCHAR, target VARCHAR, factor DOUBLE, shift DOUBLE)")
    con.executemany("INSERT INTO conversions VALUES (?, ?, ?, ?, ?)",
                    [(c, u, *rest) for (c, u), rest in UNIT_CONVERSIONS.items()])
    con.execute("CREATE TEMP TABLE limits (loinc VARCHAR, low DOUBLE, high DOUBLE)")
    con.executemany("INSERT INTO limits VALUES (?, ?, ?)", [(c, *r) for c, r in PLAUSIBLE_RANGE.items()])
    # The stored unit is the one in our conversion table, otherwise the file's most common unit.
    con.execute("""CREATE TEMP TABLE stored_units AS
        SELECT code, unit FROM (
            SELECT "CODE" AS code, "UNITS" AS unit,
                   row_number() OVER (PARTITION BY "CODE" ORDER BY count(*) DESC, "UNITS") AS place
            FROM raw_observations WHERE "TYPE" = 'numeric' AND "UNITS" IS NOT NULL
              AND "CODE" NOT IN (SELECT code FROM conversions) GROUP BY "CODE", "UNITS") WHERE place = 1
        UNION SELECT code, target FROM conversions""")

    con.execute(f"""CREATE TEMP TABLE staged AS
        WITH typed AS (
            SELECT r.*, p.birth_date,
                   r."PATIENT" IN (SELECT "Id" FROM raw_patients WHERE "Id" IS NOT NULL) AS listed,
                   {day('r."DATE"')} AS event_date,
                   coalesce(lower(r."TYPE"), '') = 'numeric' AS is_numeric,
                   CASE WHEN isfinite(TRY_CAST(r."VALUE" AS DOUBLE)) THEN TRY_CAST(r."VALUE" AS DOUBLE) END AS number,
                   s.unit AS stored_unit, c.factor, c.shift, l.low, l.high
            FROM raw_observations r
            LEFT JOIN clean_patients p ON p."Id" = r."PATIENT"
            LEFT JOIN stored_units s ON s.code = r."CODE"
            LEFT JOIN conversions c ON c.code = r."CODE" AND c.unit = lower(r."UNITS")
            LEFT JOIN limits l ON l.loinc = r."CODE"
        )
        SELECT * EXCLUDE (number, factor, shift), factor IS NOT NULL AS converted,
               CASE WHEN is_numeric THEN number * coalesce(factor, 1) + coalesce(shift, 0) END AS value_num
        FROM typed""")
    _split(con, "observations", f"""CASE {_event_reason('event_date', as_of)}
        WHEN "VALUE" IS NULL THEN 'blank_value'
        WHEN is_numeric AND value_num IS NULL THEN 'non_numeric_value'
        WHEN is_numeric AND NOT converted
             AND lower(coalesce("UNITS", '')) <> lower(coalesce(stored_unit, '')) THEN 'unknown_unit'
        WHEN is_numeric AND value_num NOT BETWEEN low AND high THEN 'implausible_value' END""")
    return _count(con, "observations", unit_converted="converted",
                  unit_spelling='is_numeric AND NOT converted AND "UNITS" <> stored_unit',
                  timestamp_to_date='length("DATE") > 10')
