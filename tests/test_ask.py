"""Plain-English questions: read completely, or not answered."""
import pytest

from cdp.ask import LAB_NAMES, NotUnderstood, understand

WORDS = {"diagnosis": {"diabetes": "44054006", "prediabetes": "15777000", "hypertension": "59621000",
                       "myocardial infarction": "22298006"},
         "drug": {"metformin": "metformin", "warfarin": "warfarin", "acetaminophen": "acetaminophen"}, "lab": LAB_NAMES}
RESEARCH = dict(diagnosis="44054006", drug="metformin", min_age_at_drug=18, lab="4548-4", op="gt", value=5.7,
                lab_after_drug=True)


@pytest.mark.parametrize("question, query", [
    ("How many diabetics take metformin?", dict(diagnosis="44054006", drug="metformin")),
    ("patients with high blood pressure", dict(diagnosis="59621000")),
    ("how many people had a heart attack", dict(diagnosis="22298006")),
    ("who takes paracetamol", dict(drug="acetaminophen")),
    ("people with prediabetes", dict(diagnosis="15777000")),
    ("HbA1c below 6.5%", dict(lab="4548-4", op="lt", value=6.5)),
    ("adults on metformin", dict(drug="metformin", min_age_at_drug=18)),
    ("patients over 60 on metformin", dict(drug="metformin", min_age_at_drug=61)),
    ("How many adults with diabetes had HbA1c above 5.7 after starting metformin?", RESEARCH),
    # the brief's own wording
    ("How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one "
     "HbA1c above 5.7% after their first metformin date?", RESEARCH),
])
def test_understood(question, query):
    assert understand(question, WORDS) == query


@pytest.mark.parametrize("question", [
    "is Asha diabetic?",                             # a person's name
    "diabetics not on metformin",                    # skipping "not" would give the opposite answer
    "diabetes or hypertension",
    "metformin and warfarin",                        # two drugs
    "HbA1c above 5.7 before metformin",
    "diabetics on metfromin",                        # a typo is never guessed
    "patients over 60 with diabetes",                # age without a drug
    "how many patients", "",
])
def test_not_answered(question):
    with pytest.raises(NotUnderstood):
        understand(question, WORDS)
