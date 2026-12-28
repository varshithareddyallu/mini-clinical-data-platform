"""Ask for a count in plain English: python -m cdp ask "how many diabetics take metformin"

There is no AI model here, on purpose. A model can misread a question and still
sound sure. This reads the question with fixed rules, shows how it understood it,
and gives no count if even one word is left over that it did not understand.

The count itself comes from the same API and the same privacy guard as every other query.
"""
import re
from difflib import get_close_matches
from pathlib import Path

import duckdb

from .config import HBA1C, MIN_CELL, TYPE_2_DIABETES

# Everyday words -> the name used in the data. Only add a phrase that means exactly the same thing:
# "blood thinner" would be wrong for "warfarin", because clopidogrel is one too.
ALIASES = {
    "type 2 diabetes": "diabetes", "diabetic": "diabetes", "high blood pressure": "hypertension",
    "heart attack": "myocardial infarction", "paracetamol": "acetaminophen",
}
LAB_NAMES = {"hba1c": HBA1C, "a1c": HBA1C, "hemoglobin a1c": HBA1C}

COMPARISONS = {
    "gte": ["at least", ">="], "lte": ["at most", "<="],
    "gt": ["above", "over", "greater than", "higher than", "more than", ">"],
    "lt": ["below", "under", "less than", "lower than", "<"],
}
SYMBOLS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}

# Words that carry no condition. "not", "or" and "before" are left out on purpose: they change the
# meaning in ways the API cannot express, so they must stop the question instead of being skipped.
FILLER = set("""a all an and any are at aged count date did do does dose ever first given had has have having how
in is least many me number of old on one patient patients people person prescribed result results show started
taken take takes taking test tests the their them there they to was were what when which who whose with year
years""".split())


class NotUnderstood(Exception):
    """The question could not be read completely, so it is not answered."""


def load_vocabulary(con) -> dict[str, dict[str, str]]:
    """Names in this dataset -> code. Names held by under 10 patients are left out, so that
    'I do not know this word' cannot be used to find out that a rare condition is present."""
    def names(sql):
        found = {}
        for name, code in con.execute(f"{sql} GROUP BY 1, 2 HAVING count(DISTINCT patient_id) >= {MIN_CELL}").fetchall():
            found.setdefault(re.sub(r"\s*[(\[].*?[)\]]", "", name).strip().lower(), set()).add(code)
        return {name: codes.pop() for name, codes in found.items() if name and len(codes) == 1}

    return {
        "diagnosis": names("SELECT description, code FROM conditions"),
        "drug": names("SELECT drug, drug FROM (SELECT patient_id, unnest(ingredients) AS drug FROM medications)"),
        "lab": names("SELECT description, code FROM observations WHERE value_num IS NOT NULL") | LAB_NAMES,
    }


def any_of(words) -> str:
    """A pattern matching any of the words, longest first so 'type 2 diabetes' beats 'diabetes'."""
    return "(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + ")"


def understand(question: str, vocabulary: dict[str, dict[str, str]]) -> dict:
    """Turn a question into API parameters, or raise NotUnderstood."""
    text = " " + re.sub(r"[?,!;]|\.(?!\d)", " ", question.lower()) + " "
    query = {}

    def take(pattern):
        """Find a pattern and cut it out, so that at the end only unknown words remain."""
        nonlocal text
        match = re.search(rf"(?<!\w){pattern}(?!\w)", text)
        if match:
            text = text[:match.start()] + " " + text[match.end():]
        return match

    def put(key, value):
        if query.setdefault(key, value) != value:
            raise NotUnderstood(f"I can only use one {key.replace('_', ' ')} at a time.")

    def name_of(kind):
        known = vocabulary[kind]
        return any_of([*known, *(a for a, name in ALIASES.items() if name in known)])

    def code_of(kind, name):
        return vocabulary[kind].get(name) or vocabulary[kind][ALIASES[name]]

    for op, words in COMPARISONS.items():                       # "HbA1c above 5.7%"
        while m := take(rf"{name_of('lab')}s?\s+(?:is |was |of )?{any_of(words)}\s*(\d+(?:\.\d+)?)\s*%?"):
            put("lab", code_of("lab", m[1]))
            put("op", op)
            put("value", float(m[3]))

    if m := take(r"(?:at least )?(\d+)\s*(?:years? old )?(?:\+|(?:or|and) (?:over|older|above))"):     # "18 or over"
        put("min_age_at_drug", int(m[1]))
    elif m := take(r"(?:over|older than|above) (?:the age of )?(\d+)"):                                # "over 18"
        put("min_age_at_drug", int(m[1]) + 1)
    elif take("adults?"):
        put("min_age_at_drug", 18)

    while m := take(rf"after (?:their |the )?(?:first |starting |start of |taking )?{name_of('drug')}"):
        put("drug", code_of("drug", m[1]))
        put("lab_after_drug", True)
    for kind in ("diagnosis", "drug", "lab"):
        while m := take(rf"{name_of(kind)}s?"):
            put(kind, code_of(kind, m[1]))

    unknown = [w for w in re.findall(r"[^\s%]+", text) if w not in FILLER]
    if unknown:
        known = [*ALIASES, *(name for names in vocabulary.values() for name in names)]
        close = {w: get_close_matches(w, known, n=1, cutoff=0.8) for w in unknown}
        hints = "".join(f" Did you mean '{c[0]}'?" for c in close.values() if c)
        raise NotUnderstood(f"I did not understand: {', '.join(unknown)}.{hints} "
                            "I give no count, because a guess could answer a different question.")
    if not query:
        raise NotUnderstood("Name a diagnosis, a drug or a lab test.")
    if "min_age_at_drug" in query and "drug" not in query:
        raise NotUnderstood("Age is measured at the first dose of a drug, so please name a drug too.")
    if query.get("lab_after_drug") and "lab" not in query:
        raise NotUnderstood("Please say which lab test should come after the drug.")
    return query


def in_words(query: dict, vocabulary: dict[str, dict[str, str]]) -> str:
    """Say back what will be counted, so the person can check it."""
    def name(kind):
        return min((n for n, code in vocabulary[kind].items() if code == query[kind]), key=len)

    parts = []
    if "diagnosis" in query:
        parts.append("type 2 diabetes" if query["diagnosis"] == TYPE_2_DIABETES else name("diagnosis"))
    if "drug" in query:
        parts.append(f"took {query['drug']}")
    if "min_age_at_drug" in query:
        parts.append(f"was {query['min_age_at_drug']} or over at the first dose")
    if "lab" in query:
        lab = "HbA1c" if query["lab"] == HBA1C else name("lab")
        lab += f" {SYMBOLS[query['op']]} {query['value']:g}" if "op" in query else " test on record"
        parts.append(lab + (" on a later day than the first dose" if query.get("lab_after_drug") else ""))
    return " AND ".join(parts)


def main(out: Path, question: str | None) -> int:
    from fastapi.testclient import TestClient

    from .api import create_app
    client = TestClient(create_app(out))
    with duckdb.connect(str(out / "clinical.duckdb"), read_only=True) as con:
        vocabulary = load_vocabulary(con)

    def answer(text):
        try:
            query = understand(text, vocabulary)
        except NotUnderstood as e:
            print(f"  {e}\n")
            return
        print(f"  I understood: {in_words(query, vocabulary)}")
        response = client.get("/v1/count", params=query)
        body = response.json()
        print(f"  Patients: {body['count']}\n" if response.status_code == 200 else f"  Refused. {body['detail']}\n")

    if question:
        answer(question)
        return 0
    print("Ask for a count, or press Enter to stop.")
    while text := input("> ").strip():
        answer(text)
    return 0
