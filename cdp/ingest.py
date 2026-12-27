"""Load the four CSV files as text, line by line. Nothing is interpreted, nothing is lost.

DuckDB's own CSV reader is faster, but one unclosed quote makes it swallow every
row that follows without reporting them. Here each line stands alone, so a broken
line costs exactly one row and is recorded.
"""
import csv
from pathlib import Path

import duckdb
import pyarrow as pa

from .config import REQUIRED_COLUMNS

CHUNK = 100_000


class InputError(Exception):
    """The folder cannot be processed at all (missing file or column)."""


def read_header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [c.strip() for c in next(csv.reader(f), [])]


def check_folder(folder: Path) -> dict[str, list[str]]:
    """Return each file's header, or explain exactly what is missing."""
    problems, headers = [], {}
    for name, required in REQUIRED_COLUMNS.items():
        path = folder / f"{name}.csv"
        if not path.is_file():
            problems.append(f"{name}.csv is missing")
            continue
        headers[name] = read_header(path)
        missing = [c for c in required if c not in headers[name]]
        if missing:
            problems.append(f"{name}.csv has no column {', '.join(missing)}")
    if problems:
        raise InputError(f"Cannot use {folder}: " + "; ".join(problems))
    return headers


def parse_line(line: bytes, width: int) -> list[str] | None:
    """The line's fields, or None if it is not a well-formed row of this file."""
    try:
        text = line.decode("utf-8")
        fields = next(csv.reader([text], strict=True)) if '"' in text else text.split(",")
    except (UnicodeDecodeError, csv.Error):
        return None
    return fields if len(fields) == width else None


def load(con: duckdb.DuckDBPyConnection, folder: Path) -> dict[str, dict[str, int]]:
    """Create raw_<name> tables plus the ledger, and return row counts per file.

    source_line is the line number in the original file, so anyone allowed to open
    that file can find a rejected row, while the ledger never repeats patient data.
    """
    headers = check_folder(folder)
    con.execute("CREATE TABLE ledger (file VARCHAR, source_line BIGINT, rule VARCHAR)")
    counts = {}
    for name, header in headers.items():
        columns = ["source_line", *header]
        con.execute(f"CREATE TABLE raw_{name} (source_line BIGINT, " + ", ".join(f'"{c}" VARCHAR' for c in header) + ")")
        good, bad, number = [], [], 1

        def save():
            if good:
                chunk = pa.table([pa.array(c) for c in zip(*good)], names=columns)
                con.register("chunk", chunk)
                con.execute(f"INSERT INTO raw_{name} SELECT * FROM chunk")
                con.unregister("chunk")
                good.clear()

        with (folder / f"{name}.csv").open("rb") as f:
            next(f)
            for number, line in enumerate(f, start=2):
                line = line.rstrip(b"\r\n")
                fields = parse_line(line, len(header)) if line else None
                if fields:
                    good.append((number, *fields))
                    if len(good) == CHUNK:
                        save()
                else:
                    bad.append((name, number, "malformed_row" if line else "empty_line"))
        save()
        if bad:
            con.executemany("INSERT INTO ledger VALUES (?, ?, ?)", bad)
        counts[name] = {"in_file": number - 1}
    return counts
