"""Run every step in order and write the report."""
import csv
import json
import time
from datetime import date
from pathlib import Path

import duckdb

from . import ingest, normalize, privacy, question, units
from .config import RULES


class CheckFailed(Exception):
    """A safety check failed, so the output was withdrawn."""


def run(folder: Path, out: Path, key_file: Path, as_of: date) -> dict:
    started = time.time()
    out.mkdir(parents=True, exist_ok=True)
    database = out / "clinical.duckdb"
    # In memory, with spilling to temporary files switched off, so raw data is never copied to disk.
    con = duckdb.connect(config={"temp_directory": ""})

    counts = ingest.load(con, folder)
    changes = normalize.normalize(con, as_of)
    for name, c in counts.items():
        c["kept"] = con.execute(f"SELECT count(*) FROM clean_{name}").fetchone()[0]
        c["rejected"] = con.execute("SELECT count(*) FROM ledger WHERE file = ?", [name]).fetchone()[0]
        c["balances"] = c["in_file"] == c["kept"] + c["rejected"]
    rejected = con.execute("SELECT file, rule, count(*) FROM ledger GROUP BY ALL ORDER BY 1, 3 DESC, 2").fetchall()

    privacy.publish(con, privacy.load_key(key_file), database)
    with duckdb.connect(str(database), read_only=True) as pub:
        answer = len(question.cohort(pub))
        variants = question.sensitivity(pub, *question.new_guard(pub))
    try:
        independent = question.independent_answer(folder)
    except (ValueError, KeyError, TypeError) as e:     # it has no cleaning, so dirty rows can stop it
        independent = f"could not run on uncleaned data ({type(e).__name__})"

    report = {
        "question": question.QUESTION, "answer": question.few(answer), "independent_answer":
            question.few(independent) if isinstance(independent, int) else independent,
        "answers_agree": independent == answer, "as_of": str(as_of),
        "files": counts,
        "rejected": [{"file": f, "rule": r, "rows": n, "reason": RULES[r]} for f, r, n in rejected],
        "changed": [{"file": f, "rule": r, "rows": n, "what": RULES[r]}
                    for f, rules in changes.items() for r, n in rules.items()],
        "unit_check": units.inspect(con),
        "sensitivity": variants, "shift_proof": question.shift_proof(con),
    }
    ledger = out / "rejected_rows.csv"
    with ledger.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["file", "source_line", "rule", "reason"])
        writer.writerows((a, b, r, RULES[r]) for a, b, r in
                         con.execute("SELECT * FROM ledger ORDER BY file, source_line").fetchall())
    report_file = out / "report.json"
    report_file.write_text(json.dumps(report, indent=2))
    report["leak_scan"] = privacy.scan_for_leaks(con, database, [ledger, report_file])
    report["seconds"] = round(time.time() - started, 1)
    con.close()

    if report["leak_scan"]["leaks"] or not all(c["balances"] for c in counts.values()):
        for path in (database, ledger, report_file):
            path.unlink(missing_ok=True)
        raise CheckFailed(f"Output withdrawn. Leaks: {report['leak_scan']['leaks']}; counts: {counts}")
    report_file.write_text(json.dumps(report, indent=2))
    return report


def changes(v: dict) -> str:
    return "(difference too small to show)" if v["answer"] == "withheld" else f"(+{v['patients_added']}, -{v['patients_removed']})"


def summary(report: dict) -> str:
    lines = [f"\nANSWER: {report['answer']}", f"  {report['question']}",
             f"  Independent check: {report['independent_answer']} "
             f"({'agrees' if report['answers_agree'] else 'DIFFERS'})", "\nROWS"]
    lines.append(f"  {'file':<14}{'in file':>12}{'kept':>12}{'rejected':>12}  balances")
    for name, c in report["files"].items():
        lines.append(f"  {name:<14}{c['in_file']:>12,}{c['kept']:>12,}{c['rejected']:>12,}  {'yes' if c['balances'] else 'NO'}")
    for title, key, text in (("REJECTED", "rejected", "reason"), ("CHANGED", "changed", "what")):
        lines.append(f"\n{title}")
        lines += [f"  {r['file']:<14}{r['rows']:>10,}  {r['rule']}: {r[text]}" for r in report[key]] or ["  none"]
    lines += ["\nUNIT DETECTIVE (do the labels fit the values?)", *units.describe(report["unit_check"])]
    lines.append("\nWHAT IF WE HAD DECIDED DIFFERENTLY?")
    lines += [f"  {str(v['answer']):>9}  {changes(v)}  {v['decision']}" for v in report["sensitivity"]]
    p, s = report["shift_proof"], report["leak_scan"]
    lines.append(f"\nDATE SHIFT  {p['trials']} random shifts of all metformin patients: recalculating age from shifted "
                 f"dates changed someone's adult status in {p['trials_where_recalculated_age_changes_an_adult']} of them; stored ages: 0")
    lines.append(f"LEAK SCAN   {s['identifiers_checked']:,} real identifiers searched for in {s['columns_scanned']} columns "
                 f"and {s['files_scanned']} files: {len(s['leaks'])} found")
    lines.append(f"Finished in {report['seconds']} s")
    return "\n".join(lines)
