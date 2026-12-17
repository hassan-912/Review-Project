"""
validator.py
============
Deterministic rule-based validation engine for Schengen visa documents.

All checks are purely logic-based (no LLM involved) and operate on the
VisaDocumentExtraction Pydantic model returned by extractor.py.

Changes in this version
-----------------------
* New rule: Approved leave dates must bracket the flight travel period.
* New rule: Job title / employer name cross-checked against cover letter
  and Commercial Registry / Tax Card.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from calendar import monthrange
from enum import Enum
from typing import Optional
from collections import Counter
import re
import unicodedata

from pydantic import BaseModel, model_validator, Field

from extractor import VisaDocumentExtraction


# ---------------------------------------------------------------------------
# Severity Levels
# ---------------------------------------------------------------------------

class Severity(str, Enum):
    CRITICAL = "CRITICAL"   # Unresolved blocking correction
    HIGH     = "HIGH"       # Strong negative signal
    MEDIUM   = "MEDIUM"     # Notable concern
    LOW      = "LOW"        # Minor issue / advisory


# ---------------------------------------------------------------------------
# Validation Error Model
# ---------------------------------------------------------------------------

class ValidationIssue(BaseModel):
    """Represents a single detected inconsistency or rule violation."""
    document_name: str
    field_name: str
    found_value: Optional[str]
    expected_value: str
    severity: Severity
    recommended_fix: str
    message_key: str = ""
    title_en: str = ""
    title_ar: str = ""
    fix_ar: str = ""
    evidence: list[dict] = Field(default_factory=list)
    reference_evidence: list[dict] = Field(default_factory=list)
    affects_score: bool = True
    check_origin: str = 'unknown'

    @model_validator(mode="after")
    def localized_messages(self):
        from i18n import issue_translation, field_label
        self.message_key = self.message_key or "field." + self.field_name
        self.title_en = self.title_en or field_label(self.field_name, "en")
        title_ar, fix_ar = issue_translation(self.message_key, self.field_name)
        self.title_ar = self.title_ar or title_ar
        self.fix_ar = self.fix_ar or fix_ar
        return self


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%B %d, %Y"]


def _parse_date(value: Optional[str]) -> Optional[date]:
    """
    Attempt to parse a date string using multiple common formats.
    Returns None if value is None or unparseable.
    """
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _fmt(value: Optional[str]) -> str:
    """Format an optional string for display in issues table."""
    return str(value) if value else "—"


def _tokens(text: Optional[str]) -> set[str]:
    """Lower-case token set for fuzzy keyword matching."""
    if not text:
        return set()
    return set(text.lower().replace(",", " ").replace("-", " ").split())


# ---------------------------------------------------------------------------
# Individual Rule Checks
# ---------------------------------------------------------------------------

TITLES={'MR','MRS','MS','MISS','MSTR','DR','ENG'}


def _name_parts(value):
    value = unicodedata.normalize("NFC", value or "").upper()
    parts=re.sub(r"[<,\-/]+", " ", value).split()
    # Tickets and letters print a title before or after the name; it is not part of it.
    while len(parts)>2 and parts[0].rstrip('.') in TITLES:parts=parts[1:]
    while len(parts)>2 and parts[-1].rstrip('.') in TITLES:parts=parts[:-1]
    return parts


def _names_match(name_a: Optional[str], name_b: Optional[str], given_names=None, surname=None, allow_short=True) -> bool:
    """Only full passport name or first given name plus full surname; exact spelling."""
    if not name_a or not name_b:
        return False
    reference,found=_name_parts(name_a),_name_parts(name_b)
    if not reference or not found:
        return False
    if Counter(reference)==Counter(found):
        return True
    if not allow_short or len(reference)<2:
        return False
    if given_names and surname:
        short=_name_parts(given_names)[:1]+_name_parts(surname)
    elif "<<" in name_a:
        family,given=name_a.split("<<",1)
        short=_name_parts(given)[:1]+_name_parts(family)
    else:
        short=[reference[0],reference[-1]]
    return len(short)>=2 and Counter(found)==Counter(short)


def name_issue(passport, found, document):
    """Known partial-name formats get a note; wrong spellings and blanks are critical."""
    reference=passport.full_name
    if found and reference and bool(re.search(r'[\u0600-\u06ff]',found)) != bool(re.search(r'[\u0600-\u06ff]',reference)):
        native = getattr(passport,'native_name',None)
        if native and re.search(r'[\u0600-\u06ff]', found):
            def normalize_native(text):
                text = re.sub(r'[\u064b-\u065f\u0670\u0640]','',text)
                return text.translate(str.maketrans({'أ':'ا','إ':'ا','آ':'ا','ى':'ي'}))
            return name_issue(passport.model_copy(update={'full_name':normalize_native(native), 'given_names':None, 'surname':None}), normalize_native(found), document)
        return ValidationIssue(document_name=document,field_name='applicant_name',found_value=found,
            expected_value=reference,severity=Severity.HIGH,affects_score=False,message_key='identity.unreadable',
            recommended_fix='Compare the native-script passport name and independently printed ID number. Different scripts alone do not establish a spelling mismatch.')
    if reference and found and _names_match(reference,found,passport.given_names,passport.surname):
        return None
    partial=bool(_name_parts(reference) and _name_parts(found) and not (Counter(_name_parts(found))-Counter(_name_parts(reference))))
    return ValidationIssue(document_name=document,field_name="applicant_name",found_value=found,
        expected_value=reference or "Readable passport name",severity=Severity.LOW if partial else Severity.CRITICAL,
        message_key="identity.name_format" if partial else "identity.unreadable" if not found or not reference else "identity.mismatch",
        recommended_fix="Use either the full passport name or the first given name and full surname, with exact passport spelling. Blank names are not accepted.")


def accommodation_window(data):
    starts = [_parse_date(h.check_in_date) for h in data.hotel]
    ends = [_parse_date(h.check_out_date) for h in data.hotel]
    return (min((d for d in starts if d), default=None),
            max((d for d in ends if d), default=None))


def country_key(value):
    """Normalize language/code aliases, never turn a genuinely different country into a match."""
    value=re.sub(r'\s+',' ',str(value or '').strip().casefold())
    aliases={
        'germany':('de','deu','deutschland'), 'greece':('gr','grc','griechenland'),
        'france':('fr','fra','frankreich'), 'italy':('it','ita','italien'),
        'spain':('es','esp','spanien'), 'netherlands':('nl','nld','niederlande','the netherlands'),
        'belgium':('be','bel','belgien'), 'austria':('at','aut','österreich'),
        'switzerland':('ch','che','schweiz'), 'sweden':('se','swe','schweden'),
        'denmark':('dk','dnk','dänemark'), 'norway':('no','nor','norwegen'),
        'iceland':('is','isl','island'), 'czech republic':('cz','cze','czechia','tschechien'),
        'hungary':('hu','hun','ungarn'), 'poland':('pl','pol','polen'),
        'portugal':('pt','prt'), 'finland':('fi','fin','finnland'),
        'estonia':('ee','est','estland'), 'latvia':('lv','lva','lettland'),
        'lithuania':('lt','ltu','litauen'), 'luxembourg':('lu','lux','luxemburg'),
        'malta':('mt','mlt'), 'slovenia':('si','svn','slowenien'),
        'slovakia':('sk','svk','slowakei'), 'croatia':('hr','hrv','kroatien'),
        'romania':('ro','rou','rumänien'), 'bulgaria':('bg','bgr','bulgarien'),
        'liechtenstein':('li','lie')}
    return next((country for country,words in aliases.items() if value==country or value in words),value)


def _check_passport_number_crosscheck(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Rule 1 — Passport Number Cross-Check (CRITICAL).
    """
    issues: list[ValidationIssue] = []
    reference_num = data.passport.passport_number

    if not reference_num:
        issues.append(ValidationIssue(message_key='validation.01',
            document_name="Passport",
            field_name="passport_number",
            found_value=None,
            expected_value="A valid passport number (from MRZ)",
            severity=Severity.CRITICAL,
            recommended_fix=(
                "Passport number could not be extracted from the passport image/MRZ. "
                "Ensure the passport scan is clear, unobstructed, and the full MRZ zone is visible."
            ),
        ))
        return issues

    from passport_template_extractor import normalize_identifier
    cross_check: dict[str, Optional[str]] = {
        "Visa Application Form": getattr(data.visa_form, "passport_number", None),
        "Travel Insurance (Insured Passport No.)": getattr(data.insurance, "insured_passport_number", None),
        "Flight Reservation": getattr(data.flight, "passport_number", None),
    }
    for index, hotel in enumerate(data.hotel, 1):
        cross_check[f"Hotel Reservation ({index})"] = hotel.passport_number

    for doc_name, found in cross_check.items():
        if not found:
            continue
        # Same normalization as the strict identity check, so both rules agree and dedupe.
        if normalize_identifier(found) != normalize_identifier(reference_num):
            issues.append(ValidationIssue(message_key='validation.02',
                document_name=doc_name,
                field_name="passport_number",
                found_value=found,
                expected_value=reference_num,
                severity=Severity.CRITICAL,
                recommended_fix=(
                    f"CRITICAL: Passport Number Mismatch! "
                    f"Passport image shows '{reference_num}', "
                    f"but {doc_name} shows '{found}'. "
                    "Recheck all documents and ensure the correct passport is used throughout."
                ),
            ))
    return issues


def _check_identity_name_crosscheck(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    candidates=[]
    if data.visa_form.applicant_name or data.visa_form.passport_number or "visa_form" in data.detected_documents:
        candidates.append(("Visa Application Form",data.visa_form.applicant_name))
    if data.flight.passenger_name or data.flight.departure_date or "flight" in data.detected_documents:
        candidates.append(("Flight Reservation",data.flight.passenger_name))
    if data.insurance.insured_name or data.insurance.valid_from or data.insurance.coverage_amount_eur is not None:
        candidates.append(("Travel Insurance",data.insurance.insured_name))
    candidates.extend((f"Hotel Reservation ({idx+1})",h.guest_name) for idx,h in enumerate(data.hotel))
    return [issue for document,name in candidates if (issue:=name_issue(data.passport,name,document))]


def _check_dob_crosscheck(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Rule 3 — Date of Birth Cross-Check (HIGH).

    The DOB on the passport must match the DOB declared on the Visa Application Form.
    A mismatch is a strong signal of data entry error or document fraud.
    """
    issues: list[ValidationIssue] = []
    passport_dob = data.passport.date_of_birth
    form_dob     = getattr(data.visa_form, "date_of_birth", None)

    if not passport_dob or not form_dob:
        return issues  # Cannot compare

    # Compare dates, not text: "1990-01-05" and "05/01/1990" are the same birth date.
    # Only fall back to text when a value cannot be read as a date.
    a, b = _parse_date(passport_dob.strip()), _parse_date(form_dob.strip())
    same = a == b if a and b else passport_dob.strip().casefold() == form_dob.strip().casefold()
    if not same:
        issues.append(ValidationIssue(message_key='validation.05',
            document_name="Visa Application Form",
            field_name="date_of_birth",
            found_value=form_dob,
            expected_value=passport_dob,
            severity=Severity.HIGH,
            recommended_fix=(
                f"Date of birth mismatch: Passport shows '{passport_dob}', "
                f"but Visa Application Form shows '{form_dob}'. "
                "Correct the application form to match the passport exactly."
            ),
        ))
    return issues


def landing_date(data):
    """The printed day the outbound flight lands; None when unknown or impossible. Never calculated."""
    leaves,lands=_parse_date(data.flight.departure_date),_parse_date(data.flight.arrival_date)
    return lands if leaves and lands and 0<=(lands-leaves).days<=2 else None


def travel_start(data):
    """The day the client leaves home: the day before the trip window when the flight is overnight."""
    return _parse_date(data.flight.departure_date) if landing_date(data) else trip_window(data)[0]


def application_window(data):
    """The application is authoritative; flight fallback is explicitly incomplete evidence."""
    return (_parse_date(data.visa_form.intended_arrival) or landing_date(data) or _parse_date(data.flight.departure_date),
            _parse_date(data.visa_form.intended_departure) or _parse_date(data.flight.return_date))


def trip_window(data):
    """The booked trip. Flight and hotel win over a form with other dates, so the form's mistake is reported once."""
    start,end=application_window(data)
    first,last=accommodation_window(data)
    starts=[day for day in (landing_date(data) or _parse_date(data.flight.departure_date),first) if day]
    ends=[day for day in (_parse_date(data.flight.return_date),last) if day]
    return (start if not starts or start in starts else min(starts)),(end if not ends or end in ends else max(ends))


def _check_date_alignment(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    issues=[]
    start,end=application_window(data)
    def flag(doc,field,found,expected,fix,critical=False):
        issues.append(ValidationIssue(document_name=doc,field_name=field,found_value=found,
            expected_value=expected,severity=Severity.CRITICAL if critical else Severity.HIGH,
            recommended_fix=fix,message_key="dates.exact" if not critical else "dates.boundary"))
    if start and end and start>=end:
        flag("Visa Application Form","travel_date_order",f"{start} / {end}","Arrival before departure",
             "Verify the application travel dates before aligning other documents.",True)
        return issues
    for field,value in (("intended_arrival",data.visa_form.intended_arrival),("intended_departure",data.visa_form.intended_departure)):
        if not _parse_date(value):
            flag("Visa Application Form",field,value,"A readable application travel date",
                 "Read the original application and supply the exact travel dates.")
    # The flight and the hotel bookings are the date references: departure/return and
    # first check-in/last check-out. The visa form, cover letter and itinerary must match
    # them exactly. Without any flight or hotel dates, the visa form is the reference.
    flight_start,flight_end=_parse_date(data.flight.departure_date),_parse_date(data.flight.return_date)
    hotel_start,hotel_end=accommodation_window(data)
    for field,raw in (("departure_date",data.flight.departure_date),("return_date",data.flight.return_date)):
        if raw and not _parse_date(raw):
            flag("Flight Reservation",field,raw,"A readable flight date","Read the original flight reservation and supply the exact date.")
    if flight_start and flight_end and flight_start>=flight_end:
        flag("Flight Reservation","departure_date / return_date",f"{flight_start} / {flight_end}","Departure before return",
             "Correct reversed or identical travel dates.",True)
    # The stay starts on the day the flight lands, which is the day after departure for an overnight flight.
    left,landed=flight_start,landing_date(data)
    flight_start=landed or flight_start
    # The two references must agree with each other.
    if flight_start and hotel_start and flight_start!=hotel_start:
        if not landed and (hotel_start-left).days==1 and _parse_date(data.visa_form.intended_arrival)==hotel_start:
            # Form and hotel both say the next day, as they should for an overnight flight, but no landing date was read.
            issues.append(ValidationIssue(document_name="Hotel Reservation",field_name="check_in_date",found_value=str(hotel_start),
                expected_value=str(flight_start),severity=Severity.HIGH,affects_score=False,message_key="dates.landing_unknown",
                title_en="Check the day the flight lands",title_ar="تحقق من يوم وصول الرحلة",
                recommended_fix=f"The flight leaves on {left} and the hotel starts on {hotel_start}. Check the landing date on the ticket: "
                    f"if it lands on {hotel_start}, the dates are correct. If it lands on {left}, correct the hotel or the flight.",
                fix_ar=f"الرحلة تغادر يوم {left} والفندق يبدأ يوم {hotel_start}. راجع تاريخ الوصول في التذكرة: "
                    f"إذا كان الوصول يوم {hotel_start} فالتواريخ صحيحة، وإذا كان يوم {left} فصحح حجز الفندق أو الطيران."))
        else:
            day="landing" if landed else "departure"
            flag("Hotel Reservation","check_in_date",str(hotel_start),str(flight_start),
                 f"The first hotel check-in must be the flight {day} date ({flight_start}). Correct whichever booking is wrong.")
    if flight_end and hotel_end and flight_end!=hotel_end:
        flag("Hotel Reservation","check_out_date",str(hotel_end),str(flight_end),
             f"The last hotel check-out must be the flight return date ({flight_end}). Correct whichever booking is wrong.")
    reference_starts=[(doc,day) for doc,day in (("Flight Reservation",flight_start),("Hotel Reservation",hotel_start)) if day]
    reference_ends=[(doc,day) for doc,day in (("Flight Reservation",flight_end),("Hotel Reservation",hotel_end)) if day]
    records=[("Cover Letter","departure_date","return_date",data.cover_letter_text.start_date,data.cover_letter_text.end_date),
             ("Travel Itinerary","departure_date","return_date",data.travel_plan.start_date,data.travel_plan.end_date)]
    if reference_starts or reference_ends:
        records.insert(0,("Visa Application Form","intended_arrival","intended_departure",
                          data.visa_form.intended_arrival,data.visa_form.intended_departure))
    reference_starts=reference_starts or ([("Visa Application Form",start)] if start else [])
    reference_ends=reference_ends or ([("Visa Application Form",end)] if end else [])
    for doc,start_field,end_field,raw_start,raw_end in records:
        a,b=_parse_date(raw_start),_parse_date(raw_end)
        for field,raw,actual,references in ((start_field,raw_start,a,reference_starts),(end_field,raw_end,b,reference_ends)):
            # The form's own unreadable dates are reported above; do not report them twice.
            if raw and not actual and doc!="Visa Application Form":
                flag(doc,field,raw,"A readable travel date","Read the original document and supply the exact travel date.")
            # One finding per discrepancy. If flight and hotel disagree, matching either
            # one is not flagged here: that conflict is already reported above.
            # A letter or plan may also start on the evening the client leaves home.
            elif (actual and references and all(actual!=day for _,day in references)
                  and not (landed and actual==left and field==start_field and doc!="Visa Application Form")):
                expected=" / ".join(sorted({str(day) for _,day in references}))
                named=", ".join(f"{ref} {day}" for ref,day in references)
                flag(doc,field,raw,expected,f"Match the booked travel dates exactly ({named}); no tolerance.")
        if a and b and a>=b and doc!="Visa Application Form":
            flag(doc,"departure_date / return_date",f"{a} / {b}","Departure before return",
                 "Correct reversed or identical travel dates.",True)
    start,end=trip_window(data)
    if start and end:
        # Accommodation coverage, internal gaps and per-stay order are not review rules.
        ins_start,ins_end=_parse_date(data.insurance.valid_from),_parse_date(data.insurance.valid_until)
        if ins_start and ins_start>start:
            flag("Travel Insurance","valid_from vs departure_date",str(ins_start),str(start),
                 "Insurance must cover the application travel window from its first day.",True)
        if ins_end and ins_end<end:
            flag("Travel Insurance","valid_until vs return_date",str(ins_end),str(end),
                 "Extend insurance through the application's final travel day.",True)
        plan=data.travel_plan
        if plan.present:
            days={_parse_date(day.date) for day in plan.days}
            days.discard(None)
            if landed and left<start:days.discard(left)
            expected_days=(end-start).days+1
            inside={day for day in days if start<=day<=end}
            if len(inside)!=expected_days or len(days)!=len(inside):
                flag("Travel Itinerary","travel_plan_coverage",f"{len(inside)} / {expected_days}",f"{start} / {end}",
                     "Include a dated plan for every application travel day, including arrival and departure. Remove days outside the application window.")
    return issues


def _check_insurance_coverage(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Rule: Schengen regulations mandate minimum €30,000 medical insurance coverage.
    """
    issues: list[ValidationIssue] = []
    min_coverage = 30_000.0

    if data.insurance.coverage_amount_eur is None:
        issues.append(ValidationIssue(message_key='validation.07',
            document_name="Travel Insurance Policy",
            field_name="coverage_amount_eur",
            found_value=None,
            expected_value="≥ €30,000",
            severity=Severity.CRITICAL,
            recommended_fix=(
                "Insurance coverage amount could not be determined. "
                "Ensure the policy clearly states the medical coverage amount in EUR. "
                "Schengen regulations require a minimum of €30,000."
            ),
        ))
    elif data.insurance.coverage_amount_eur < min_coverage:
        issues.append(ValidationIssue(message_key='validation.08',
            document_name="Travel Insurance Policy",
            field_name="coverage_amount_eur",
            found_value=f"€{data.insurance.coverage_amount_eur:,.0f}",
            expected_value="≥ €30,000",
            severity=Severity.CRITICAL,
            recommended_fix=(
                f"Detected coverage of €{data.insurance.coverage_amount_eur:,.0f} is below "
                "the mandatory Schengen minimum of €30,000. "
                "Purchase a policy with adequate coverage before applying."
            ),
        ))
    return issues


def first_hotel(data):
    """The main booking is the hotel with the earliest check-in (the first listed if undated)."""
    if not data.hotel:
        return None
    dated=[(day,index) for index,hotel in enumerate(data.hotel) if (day:=_parse_date(hotel.check_in_date))]
    return data.hotel[min(dated)[1]] if dated else data.hotel[0]


def hotel_country(hotel):
    """Country of a hotel from its city (or a printed country part); None when unknown."""
    return place_country(hotel.city) if hotel and hotel.city else None


def place_country(text):
    """Country of a printed city or country name; None when unknown."""
    parts=[part.strip() for part in re.split(r'[,/|\n]', text) if part.strip()]
    for part in [text.strip()]+parts:
        if country:=_SCHENGEN_CITIES.get(part.casefold()):
            return country
    for part in parts:
        key=country_key(part)
        if key in {country_key(country) for country in _SCHENGEN_CITIES.values()}:
            return next(country for country in _SCHENGEN_CITIES.values() if country_key(country)==key)
    return None


def _check_schengen_destination_rule(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Rule: the visa form's main destination must be the country of the main hotel
    booking, which is the first hotel (earliest check-in) when there are several.
    """
    issues: list[ValidationIssue] = []
    hotel = first_hotel(data)
    actual = hotel_country(hotel)
    if not actual:
        issues.append(ValidationIssue(message_key='validation.09',
            document_name="Hotel Reservation",
            field_name="main_schengen_destination",
            found_value=hotel.city if hotel else None,
            expected_value="A first hotel booking in a recognised Schengen city",
            severity=Severity.MEDIUM,
            recommended_fix=(
                "The main destination could not be determined from the first hotel booking. "
                "Make sure the first hotel reservation clearly shows the hotel's city."
            ),
        ))
        return issues
    declared = data.visa_form.destination_country
    if declared and country_key(actual) != country_key(declared):
        issues.append(ValidationIssue(document_name='Visa Application Form', field_name='destination_country',
            found_value=declared, expected_value=actual, severity=Severity.HIGH,
            message_key='context.destination_country', title_en='Main destination conflicts with the first hotel',
            recommended_fix=f"Correct the application's main destination to {actual}, the country of the first hotel booking ({hotel.city}). First entry is a separate field."))
    return issues


def _check_passport_expiry(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Rule: Passport must be valid for at least 3 months beyond the return date.
    """
    issues: list[ValidationIssue] = []

    expiry = _parse_date(data.passport.passport_expiry)
    # Same authority as every other date rule: the application's departure,
    # falling back to the flight return only when the form date is unreadable.
    flight_ret = application_window(data)[1]

    if not expiry:
        issues.append(ValidationIssue(message_key='validation.11',
            document_name="Passport",
            field_name="passport_expiry",
            found_value=None,
            expected_value="Valid expiry date at least 3 months after return",
            severity=Severity.CRITICAL,
            recommended_fix=(
                "Passport expiry date could not be extracted. "
                "Ensure the passport scan is complete and legible."
            ),
        ))
        return issues

    today = date.today()
    if expiry < today:
        issues.append(ValidationIssue(message_key='validation.12',
            document_name="Passport",
            field_name="passport_expiry",
            found_value=str(expiry),
            expected_value="Future date",
            severity=Severity.CRITICAL,
            recommended_fix=(
                "Passport has already expired. A valid passport is mandatory. "
                "Renew the passport before submitting the visa application."
            ),
        ))

    if flight_ret:
        months_3_after_return = date(
            flight_ret.year + (1 if flight_ret.month + 3 > 12 else 0),
            ((flight_ret.month + 3 - 1) % 12) + 1,
            min(flight_ret.day, monthrange(
                flight_ret.year + (1 if flight_ret.month + 3 > 12 else 0),
                ((flight_ret.month + 3 - 1) % 12) + 1)[1]),
        )
        if expiry < months_3_after_return:
            issues.append(ValidationIssue(message_key='validation.13',
                document_name="Passport",
                field_name="passport_expiry",
                found_value=str(expiry),
                expected_value=f"At least {months_3_after_return} (3 months after return)",
                severity=Severity.HIGH,
                recommended_fix=(
                    "Passport expires within 3 months of the return date. "
                    "Schengen consulates typically require the passport to be valid for "
                    "at least 3 months beyond the intended stay. Renew the passport."
                ),
            ))

    return issues


def employment_applies(data):
    emp = data.employment
    if emp.evidence_type == 'employment':
        return True
    if emp.evidence_type in ('education', 'none'):
        return False
    # Legacy/draft extraction may place a university in employer_name. An occupation
    # of student without any actual employment particulars is not employment evidence.
    student = bool(re.search(r'\bstudent\b|trainee|طالب|طالبة', data.visa_form.occupation or emp.job_title or '', re.I))
    return not (student and not emp.monthly_salary and not emp.contract_type and not emp.approved_leave_start and not emp.approved_leave_end)


def _check_employment_leave_dates(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    issues=[]
    emp=data.employment
    if not employment_applies(data):
        return issues
    if not emp.employer_name and not emp.approved_leave_start and not emp.approved_leave_end:
        return issues
    a,b=_parse_date(emp.approved_leave_start),_parse_date(emp.approved_leave_end)
    def flag(doc,field,found,expected,fix,critical=False):
        issues.append(ValidationIssue(document_name=doc,field_name=field,found_value=found,
            expected_value=expected,severity=Severity.CRITICAL if critical else Severity.HIGH,
            recommended_fix=fix,message_key="hr.window"))
    if emp.leave_approval_confirmed is not True:
        flag("Employment Documents","leave_approval_confirmed",None,"Explicit HR leave approval",
             "Obtain clear signed/stamped leave approval; missing approval is unresolved.")
    if not a or not b or a>b:
        flag("Employment Documents","approved_leave_dates",f"{emp.approved_leave_start} / {emp.approved_leave_end}",
             "Readable, ordered approved leave dates","Verify the original HR letter.",True)
        return issues
    first,last=accommodation_window(data)
    records=[("Visa Application Form",_parse_date(data.visa_form.intended_arrival),_parse_date(data.visa_form.intended_departure)),
             ("Flight Reservation",_parse_date(data.flight.departure_date),_parse_date(data.flight.return_date)),
             ("Hotel Reservation",first,last)]
    # Leave must start strictly before travel starts and end strictly after it ends.
    # Travelling on the leave start/end day itself does not pass. Same rule as hr.leave_covers_trip.
    for doc,start,end in records:
        if start and not start>a:
            flag(doc,"approved_leave_start vs flight departure",str(start),f"After {a}",
                 "HR leave must start before the travel start date. Travel cannot start on the first leave day or earlier.",start<a)
        if end and not end<b:
            flag(doc,"approved_leave_end vs flight return",str(end),f"Before {b}",
                 "HR leave must end after the travel end date. Travel cannot end on the last leave day or later.",end>b)
    for index,hotel in enumerate(data.hotel,1):
        start,end=_parse_date(hotel.check_in_date),_parse_date(hotel.check_out_date)
        if start and start<a or end and end>b:
            flag(f"Hotel Reservation ({index})","hotel_outside_leave",f"{start} / {end}",f"{a} / {b}",
                 "Every hotel booking must stay inside the approved HR leave period.",True)
    return issues


def _check_employment_consistency(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Rule: Employer name and job title in employment documents should be
    consistent with what is stated in the cover letter and business registry.
    """
    issues: list[ValidationIssue] = []
    emp = data.employment
    if not employment_applies(data):
        return issues

    # Skip if no employment data uploaded
    if not emp.employer_name and not emp.job_title:
        return issues

    # --- Cross-check employer name against cover letter ---
    if emp.employer_name and data.cover_letter.employer_mentioned is False:
        issues.append(ValidationIssue(message_key='validation.17',
            document_name="Cover Letter / Employment Documents",
            field_name="employer_name in cover letter",
            found_value="Employer not mentioned in cover letter",
            expected_value=f"Employer '{emp.employer_name}' referenced in cover letter",
            severity=Severity.MEDIUM,
            recommended_fix=(
                f"The cover letter does not appear to mention the employer '{emp.employer_name}'. "
                "The cover letter should reference the applicant's employer and confirm employment status. "
                "Update the cover letter to include the employer name."
            ),
        ))

    # --- Cross-check employer name against commercial registry / tax card ---
    biz_company = data.business.company_name
    same_as_form=data.visa_form.employer_name and emp.employer_name and next(iter(_tokens(emp.employer_name)&_tokens(data.visa_form.employer_name)-{'company','the','llc','for','and','of'}),None)
    # Someone employed where their form says they work need not own the company on a register.
    if emp.employer_name and biz_company and not same_as_form:
        emp_tokens = _tokens(emp.employer_name)
        biz_tokens = _tokens(biz_company)
        # If no common meaningful tokens, flag a potential mismatch
        common = emp_tokens & biz_tokens
        # Filter out single-character tokens and very common words
        stopwords = {"co", "ltd", "llc", "inc", "for", "the", "and", "of", "a", "an"}
        meaningful_common = common - stopwords
        if not meaningful_common:
            issues.append(ValidationIssue(message_key='validation.18',
                document_name="Employment Documents / Commercial Registry",
                field_name="employer_name vs company_name",
                found_value=f"HR letter: '{emp.employer_name}' | Registry: '{biz_company}'",
                expected_value="Same or clearly related organisation name",
                severity=Severity.LOW,
                recommended_fix=(
                    f"The employer on the HR letter ('{emp.employer_name}') and the company on "
                    f"the Commercial Registry ('{biz_company}') do not share obvious name tokens. "
                    "If these are different entities, provide an explanatory letter clarifying the relationship."
                ),
            ))

    return issues


def _check_missing_fields(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Check for critical fields that are completely absent across all documents.
    """
    issues: list[ValidationIssue] = []

    critical_checks = [
        ("Flight Reservation", "departure_date",       data.flight.departure_date,             "Outbound flight date"),
        ("Flight Reservation", "return_date",          data.flight.return_date,                "Return flight date"),
        ("Travel Insurance",   "valid_from",           data.insurance.valid_from,              "Policy start date"),
        ("Travel Insurance",   "valid_until",          data.insurance.valid_until,             "Policy end date"),
        ("Travel Itinerary",   "travel_plan_coverage", data.travel_plan.present,                "A dated travel plan covering the application dates"),
    ]
    missing = [label for field, label in [('purpose_of_visit','visit purpose'), ('funding_source','funding'),
                                         ('ties_to_home_country','home ties')] if not getattr(data.cover_letter,field)]
    if missing:
        issues.append(ValidationIssue(document_name='Cover Letter',field_name='cover_letter_completeness',
            found_value='Missing: ' + ', '.join(missing), expected_value='A factual cover letter explaining purpose, funding and home ties',
            severity=Severity.HIGH, message_key='context.cover_letter_completeness', title_en='Cover letter is missing or incomplete',
            recommended_fix='Add or complete the applicant cover letter, explaining ' + ', '.join(missing) +
                '. Use supported facts and list the supplied attachments. A hotel description or itinerary is not a cover letter.'))
    if not data.hotel:
        critical_checks.append(("Hotel Reservation", "hotel", None, "Accommodation bookings"))
    for index, hotel in enumerate(data.hotel):
        critical_checks.extend([
            (f"Hotel Reservation ({index + 1})", "check_in_date", hotel.check_in_date, "Hotel check-in date"),
            (f"Hotel Reservation ({index + 1})", "check_out_date", hotel.check_out_date, "Hotel check-out date"),
        ])

    for doc, field, value, expected in critical_checks:
        if not value:
            issues.append(ValidationIssue(message_key='validation.19',
                document_name=doc,
                field_name=field,
                found_value=None,
                expected_value=expected,
                severity=Severity.HIGH,
                recommended_fix=(
                    f"'{field}' could not be found in the {doc}. "
                    "Ensure the document is complete and legible before uploading."
                ),
            ))

    return issues


# Schengen Area city → country lookup
# Covers the most commonly visited/booked cities.
_SCHENGEN_CITIES: dict[str, str] = {
    # Austria
    "vienna": "Austria", "salzburg": "Austria", "innsbruck": "Austria", "graz": "Austria",
    # Belgium
    "brussels": "Belgium", "bruges": "Belgium", "ghent": "Belgium", "antwerp": "Belgium",
    # Czech Republic
    "prague": "Czech Republic", "brno": "Czech Republic",
    # Denmark
    "copenhagen": "Denmark",
    # Estonia
    "tallinn": "Estonia",
    # Finland
    "helsinki": "Finland",
    # France
    "paris": "France", "nice": "France", "lyon": "France", "marseille": "France",
    "bordeaux": "France", "toulouse": "France", "strasbourg": "France",
    # Germany
    "berlin": "Germany", "munich": "Germany", "frankfurt": "Germany", "hamburg": "Germany",
    "cologne": "Germany", "dusseldorf": "Germany", "stuttgart": "Germany", "dresden": "Germany",
    # Greece
    "athens": "Greece", "thessaloniki": "Greece", "santorini": "Greece", "mykonos": "Greece",
    "heraklion": "Greece", "rhodes": "Greece",
    # Hungary
    "budapest": "Hungary",
    # Iceland
    "reykjavik": "Iceland",
    # Italy
    "rome": "Italy", "milan": "Italy", "venice": "Italy", "florence": "Italy",
    "naples": "Italy", "bologna": "Italy", "turin": "Italy", "palermo": "Italy",
    # Latvia
    "riga": "Latvia",
    # Lithuania
    "vilnius": "Lithuania",
    # Luxembourg
    "luxembourg": "Luxembourg",
    # Malta
    "valletta": "Malta",
    # Netherlands
    "amsterdam": "Netherlands", "rotterdam": "Netherlands", "the hague": "Netherlands",
    "hague": "Netherlands", "utrecht": "Netherlands",
    # Norway
    "oslo": "Norway", "bergen": "Norway",
    # Poland
    "warsaw": "Poland", "krakow": "Poland", "gdansk": "Poland", "wroclaw": "Poland",
    # Portugal
    "lisbon": "Portugal", "porto": "Portugal", "faro": "Portugal",
    # Slovakia
    "bratislava": "Slovakia",
    # Slovenia
    "ljubljana": "Slovenia",
    # Spain
    "madrid": "Spain", "barcelona": "Spain", "seville": "Spain", "valencia": "Spain",
    "malaga": "Spain", "bilbao": "Spain", "granada": "Spain", "palma": "Spain",
    "ibiza": "Spain", "tenerife": "Spain",
    # Sweden
    "stockholm": "Sweden", "gothenburg": "Sweden", "malmo": "Sweden",
    # Switzerland
    "zurich": "Switzerland", "geneva": "Switzerland", "bern": "Switzerland", "basel": "Switzerland",
    "lucerne": "Switzerland", "lausanne": "Switzerland",
    # Liechtenstein
    "vaduz": "Liechtenstein",
}

# Known NON-Schengen cities (common false positives to catch explicitly)
_NON_SCHENGEN_CITIES: set[str] = {
    "london", "manchester", "edinburgh", "glasgow",  # UK
    "dublin",  # Ireland
    "cairo", "alexandria", "hurghada", "sharm el sheikh",  # Egypt
    "dubai", "abu dhabi", "sharjah",  # UAE
    "istanbul", "ankara", "antalya",  # Turkey
    "new york", "los angeles", "chicago", "miami",  # USA
    "toronto", "montreal",  # Canada
    "moscow", "st petersburg",  # Russia
    "beijing", "shanghai", "hong kong",  # China
    "bangkok", "phuket",  # Thailand
    "doha",  # Qatar
    "riyadh", "jeddah",  # Saudi Arabia
    "amman",  # Jordan
    "beirut",  # Lebanon
    "casablanca", "marrakech",  # Morocco
    "tunis",  # Tunisia
}


def _check_schengen_city_validity(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Geography & Schengen City Match Engine.

    Validates that all cities in the hotel reservations / travel itinerary
    belong to the Schengen Area. Cities outside the Schengen Area are flagged
    as CRITICAL (a Schengen visa cannot be used for stays in non-Schengen countries).
    """
    issues: list[ValidationIssue] = []
    cities = getattr(data, "travel_cities", None) or []

    if not cities:
        return issues  # No city data extracted — cannot validate

    for city in cities:
        city_key = city.strip().lower()
        if city_key in _SCHENGEN_CITIES:
            continue  # Valid Schengen city ✔️

        if city_key in _NON_SCHENGEN_CITIES:
            severity = Severity.CRITICAL
            msg = (
                f"CRITICAL: Hotel / Itinerary includes non-Schengen city '{city}'. "
                "A Schengen visa does not permit stays in this country. "
                "Remove this destination or apply for the correct visa type."
            )
        else:
            # City not in our lookup — flag as MEDIUM (unrecognised, not necessarily invalid)
            severity = Severity.MEDIUM
            msg = (
                f"City '{city}' in the itinerary/hotel booking could not be verified as a "
                "Schengen Area city. Confirm this city is within the Schengen Zone."
            )

        issues.append(ValidationIssue(message_key="city.non_schengen" if severity == Severity.CRITICAL else "city.unknown",
            document_name="Hotel Reservation / Travel Itinerary",
            field_name="travel_cities",
            found_value=city,
            expected_value="A city within the Schengen Area",
            severity=severity,
            recommended_fix=msg,
        ))

    return issues


ISSUED_PAPER_FIELDS=('applicant_name','full_name','passport_number')


def is_issued_insurance_identity(issue):
    return issue.document_name.startswith('Travel Insurance') and issue.field_name in ISSUED_PAPER_FIELDS


def _issued_insurance(issues):
    """The policy is downloaded from the insurer, so staff cannot edit its name or passport number.

    A shortened name is accepted. A different person or number is still shown, as a possible wrong policy."""
    kept=[]
    for issue in issues:
        if is_issued_insurance_identity(issue):
            if issue.message_key=='identity.name_format':continue
            if issue.message_key in ('identity.mismatch','validation.02'):
                issue.title_en='The policy may belong to another person or passport'
                issue.title_ar='قد تكون الوثيقة لشخص أو جواز سفر آخر'
                issue.recommended_fix='This paper is issued by the insurer and cannot be edited. Check that the right policy was uploaded; if it was, ask the insurer for a new one.'
                issue.fix_ar='هذه الوثيقة صادرة من شركة التأمين ولا يمكن تعديلها. تأكد من رفع الوثيقة الصحيحة، وإذا كانت صحيحة فاطلب من الشركة إصدار وثيقة جديدة.'
        kept.append(issue)
    return kept


# ---------------------------------------------------------------------------
# Main Validation Entry Point
# ---------------------------------------------------------------------------

def run_validation(data: VisaDocumentExtraction) -> list[ValidationIssue]:
    """
    Execute all deterministic validation rules against the extracted data.

    Parameters
    ----------
    data : VisaDocumentExtraction
        Parsed extraction result from extractor.py

    Returns
    -------
    list[ValidationIssue]
        All detected issues, sorted by severity (CRITICAL first).
    """
    all_issues: list[ValidationIssue] = []

    all_issues.extend(_check_passport_number_crosscheck(data))   # Rule 1 — CRITICAL
    all_issues.extend(_check_identity_name_crosscheck(data))      # Rule 2 — CRITICAL / HIGH
    all_issues.extend(_check_dob_crosscheck(data))                # Rule 3 — HIGH
    all_issues.extend(_check_date_alignment(data))                # 5-date matrix
    from appointment_review import appointment_issues
    all_issues.extend(appointment_issues(data))
    all_issues.extend(_check_schengen_city_validity(data))        # Geography engine
    all_issues.extend(_check_insurance_coverage(data))
    all_issues.extend(_check_schengen_destination_rule(data))
    all_issues.extend(_check_passport_expiry(data))
    all_issues.extend(_check_employment_leave_dates(data))
    all_issues.extend(_check_employment_consistency(data))
    all_issues.extend(_check_missing_fields(data))
    from identity_checks import strict_identity_checks
    all_issues.extend(strict_identity_checks(data, all_issues))

    # Summary fields and source-level identity rows can report the same typo. Keep the
    # detailed source row and deduct once per distinct discrepancy, not twice.
    deduped={}
    for issue in all_issues:
        identity=issue.message_key.startswith("identity.") or issue.message_key in ("validation.02","validation.03","validation.04")
        if identity:
            doc=issue.document_name.split(" (")[0]
            field="full_name" if issue.field_name=="applicant_name" else issue.field_name
            key=(doc,field,issue.found_value,issue.expected_value)
            if key not in deduped or issue.message_key.startswith("identity."):
                deduped[key]=issue
        else:
            deduped[("rule",len(deduped))]=issue
    all_issues=list(deduped.values())

    all_issues=_issued_insurance(all_issues)

    # Sort: CRITICAL → HIGH → MEDIUM → LOW
    severity_order = {
        Severity.CRITICAL: 0,
        Severity.HIGH:     1,
        Severity.MEDIUM:   2,
        Severity.LOW:      3,
    }
    all_issues.sort(key=lambda i: severity_order.get(i.severity, 99))

    return all_issues
