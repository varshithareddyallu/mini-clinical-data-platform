"""Rules and constants. Anything a reviewer might want to argue with lives here."""

MIN_CELL = 10                      # never publish a patient count below this
MAX_ANSWERS = 100                  # distinct answers given per dataset, after which only repeats are answered
SHIFT_DAYS = (30, 1095)            # each patient's dates move back by 30..1095 days

# Columns the pipeline needs. Extra columns are allowed; missing ones stop the run.
REQUIRED_COLUMNS = {
    "patients": ["Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "FIRST",
                 "LAST", "MAIDEN", "MARITAL", "RACE", "ETHNICITY", "GENDER", "ADDRESS", "STATE"],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}

TYPE_2_DIABETES = "44054006"       # SNOMED
PREDIABETES = "15777000"           # SNOMED, used only in the sensitivity report
HBA1C = "4548-4"                   # LOINC

# (LOINC, unit as written in lower case) -> (unit we store, factor, offset)
UNIT_CONVERSIONS = {
    ("4548-4", "mmol/mol"): ("%", 0.09148, 2.152),        # IFCC to NGSP master equation
    ("2339-0", "mmol/l"): ("mg/dL", 18.016, 0.0),         # glucose
    ("2345-7", "mmol/l"): ("mg/dL", 18.016, 0.0),
    ("2093-3", "mmol/l"): ("mg/dL", 38.67, 0.0),          # total cholesterol
    ("2085-9", "mmol/l"): ("mg/dL", 38.67, 0.0),          # HDL
    ("18262-6", "mmol/l"): ("mg/dL", 38.67, 0.0),         # LDL
    ("2571-8", "mmol/l"): ("mg/dL", 88.57, 0.0),          # triglycerides
    ("38483-4", "umol/l"): ("mg/dL", 1 / 88.42, 0.0),     # creatinine
    ("2160-0", "umol/l"): ("mg/dL", 1 / 88.42, 0.0),
    ("29463-7", "lb"): ("kg", 0.45359237, 0.0),           # body weight
    ("8302-2", "in"): ("cm", 2.54, 0.0),                  # body height
    ("8302-2", "m"): ("cm", 100.0, 0.0),
    # Same value, different label (factor 1). Found in the real data.
    ("1742-6", "[iu]/l"): ("U/L", 1.0, 0.0),              # ALT: two spellings of one unit
    ("1920-8", "[iu]/l"): ("U/L", 1.0, 0.0),              # AST
    ("6768-6", "[iu]/l"): ("U/L", 1.0, 0.0),              # alkaline phosphatase
    ("33914-3", "ml/min"): ("mL/min/{1.73_m2}", 1.0, 0.0),  # eGFR: defined per 1.73 m2
    ("10834-0", "g/l"): ("g/dL", 1.0, 0.0),               # globulin: labelled g/L, values are g/dL sized
}

# Values outside these limits are not survivable or not physical, so they are
# almost certainly in the wrong unit. (LOINC -> low, high, in the stored unit)
PLAUSIBLE_RANGE = {
    "4548-4": (2.0, 25.0),
    "2339-0": (5.0, 3000.0),
    "2345-7": (5.0, 3000.0),
    "29463-7": (0.2, 700.0),
    "8302-2": (15.0, 280.0),
    "10834-0": (0.5, 12.0),        # a genuine g/L value (20 to 35) falls outside, so it is caught
}

RULES = {
    # rejected rows
    "malformed_row": "Wrong number of columns, an unclosed quote, or text that is not UTF-8",
    "empty_line": "Line has nothing on it",
    "blank_patient_id": "No patient ID, so the row cannot be linked to anyone",
    "duplicate_patient_id": "Patient ID already seen; the first record is kept",
    "bad_birth_date": "Birth date is blank, not a real date, or in the future",
    "unknown_patient": "Patient ID does not exist in patients.csv",
    "patient_was_rejected": "Patient exists in patients.csv but that record was rejected",
    "blank_code": "No diagnosis or test code (for drugs: neither a code nor a name)",
    "bad_event_date": "Event date is blank or not a real calendar date",
    "future_date": "Event date is later than the run's as-of date",
    "before_birth": "Event is dated before the patient was born",
    "blank_value": "Test result is blank",
    "non_numeric_value": "Result is marked numeric but is not a number",
    "unknown_unit": "Unit differs from the stored unit and no conversion is defined",
    "implausible_value": "Value is outside physical limits, probably a wrong unit",
    "exact_duplicate": "Every column matches an earlier row",
    # rows kept but changed
    "timestamp_to_date": "Time of day dropped, calendar date kept as written",
    "drug_name_to_generic": "Drug description reduced to its generic ingredient names",
    "unit_converted": "Value converted, or unit relabelled, to the stored unit for that test",    "unit_spelling": "Unit spelling aligned, value unchanged",
    "bad_stop_date": "End date was not a real date or came before the start; set to blank",
    "blank_stop_date": "No end date; kept as blank, meaning ongoing or not recorded",
    "bad_death_date": "Death date was not a real date or came before birth; set to blank",
}
