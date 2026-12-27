"""Bad-input tests: take a sample of the supplied data, break it on purpose, watch what happens.

The broken copy is built from whatever folder is given and deleted afterwards,
so no patient data is ever stored with the code.
"""
import csv
import tempfile
from datetime import date
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from .api import create_app
from .config import HBA1C, TYPE_2_DIABETES
from .ingest import check_folder
from .pipeline import run

SAMPLE = 400


def _rows(folder, name, wanted):
    with (folder / f"{name}.csv").open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, [r for r in reader if wanted(r)]


def _sample(folder: Path):
    """SAMPLE patients with all their rows, as {file: (header, rows)}."""
    header, patients = _rows(folder, "patients", lambda r: True)
    tables = {"patients": (header, patients[:SAMPLE])}
    keep = {r["Id"] for r in patients[:SAMPLE]}
    for name in ("conditions", "medications", "observations"):
        tables[name] = _rows(folder, name, lambda r: r["PATIENT"] in keep)
    return tables


def _write(tables, target: Path):
    for name, (header, rows) in tables.items():
        with (target / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, header)
            writer.writeheader()
            writer.writerows(rows)


def demo(folder: Path, key_file: Path, as_of: date) -> int:
    check_folder(folder)
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        broken, out = Path(tmp) / "broken", Path(tmp) / "out"
        broken.mkdir()
        tables = _sample(folder)
        lab = next(dict(r) for r in tables["observations"][1] if r["CODE"] == HBA1C and r["VALUE"])
        diagnosis = dict(tables["conditions"][1][0])
        observations, conditions = tables["observations"][1], tables["conditions"][1]

        cases = [   # (what we inject, table, row, expected rule)
            ("HbA1c of 48 labelled %, really mmol/mol", observations, lab | {"VALUE": "48", "UNITS": "%"}, "implausible_value"),
            ("HbA1c in an unknown unit", observations, lab | {"UNITS": "furlongs"}, "unknown_unit"),
            ("Lab result that is a word", observations, lab | {"VALUE": "pending"}, "non_numeric_value"),
            ("Lab dated 30 February", observations, lab | {"DATE": "2015-02-30T08:00:00Z"}, "bad_event_date"),
            ("Diagnosis dated in 2999", conditions, diagnosis | {"START": "2999-01-01"}, "future_date"),
            ("Diagnosis dated 1801, before birth", conditions, diagnosis | {"START": "1801-01-01"}, "before_birth"),
            ("Diagnosis for a patient who does not exist", conditions, diagnosis | {"PATIENT": "nobody-000"}, "unknown_patient"),
        ]
        expected = {}
        for label, rows, row, rule in cases:
            rows.append(row)
            expected[label] = ("observations" if rows is observations else "conditions", len(rows) + 1, rule)
        observations.append(lab | {"VALUE": "48", "UNITS": "mmol/mol"})        # correct unit, must be converted
        _write(tables, broken)
        with (broken / "conditions.csv").open("a", encoding="utf-8") as f:
            f.write('2015-01-01,this row,is short\n2015-01-01,"quote never closed,a,b,c,d\n')
        expected["Row with missing columns"] = ("conditions", len(conditions) + 2, "malformed_row")
        expected["Row with a quote that never closes"] = ("conditions", len(conditions) + 3, "malformed_row")

        report = run(broken, out, key_file, as_of)
        with (out / "rejected_rows.csv").open(encoding="utf-8") as f:
            ledger = {(r["file"], int(r["source_line"])): r["rule"] for r in csv.DictReader(f)}
        for label, (file, row, rule) in expected.items():
            got = ledger.get((file, row), "ACCEPTED")
            results.append((label, f"rejected: {got}" if got != "ACCEPTED" else got, got == rule))
        converted = sum(c["rows"] for c in report["changed"] if c["rule"] == "unit_converted")
        results.append(("HbA1c of 48 mmol/mol", "converted to 6.5 %" if converted else "not converted", converted >= 1))

        app = create_app(out)
        client = TestClient(app)
        with duckdb.connect(str(out / "clinical.duckdb"), read_only=True) as con:
            person = con.execute("SELECT patient_id FROM patients LIMIT 1").fetchone()[0]
        for label, params, want in (
            ("Query naming one patient", {"patient_id": person}, 422),
            ("Query matching almost nobody", {"lab": HBA1C, "op": "gt", "value": 24.9}, 403),
            ("SQL hidden in a drug name", {"drug": "x') OR 1=1 --"}, 403),
        ):
            response = client.get("/v1/count", params=params)
            results.append((label, f"refused with HTTP {response.status_code}", response.status_code == want))
        client.get("/v1/count", params={"diagnosis": TYPE_2_DIABETES})
        results.append(_difference_attack(client))
        app.state.close()                       # Windows cannot delete a file that is still open

    print(f"\n{'':6}{'bad input':<46}response")
    for label, response, ok in results:
        print(f"{'PASS' if ok else 'FAIL':<6}{label:<46}{response}")
    return 0 if all(ok for *_, ok in results) else 1


def _difference_attack(client):
    """Raise the HbA1c limit in tiny steps. Unprotected, neighbouring counts differ by one patient."""
    shown = []
    for step in range(40, 100):
        r = client.get("/v1/count", params={"lab": HBA1C, "op": "gt", "value": step / 10})
        if r.status_code == 200:
            shown.append(r.json()["count"])
    gaps = [abs(a - b) for i, a in enumerate(shown) for b in shown[:i] if a != b]
    smallest = min(gaps, default=None)
    ok = smallest is None or smallest >= 10
    return "60 queries, each slightly narrower", f"{len(shown)} answered, no two differ by under 10" if ok else f"leaked a gap of {smallest}", ok
