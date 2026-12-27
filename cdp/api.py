"""Counts-only query API. No endpoint returns a row about a patient."""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

import duckdb
import numpy as np
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import MIN_CELL
from .question import new_guard, sensitivity

OPERATORS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "eq": "="}


class CountQuery(BaseModel):
    """Conditions are combined with AND. Any other parameter, such as patient_id, is an error."""
    model_config = ConfigDict(extra="forbid")

    diagnosis: str | None = Field(None, description="SNOMED code, e.g. 44054006")
    drug: str | None = Field(None, description="Generic drug name, e.g. metformin")
    lab: str | None = Field(None, description="LOINC code, e.g. 4548-4")
    op: Literal["gt", "gte", "lt", "lte", "eq"] | None = None
    value: float | None = Field(None, allow_inf_nan=False)
    lab_after_drug: bool = Field(False, description="Only labs on a later day than the first dose")
    min_age_at_drug: int | None = Field(None, ge=0, le=89, description="Age in years at the first dose")

    @model_validator(mode="after")
    def parts_belong_together(self):
        if (self.op is None) != (self.value is None):
            raise ValueError("op and value must be used together")
        if self.op and not self.lab:
            raise ValueError("op and value need a lab")
        if self.lab_after_drug and not (self.lab and self.drug):
            raise ValueError("lab_after_drug needs both a lab and a drug")
        if self.min_age_at_drug is not None and not self.drug:
            raise ValueError("min_age_at_drug needs a drug")
        return self


def find_group(con: duckdb.DuckDBPyConnection, q: CountQuery, position: dict[str, int]) -> np.ndarray:
    """Mark the matching patients True. All user input is passed as parameters."""
    where, params = ["true"], []
    first_dose = "(SELECT min(start_date) FROM medications m WHERE m.patient_id = p.patient_id AND list_contains(m.ingredients, ?))"
    if q.diagnosis:
        where.append("EXISTS (SELECT 1 FROM conditions c WHERE c.patient_id = p.patient_id AND c.code = ?)")
        params.append(q.diagnosis)
    if q.drug:
        where.append("""EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = p.patient_id
                        AND list_contains(m.ingredients, ?))""")
        params.append(q.drug.strip().lower())
    if q.min_age_at_drug is not None:
        where.append("""(SELECT min(age_at_start) FROM medications m WHERE m.patient_id = p.patient_id
                        AND list_contains(m.ingredients, ?)) >= ?""")
        params += [q.drug.strip().lower(), q.min_age_at_drug]
    if q.lab:
        lab = "o.patient_id = p.patient_id AND o.code = ?"
        params.append(q.lab)
        if q.op:
            lab += f" AND o.value_num {OPERATORS[q.op]} ?"
            params.append(q.value)
        if q.lab_after_drug:
            lab += f" AND o.event_date > {first_dose}"
            params.append(q.drug.strip().lower())
        where.append(f"EXISTS (SELECT 1 FROM observations o WHERE {lab})")
    rows = con.execute(f"SELECT p.patient_id FROM patients p WHERE {' AND '.join(where)}", params).fetchall()
    group = np.zeros(len(position), dtype=bool)
    group[[position[pid] for (pid,) in rows]] = True
    return group


def create_app(out: Path, make_guard=new_guard, keep_audit: bool = True) -> FastAPI:
    """The last two options exist only so that attack.py can test weaker guards from a clean start."""
    source = out / "clinical.duckdb"
    if not source.exists():
        raise SystemExit(f"No dataset in {out}. Run the pipeline first: python -m cdp run --data FOLDER")
    con = duckdb.connect(str(source), read_only=True)
    guard, position = make_guard(con)
    audit = out / f"query_audit_{source.stat().st_mtime_ns}.jsonl"

    # The guard must know everything already revealed: the published report, and answers
    # given before a restart.
    sensitivity(con, guard, position)
    if keep_audit and audit.exists():
        for line in audit.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if entry["allowed"]:
                guard.decide(find_group(con, CountQuery(**entry["query"]), position))

    app = FastAPI(title="Clinical count API", description=f"Counts only. Anything under {MIN_CELL} patients is refused.")

    @app.get("/v1/count")
    async def count(q: Annotated[CountQuery, Query()]):
        # async with no await: requests run one at a time, so two queries cannot race past the guard
        decision = guard.decide(find_group(con, q, position))
        query = q.model_dump(exclude_defaults=True)
        if keep_audit:
            with audit.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "query": query, "allowed": decision.allowed}) + "\n")
        if not decision.allowed:
            raise HTTPException(403, decision.reason)
        return {"count": decision.count, "query": query}

    @app.get("/v1/report")
    async def report():
        return json.loads((out / "report.json").read_text(encoding="utf-8"))

    app.state.close = con.close
    return app
