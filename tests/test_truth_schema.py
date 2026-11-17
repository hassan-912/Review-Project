from truth_schema import DOC_TYPES, FIELDS, SLOT_DOC_TYPES
from uploads import CATEGORIES


def test_every_doc_type_has_fields_of_known_kinds():
    assert set(FIELDS) == set(DOC_TYPES)
    kinds = {kind for fields in FIELDS.values() for kind in fields.values()}
    assert kinds <= {'date', 'name', 'id', 'money', 'int', 'text'}


def test_every_upload_slot_maps_to_known_doc_types():
    assert set(SLOT_DOC_TYPES) == set(CATEGORIES)
    assert all(doc_type in DOC_TYPES for types in SLOT_DOC_TYPES.values() for doc_type in types)
