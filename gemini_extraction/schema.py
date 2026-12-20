"""Strict reply contract for Gemini extraction; field names come from truth_schema.FIELDS."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from truth_schema import DOC_TYPES, FIELDS

FIELD_NAMES = tuple(dict.fromkeys(name for fields in FIELDS.values() for name in fields))
DocType = Literal[DOC_TYPES]  # type: ignore[valid-type]
FieldName = Literal[FIELD_NAMES]  # type: ignore[valid-type]


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class FieldReading(_Strict):
    name: str = Field(description='Canonical field name for this document type')
    value: str | None = Field(None, description='Exactly as printed; never translated, corrected or completed')
    page: int | None = Field(None, ge=1, description='Page of this file where the value is printed')
    quote: str | None = Field(None, max_length=400, description='Exact printed text containing the value, in its original script')
    box: list[int] | None = Field(None, min_length=4, max_length=4,
                                  description='[ymin, xmin, ymax, xmax] of the value on its page, 0-1000 scale')
    legible: bool = Field(True, description='false when the value is present but cannot be read with certainty')


class Segment(_Strict):
    from_city: str | None = None
    to_city: str | None = None
    date: str | None = None
    departure_time: str | None = None
    arrival_time: str | None = None
    flight_number: str | None = None
    page: int | None = Field(None, ge=1)
    quote: str | None = Field(None, max_length=400)


class Transaction(_Strict):
    date: str | None = None
    description: str | None = Field(None, max_length=200)
    debit: str | None = None
    credit: str | None = None
    balance: str | None = None
    page: int | None = Field(None, ge=1)


class Stay(_Strict):
    hotel_name: str | None = None
    city: str | None = None
    check_in: str | None = None
    check_out: str | None = None
    total_price: str | None = None
    currency: str | None = None
    page: int | None = Field(None, ge=1)
    quote: str | None = Field(None, max_length=400)


class ExtractedDocument(_Strict):
    file_id: str
    pages: list[int] = Field(min_length=1)
    doc_type: DocType
    language: Literal['ar', 'en', 'mixed', 'other'] = 'other'
    fields: list[FieldReading] = Field(default_factory=list)
    mrz_lines: list[str] = Field(default_factory=list, max_length=3, description='Passport machine-readable lines exactly as printed')
    segments: list[Segment] = Field(default_factory=list, description='Flight bookings: every flight segment in order')
    transactions: list[Transaction] = Field(default_factory=list, description='Bank statements: every transaction row in order')
    stays: list[Stay] = Field(default_factory=list, description='Hotel files: one entry per booking/stay')
    stamp_visible: bool | None = Field(None, description='Business letters only: an official company stamp is visible')
    signature_visible: bool | None = Field(None, description='Business letters only: a handwritten or digital signature is visible')


class Unreadable(_Strict):
    file_id: str
    pages: list[int] = Field(default_factory=list)
    reason: str = Field(max_length=300)


class ExtractionReply(_Strict):
    documents: list[ExtractedDocument] = Field(default_factory=list)
    unreadable: list[Unreadable] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list, description='Filled locally, not by the model')
    missed: list[str] = Field(default_factory=list, description='file_ids Gemini gave no reading for, filled locally')
    lost: list[str] = Field(default_factory=list, description='file_ids never answered, filled locally')
    timed_out: bool = Field(False, description='the time limit ended the reading before every file was answered')
    timings: list[dict] = Field(default_factory=list, description='Per-request timings, filled locally (no content)')


class ModelReply(_Strict):
    """What Gemini is asked to return (limitations are added by code afterwards)."""
    documents: list[ExtractedDocument] = Field(default_factory=list)
    unreadable: list[Unreadable] = Field(default_factory=list)


_SUPPORTED = {'$id', '$defs', '$ref', '$anchor', 'type', 'format', 'enum', 'items', 'prefixItems', 'minItems',
              'maxItems', 'minimum', 'maximum', 'anyOf', 'oneOf', 'properties', 'additionalProperties',
              'required', 'description'}


def to_gemini_schema(model: type[BaseModel], keep_descriptions: bool = False) -> dict:
    """Gemini's supported JSON Schema subset; strict local validation still applies afterwards."""
    supported = _SUPPORTED if keep_descriptions else _SUPPORTED - {'description'}

    def clean(schema):
        result = {}
        for key, value in schema.items():
            if key not in supported:
                continue
            if key in ('properties', '$defs'):
                result[key] = {name: clean(child) for name, child in value.items()}
            elif isinstance(value, dict):
                result[key] = clean(value)
            elif key in ('anyOf', 'oneOf', 'prefixItems'):
                result[key] = [clean(child) for child in value]
            else:
                result[key] = value
        return result
    return clean(model.model_json_schema())


def gemini_schema() -> dict:
    schema = to_gemini_schema(ModelReply, keep_descriptions=True)
    # Without these, an empty reply is valid and Flash-Lite sometimes sends one.
    schema['required'] = ['documents', 'unreadable']
    schema['$defs']['ExtractedDocument']['required'] = ['file_id', 'pages', 'doc_type', 'fields']
    # Constrain field names in the request; the local validator still drops wrong-type names.
    schema['$defs']['FieldReading']['properties']['name']['enum'] = list(FIELD_NAMES)
    return schema
