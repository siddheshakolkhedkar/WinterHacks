from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Evidence = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=700)]
Outcome = Literal["match", "mismatch", "uncertain"]


class ScannerFields(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductEvidence(ScannerFields):
    brand_name: Evidence | None = None
    generic_label: Evidence | None = None
    composition_text: Evidence | None = None
    formulation: Evidence | None = None
    manufacturer: Evidence | None = None


class IngredientEvidence(ScannerFields):
    name: Evidence | None = None
    salt: Evidence | None = None
    strength: Evidence | None = None
    unit: Evidence | None = None
    release_type: Evidence | None = None


class ExtractedIngredient(ScannerFields):
    name: Label | None = None
    salt: Label | None = None
    strength: Short | None = None
    unit: Short | None = None
    release_type: Label | None = None
    evidence: IngredientEvidence | None = None


class ExtractedIdentity(ScannerFields):
    brand_name: Label | None = None
    generic_label: Label | None = None
    composition_text: Evidence | None = None
    ingredients: Annotated[list[ExtractedIngredient], Field(max_length=24)] | None = None
    formulation: Label | None = None
    manufacturer: Label | None = None
    evidence: ProductEvidence | None = None
    ambiguous_composition: bool = False


class ScanResult(BaseModel):
    id: UUID
    status: Outcome
    extracted_identity: ExtractedIdentity | None
    reasons: list[str]
