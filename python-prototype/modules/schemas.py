from typing import Optional
from pydantic import BaseModel, Field


class SourceReference(BaseModel):
    """Traceable pointer to the exact source of an extracted fact."""

    file_id: Optional[str] = None
    file_name: str
    page: Optional[int] = None
    sheet: Optional[str] = None
    row: Optional[int] = None
    record_index: Optional[int] = None
    field_path: Optional[str] = None
    excerpt: Optional[str] = None


class StructureData(BaseModel):
    smiles: Optional[str] = None
    canonical_smiles: Optional[str] = None
    inchi_key: Optional[str] = None
    formula: Optional[str] = None
    molecular_weight: Optional[float] = None


class SynthesisData(BaseModel):
    compound_id: Optional[str] = None
    compound_reference: Optional[str] = None
    description: Optional[str] = None
    starting_materials: list[str] = Field(default_factory=list)
    reagents: list[str] = Field(default_factory=list)
    solvents: list[str] = Field(default_factory=list)
    temperature: Optional[str] = None
    reaction_time: Optional[str] = None
    yield_percent: Optional[float] = None
    sources: list[SourceReference] = Field(default_factory=list)


class CharacterizationData(BaseModel):
    compound_id: Optional[str] = None
    compound_reference: Optional[str] = None
    method: str
    result: Optional[str] = None
    sources: list[SourceReference] = Field(default_factory=list)


class BiologicalActivity(BaseModel):
    compound_id: Optional[str] = None
    compound_reference: Optional[str] = None
    assay: Optional[str] = None
    target: Optional[str] = None
    endpoint: Optional[str] = None
    value: Optional[float] = None
    value_raw: Optional[str] = None
    qualifier: Optional[str] = None
    unit: Optional[str] = None
    conditions: Optional[str] = None
    sources: list[SourceReference] = Field(default_factory=list)


class CompoundRecord(BaseModel):
    compound_id: str
    compound_number: Optional[int] = None

    original_ids: list[str] = Field(default_factory=list)

    structure: StructureData = Field(
        default_factory=StructureData
    )

    synthesis: list[SynthesisData] = Field(
        default_factory=list
    )

    characterization: list[CharacterizationData] = Field(
        default_factory=list
    )

    biological_activity: list[BiologicalActivity] = Field(
        default_factory=list
    )

    sources: list[SourceReference] = Field(
        default_factory=list
    )

    validation_status: str = "not_reviewed"

    missing_fields: list[str] = Field(
        default_factory=list
    )