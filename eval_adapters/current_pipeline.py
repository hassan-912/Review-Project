"""Today's local extraction (no network) mapped to canonical fields.

Only values the parsers accepted (status extracted/confirmed) are returned: a value left as
"needs verification" is silent in today's review, so it is scored as missing.
"""
from __future__ import annotations

from document_ingestion import normalize_uploads
from eval_cases import Case
from gemini_extraction.fields import KEY_MAP, local_values  # noqa: F401  (KEY_MAP re-exported)
from local_extraction import extract_local_documents


def _country(case: Case) -> str | None:
    if not case.files:
        return None
    path = case.files[0].path.parent.parent / 'country.txt'
    words = path.read_text('utf-8-sig').split() if path.exists() else []
    return words[0].casefold() if words else None


def predict(case: Case) -> dict:
    if not case.files:
        return {}
    uploaded: dict[str, list[tuple[str, bytes]]] = {}
    for item in case.files:
        uploaded.setdefault(item.category, []).append((item.path.name, item.path.read_bytes()))
    uploaded, _ = normalize_uploads(uploaded)
    data = extract_local_documents(uploaded, review_country=_country(case))
    originals = {item.path.name for item in case.files}

    def original(name: str) -> str | None:
        if name in originals:
            return name
        # Word/HTML/TIFF uploads are read from a local PDF copy named <original>.pdf.
        return name[:-4] if name.endswith('.pdf') and name[:-4] in originals else None

    predicted: dict[str, dict] = {}
    for record in data.local_results:
        name = original(record.get('source_file', ''))
        mapped = local_values(record)
        if name is None or mapped is None or not mapped[1]:
            continue
        predicted[name] = {'doc_type': mapped[0], 'fields': mapped[1]}
    for appointment in data.appointments:
        name = original(appointment.source_file)
        if name and appointment.appointment_date:
            predicted[name] = {'doc_type': 'appointment_letter', 'fields': {'appointment_date': appointment.appointment_date}}
    return predicted
