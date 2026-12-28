"""Turn a prescription description into generic ingredient names.

"24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet" -> ("metformin",)
"Amoxicillin 250 MG / Clavulanate 125 MG Oral Tablet" -> ("amoxicillin", "clavulanate")
"""
import re

# Products whose description has a brand name and no ingredient.
BRANDS = {
    "jolivette": ("norethindrone",), "camila": ("norethindrone",), "errin": ("norethindrone",),
    "yaz": ("drospirenone", "ethinyl estradiol"),
    "natazia": ("dienogest", "estradiol valerate"),
    "seasonique": ("ethinyl estradiol", "levonorgestrel"),
    "levora": ("ethinyl estradiol", "levonorgestrel"),
    "trinessa": ("ethinyl estradiol", "norgestimate"),
    "mirena": ("levonorgestrel",), "kyleena": ("levonorgestrel",),
    "liletta": ("levonorgestrel",), "skyla": ("levonorgestrel",),
    "nexplanon": ("etonogestrel",), "implanon": ("etonogestrel",),
    "nuvaring": ("ethinyl estradiol", "etonogestrel"),
    "ortho tri-cyclen": ("ethinyl estradiol", "norgestimate"),
    "norinyl": ("mestranol", "norethindrone"),
    "estrostep": ("ethinyl estradiol", "norethindrone"),
    "verzenio": ("abemaciclib",), "pulmozyme": ("dornase alfa",),
}
SYNONYMS = {"simvistatin": "simvastatin", "paracetamol": "acetaminophen",
            "regular insulin, human": "insulin human", "regular insulin human": "insulin human",
            "salbutamol": "albuterol", "amiodarone hydrocholoride": "amiodarone",      # misspelt in the data
            "nitrofurantoin macrocrystals": "nitrofurantoin", "heparin porcine": "heparin",
            "cyclosporine modified": "cyclosporine", "ferrous": "ferrous sulfate"}
SALTS = ("hydrochloride|hcl|sodium|potassium|calcium|succinate|tartrate|maleate|besylate|fumarate|"
         "sulfate|phosphate|acetate|citrate|mesylate|bromide|propionate|furoate|monohydrate|"
         "bitartrate|hydrobromide|trihydrate|disodium")

_PREFIX = re.compile(r"^(?:nda\d+|abuse-deterrent)\s+")
_BRACKET = re.compile(r"\[[^\]]*\]|\{|\}")
_LEADING_AMOUNT = re.compile(r"^(?:\d[\d.,]*\s*(?:hr|ml|actuat|mg|day)\s+)+")
_STRENGTH = re.compile(r"\s\d[\d.,]*\s*(?:mg|mcg|ug|ml|unt|meq|g|actuat|hr|day|%).*$")
_FORM = re.compile(r"\s(?:oral|injectable|injection|topical|transdermal|prefilled|metered|nasal|"
                   r"ophthalmic|inhalant|pack|patch|tablet|capsule|cream|solution|suspension)\b.*$")
_SALT = re.compile(rf"\s(?:{SALTS})\b")


def ingredients(description: str) -> tuple[str, ...]:
    """Generic ingredient names in alphabetical order. Empty if the text is blank."""
    text = _PREFIX.sub("", " ".join((description or "").lower().split()))
    for brand, generic in BRANDS.items():
        if re.search(rf"\b{brand}\b", text):
            return generic
    text = _BRACKET.sub(" ", text)
    names = set()
    for part in re.split(r"\s/\s", text):
        part = _LEADING_AMOUNT.sub("", part.strip(" ()"))
        part = _FORM.sub("", _STRENGTH.sub("", part)).strip()
        # "potassium chloride" is the drug itself, so only strip a salt that follows a name
        part = _SALT.sub("", part).strip(" ,")
        names |= {SYNONYMS.get(name, name) for name in part.split("/") if name}      # "Acetaminophen/Hydrocodone"
    return tuple(sorted(names))
