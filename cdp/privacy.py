"""Made-up IDs, date shifting, and a scan that looks for anything we missed."""
import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path

import duckdb

from .config import SHIFT_DAYS
from .normalize import age


def load_key(path: Path) -> bytes:
    """The secret behind the made-up IDs: from CDP_KEY, else a local file made on first run.

    A plain hash of a patient ID can be undone by hashing every known ID and
    comparing. A keyed hash (HMAC) cannot, unless the key leaks too.
    """
    if os.environ.get("CDP_KEY"):
        return os.environ["CDP_KEY"].encode()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip().encode()


def made_up_id(key: bytes, kind: str, value: str) -> str:
    """Same key and value always give the same ID; 'kind' keeps the ID types separate."""
    digest = hmac.new(key, f"{kind}|{value}".encode(), hashlib.sha256).hexdigest()
    return f"{kind[0].upper()}{digest[:16]}"


def shift_days(key: bytes, patient_id: str) -> int:
    """How far back this patient's dates move. Backwards only, so no date lands in the future."""
    low, high = SHIFT_DAYS
    number = int.from_bytes(hmac.new(key, f"shift|{patient_id}".encode(), hashlib.sha256).digest()[:8], "big")
    return low + number % (high - low + 1)


def publish(con: duckdb.DuckDBPyConnection, key: bytes, target: Path) -> None:
    """Write the private dataset to a brand-new file.

    Raw data only ever exists in the in-memory database. Deleting raw tables from
    the output file would not be enough, because freed pages can keep old bytes.
    Ages are worked out before the shift: moving a birthday and an event by the
    same number of days can cross a leap day and change the age in years.
    """
    con.execute("CREATE TEMP TABLE people (raw_id VARCHAR, patient_id VARCHAR, back INTEGER)")
    con.executemany("INSERT INTO people VALUES (?, ?, ?)", [
        (pid, made_up_id(key, "patient", pid), shift_days(key, pid))
        for (pid,) in con.execute('SELECT "Id" FROM clean_patients').fetchall()])
    con.create_function("encounter_token", lambda v: made_up_id(key, "encounter", v), ["VARCHAR"], "VARCHAR")
    con.create_function("address_token", lambda v: made_up_id(key, "address", v), ["VARCHAR"], "VARCHAR")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    con.execute(f"ATTACH '{str(target).replace(chr(39), chr(39) * 2)}' AS pub")
    con.execute("""CREATE TABLE pub.patients AS
        SELECT k.patient_id, address_token(p."ADDRESS") AS address_id,
               p.birth_date - k.back AS birth_date, p.death_date - k.back AS death_date,
               p."GENDER" AS gender, p."RACE" AS race, p."ETHNICITY" AS ethnicity,
               p."MARITAL" AS marital_status, p."STATE" AS state
        FROM clean_patients p JOIN people k ON k.raw_id = p."Id" ORDER BY k.patient_id""")
    for name, extra in (("conditions", ""), ("medications", ", e.ingredients")):
        con.execute(f"""CREATE TABLE pub.{name} AS
            SELECT k.patient_id, encounter_token(e."ENCOUNTER") AS encounter_id,
                   e.start_date - k.back AS start_date, e.stop_date - k.back AS stop_date,
                   {age('e.birth_date', 'e.start_date')} AS age_at_start,
                   e."CODE" AS code, e."DESCRIPTION" AS description {extra}
            FROM clean_{name} e JOIN people k ON k.raw_id = e."PATIENT"
            ORDER BY k.patient_id, start_date, code""")
    con.execute(f"""CREATE TABLE pub.observations AS
        SELECT k.patient_id, encounter_token(e."ENCOUNTER") AS encounter_id,
               e.event_date - k.back AS event_date, {age('e.birth_date', 'e.event_date')} AS age_at_event,
               e."CODE" AS code, e."DESCRIPTION" AS description, e.value_num,
               CASE WHEN NOT e.is_numeric THEN e."VALUE" END AS value_text,
               CASE WHEN e.is_numeric THEN e.stored_unit ELSE e."UNITS" END AS unit
        FROM clean_observations e JOIN people k ON k.raw_id = e."PATIENT"
        ORDER BY k.patient_id, event_date, code""")
    con.execute("DETACH pub")


IDENTIFYING = ("Id", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "MAIDEN", "ADDRESS")


def scan_for_leaks(con: duckdb.DuckDBPyConnection, database: Path, text_files: list[Path]) -> dict:
    """Search every published value for every real identifier. Expected result: zero."""
    parts = [f'SELECT "{c}" AS v FROM raw_patients' for c in IDENTIFYING]
    parts += [f'SELECT "ENCOUNTER" FROM raw_{t}' for t in ("conditions", "medications", "observations")]
    con.execute(f"CREATE TEMP TABLE identifiers AS SELECT DISTINCT v FROM ({' UNION ALL '.join(parts)}) WHERE v IS NOT NULL")
    checked = con.execute("SELECT count(*) FROM identifiers").fetchone()[0]

    leaks = []
    con.execute(f"ATTACH '{str(database).replace(chr(39), chr(39) * 2)}' AS pub (READ_ONLY)")
    columns = con.execute("""SELECT table_name, column_name FROM duckdb_columns()
                             WHERE database_name = 'pub' AND data_type = 'VARCHAR'""").fetchall()
    for table, column in columns:
        found = con.execute(f"""SELECT count(*) FROM (SELECT DISTINCT "{column}" AS v FROM pub.{table})
                                WHERE v IN (SELECT v FROM identifiers)""").fetchone()[0]
        if found:
            leaks.append(f"{table}.{column}")
    con.execute("DETACH pub")

    # In reports, only look for identifiers containing a digit: a surname like "Long" is also a word.
    known = {v.lower() for (v,) in con.execute("SELECT v FROM identifiers WHERE regexp_matches(v, '\\d')").fetchall()}
    for path in text_files:
        text = path.read_text(encoding="utf-8").lower()
        words = set(re.findall(r"[a-z0-9][a-z0-9-]{3,}", text))
        if words & known or any(v in text for v in known if " " in v):
            leaks.append(path.name)
    return {"identifiers_checked": checked, "columns_scanned": len(columns),
            "files_scanned": len(text_files), "leaks": leaks}
