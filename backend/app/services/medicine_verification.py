from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata

from app.schemas.scanner import ExtractedIdentity, ExtractedIngredient, Outcome

RELEASES = {
    "ir": "immediate release", "xr": "extended release", "er": "extended release",
    "sr": "sustained release", "cr": "controlled release", "dr": "delayed release",
    "mr": "modified release", "pr": "prolonged release",
    "immediate": "immediate release", "extended": "extended release", "sustained": "sustained release",
    "controlled": "controlled release", "delayed": "delayed release", "modified": "modified release",
    "prolonged": "prolonged release",
}
FORMULATIONS = {
    "tablets": "tablet", "capsules": "capsule", "solutions": "solution",
    "suspensions": "suspension", "injections": "injection", "syrups": "syrup",
}
UNITS = {
    **dict.fromkeys(("mcg", "μg", "ug", "microgram", "micrograms"), ("mass", Decimal("0.001"))),
    **dict.fromkeys(("mg", "milligram", "milligrams"), ("mass", Decimal("1"))),
    **dict.fromkeys(("g", "gram", "grams"), ("mass", Decimal("1000"))),
    **dict.fromkeys(("ml", "milliliter", "milliliters", "millilitre", "millilitres"), ("volume", Decimal("1"))),
    **dict.fromkeys(("l", "liter", "liters", "litre", "litres"), ("volume", Decimal("1000"))),
    **dict.fromkeys(("iu", "international units", "international unit"), ("iu", Decimal("1"))),
}
NUMBER = r"(?:[0-9]+(?:[.,][0-9]+)?|\.[0-9]+)"
UNIT_PATTERN = "|".join(re.escape(unit) for unit in sorted(UNITS, key=len, reverse=True))
AMOUNT = re.compile(rf"(?<![\d.,])({NUMBER})\s*({UNIT_PATTERN})(?!\w)")


@dataclass(frozen=True)
class Comparison:
    status: Outcome
    reasons: list[str]


def _normalized(value: object) -> str:
    return unicodedata.normalize("NFKC", value).casefold() if isinstance(value, str) else ""


def _words(value: object) -> str:
    return " ".join(re.findall(r"[^\W\d_]+|[0-9]+(?:[.,][0-9]+)?", _normalized(value)))


def _contains(value: str | None, evidence: str | None, normalize=_words) -> bool:
    label = normalize(value)
    return bool(label and f" {label} " in f" {normalize(evidence)} ")


def retain_evidenced_fields(identity: ExtractedIdentity) -> ExtractedIdentity:
    def clear_unsupported(label, fields):
        return label.model_copy(update={
            field: None for field in fields
            if not label.evidence or not _contains(getattr(label, field), getattr(label.evidence, field))
        })

    product = clear_unsupported(identity, ("brand_name", "generic_label", "composition_text", "formulation", "manufacturer"))
    if product.ingredients is None:
        return product
    return product.model_copy(update={"ingredients": [
        clear_unsupported(item, ("name", "salt", "strength", "unit", "release_type"))
        for item in product.ingredients
    ]})


def _formulation(value: object) -> str:
    return " ".join(FORMULATIONS.get(word, word) for word in _words(value).split())


def _release(value: object) -> str:
    label = _words(value)
    return RELEASES.get(label, label)


def _quantity(value: object, unit: object) -> tuple[str, Decimal] | None:
    unit_info = UNITS.get(" ".join(_normalized(unit).split()))
    amount = str(value).strip()
    if unit_info is None or not re.fullmatch(NUMBER, amount) or len(amount) > 24:
        return None
    if "," in amount and len(amount.split(",")[1]) == 3 and amount.split(",")[0] != "0":
        return None  # A grouping separator and a decimal comma are indistinguishable here.
    dimension, factor = unit_info
    number = Decimal(amount.replace(",", "."))
    return (dimension, number * factor) if number > 0 else None


def _printed_quantity(ingredient: ExtractedIngredient) -> tuple[str, Decimal] | None:
    evidence = ingredient.evidence
    quantity = _quantity(ingredient.strength, ingredient.unit)
    if not evidence or not quantity or not evidence.strength or not evidence.unit:
        return None
    if _words(evidence.strength) != _words(evidence.unit):
        return None
    if not any(_contains(label, evidence.strength) for label in (ingredient.name, ingredient.salt)):
        return None
    printed_line = _normalized(evidence.strength)
    if "/" in printed_line or "%" in printed_line or re.search(r"\b(?:per|in|each)\s+(?:[0-9]+\s*)?(?:ml|l|mg|g)\b", printed_line):
        return None  # Do not compare a concentration to a simple amount.
    matches = AMOUNT.findall(printed_line)
    return quantity if len(matches) == 1 and _quantity(*matches[0]) == quantity else None


def compare_identity(expected: dict, observed: ExtractedIdentity, *, confirmed: bool) -> Comparison:
    if not confirmed:
        return Comparison("uncertain", ["The reference medicine identity has not been confirmed for this scan."])
    if observed.ambiguous_composition:
        return Comparison("uncertain", ["The image does not show one clear medicine composition."])
    mismatches: list[str] = []
    missing: list[str] = []
    evidence = observed.evidence

    for name, normalize, reason in (
        ("brand_name", _words, "brand"),
        ("formulation", _formulation, "formulation"),
    ):
        expected_value, visible = normalize(expected.get(name)), getattr(observed, name)
        if not expected_value or not evidence or not _contains(visible, getattr(evidence, name), normalize):
            missing.append(f"The {reason} is missing or lacks printed evidence.")
        elif expected_value != normalize(visible):
            mismatches.append(f"The printed {reason} differs from the registered medicine.")

    registered = expected.get("ingredients") or []
    if not isinstance(registered, list) or any(not isinstance(item, dict) for item in registered):
        registered = []
    expected_by_name = {_words(item.get("name") or item.get("salt")): item for item in registered}
    if not registered or "" in expected_by_name or len(expected_by_name) != len(registered):
        missing.append("The registered active ingredient list is incomplete or ambiguous.")
    else:
        observed_by_name: dict[str, ExtractedIngredient] = {}
        duplicates: set[str] = set()
        for item in observed.ingredients or []:
            proof = item.evidence
            name = _words(item.name) if proof and _contains(item.name, proof.name) else ""
            salt = _words(item.salt) if proof and _contains(item.salt, proof.salt) else ""
            if salt in expected_by_name and not expected_by_name[salt].get("name"):
                name = salt
            if not name:
                missing.append("An active ingredient lacks readable printed evidence.")
            elif name in observed_by_name:
                duplicates.add(name)
                missing.append("The label lists an active ingredient more than once.")
            else:
                observed_by_name[name] = item
        if observed_by_name.keys() - expected_by_name.keys():
            mismatches.append("The printed label lists an active ingredient outside the registered set.")
        if expected_by_name.keys() - observed_by_name.keys():
            missing.append("The printed label does not support every registered active ingredient.")

        for name in sorted((expected_by_name.keys() & observed_by_name.keys()) - duplicates):
            expected_item, observed_item = expected_by_name[name], observed_by_name[name]
            proof = observed_item.evidence
            if expected_item.get("salt") or observed_item.salt:
                if not expected_item.get("salt") or not _contains(observed_item.salt, proof.salt):
                    missing.append("An ingredient salt is missing or lacks printed evidence.")
                elif _words(expected_item["salt"]) != _words(observed_item.salt):
                    mismatches.append("A printed ingredient salt differs.")

            strength = _quantity(expected_item.get("strength"), expected_item.get("unit"))
            printed = _printed_quantity(observed_item)
            if strength is None or printed is None:
                missing.append("An ingredient strength or unit is missing, ambiguous, or unsupported.")
            elif strength != printed:
                mismatches.append("A printed ingredient strength or unit differs.")

            release = _release(expected_item.get("release_type"))
            if not release or not _contains(observed_item.release_type, proof.release_type):
                missing.append("An explicit release type is missing or lacks printed evidence.")
            elif release != _release(observed_item.release_type):
                mismatches.append("A printed release type differs.")

    if mismatches:
        return Comparison("mismatch", list(dict.fromkeys(mismatches)))
    if missing:
        return Comparison("uncertain", list(dict.fromkeys(missing)))
    return Comparison("match", ["Printed brand, formulation, active ingredients, strengths, and release types agree."])
