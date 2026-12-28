# Mini Clinical Data Platform

Turns raw patient records into one clean, private dataset that researchers can question, without anyone being able to find a single person in it. Dumroo Hackathon 2026, Problem 3.

**Research answer: 66 patients.** A second program that reads the raw files in a different way also gives 66.

**[Live demo](https://varshithareddyallu.github.io/mini-clinical-data-platform/)** (try to expose someone, then switch the guard on) | [One-page write-up](WRITEUP.md) | [AI log](AI_LOG.md)

## Results on the full dataset

| What | Result |
|---|---|
| Rows processed | 1,891,032 in about 10 seconds on a MacBook Air |
| Rows removed | 1,249, all exact repeats, each logged with its line number |
| Lab rows whose unit label was corrected or aligned | 27,443, values unchanged |
| Real identifiers found in the output | 0 of 244,966 searched for |
| Small groups exposed in a 713-question attack | 62 if only counts under 10 are refused, 0 with this guard |
| Automated tests | 102 |

## What the brief asked for, and where it is

| Requirement | Where |
|---|---|
| Ingestion, with every rejected row recorded | `cdp/ingest.py`, `out/rejected_rows.csv` |
| Normalization: dates, drug names, units, repeats, blanks | `cdp/normalize.py`, `cdp/drugs.py`, rules in `cdp/config.py` |
| Privacy: stable made-up IDs, no identifying detail in outputs | `cdp/privacy.py` |
| Query API: counts only, refuses under 10 | `cdp/api.py`, `cdp/guard.py` |
| Several queries that together reveal one person | Explained in `WRITEUP.md`, and also built in `cdp/guard.py` |
| Bad inputs (14 of them) | `python -m cdp bad-inputs` |
| Bonus: date shifting | `cdp/privacy.py`, checked in `cdp/question.py` |
| Bonus: own features | Unit detective (`cdp/units.py`), plain-English questions (`cdp/ask.py`), self-attack (`cdp/attack.py`) |

## Set up (Python 3.10 or newer)

    python3 -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt

## Run

    python -m cdp run --data path/to/coherent-clinical-data-csv

The folder can be any folder with the same four files. The full dataset needs about 2 GB of memory.
This prints the research answer and writes to `out/`:

| File | What it is |
|---|---|
| `clinical.duckdb` | the private dataset: made-up IDs, shifted dates |
| `rejected_rows.csv` | every rejected row, by file and line number, with the reason |
| `report.json` | everything printed on screen |

    python -m cdp bad-inputs --data path/to/folder    # break a sample on purpose, show each response
    python -m cdp attack                              # try to break our own privacy, compare three guards
    python -m cdp ask "how many diabetics take metformin"
    python -m cdp serve                               # API at http://127.0.0.1:8000/docs
    python -m pytest                                  # rule tests, no patient data needed

The research question through the API:

    curl "http://127.0.0.1:8000/v1/count?diagnosis=44054006&drug=metformin&min_age_at_drug=18&lab=4548-4&op=gt&value=5.7&lab_after_drug=true"

## How it fits together

    ingest.py     read each line; broken lines go to the ledger
    normalize.py  dates, units, drug names, repeats, blanks; one reason per rejected row
    privacy.py    made-up IDs, date shifting, leak scan
    question.py   the research question, a second independent answer, and the sensitivity report
    guard.py      decides whether a count may be shown
    attack.py     attacks the API using only allowed questions
    api.py        counts only
    ask.py        turns a plain-English question into an API query, or says it cannot
    units.py      warns when a unit label does not fit its values
    config.py     every rule, limit and unit conversion in one place

## The secret key

Made-up IDs depend on a key, created on the first run in `.secrets/cdp.key` (ignored by git) or read
from the `CDP_KEY` environment variable. Keep the key to keep the same IDs. Never share it.

## Data

Coherent Data Set, MITRE, CC BY 4.0. All patients are synthetic. The data is not in this repository.
