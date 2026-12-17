"""Compare facts the client's own papers state about the same thing: ID number, job start, leave and hotel.

Every finding quotes both documents. Nothing is inferred: a fact missing on either side is simply not compared.
"""
import re

import pymupdf

from passport_template_extractor import normalize_identifier
from validator import Severity, ValidationIssue, _parse_date, travel_start, trip_window

_MONTHS='jan feb mar apr may jun jul aug sep oct nov dec'.split()
_MONTH=r'(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*'
_DATE=re.compile(rf'\b(?:(\d{{1,2}})(?:st|nd|rd|th)?[\s\-/.]+({_MONTH}),?[\s\-/.]+(\d{{4}})|({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})|(\d{{1,2}})[/.\-](\d{{1,2}})[/.\-](\d{{4}}))\b',re.I)
_WORK=re.compile(r'\b(?:employ\w*|work\w*|join\w*|position|job)\b',re.I)
_GENERIC={'company','development','general','group','international','trading','the','for','and','llc','ltd','inc','co','of','l','c'}
_HOTEL_GENERIC={'hotel','hotels','the','de','des','du','la','le','les','et','and','a','in','at','by','spa','resort'}


def _pages(name,raw):
    if not name.lower().endswith('.pdf'):return []
    with pymupdf.open(stream=raw,filetype='pdf') as pdf:
        return [page.get_text(sort=True) for page in pdf]


def _sentences(pages):
    for number,text in enumerate(pages,1):
        for paragraph in re.split(r'\n\s*\n',text):
            for sentence in re.split(r'(?<=[.!?])\s+(?=[A-Z])',' '.join(paragraph.split())):
                if sentence:yield number,sentence


def _iso(match):
    day,month,year,month2,day2,year2,d3,m3,y3=match.groups()
    if month or month2:
        number=_MONTHS.index((month or month2)[:3].lower())+1;day,year=day or day2,year or year2
    else:day,number,year=d3,int(m3),y3
    value=_parse_date(f'{int(year):04d}-{number:02d}-{int(day):02d}')
    return value.isoformat() if value else None


def _value(doc,name):
    field=(doc.get('fields') or {}).get(name)
    return (field.get('normalized') or field.get('value')) if field and field.get('confidence')!='low' else None


def _place(doc,name,value=None):
    field=doc['fields'][name]
    return dict(source_file=doc['filename'],page=field.get('page') or doc['pages'][0],field_name=name,
                value=value or _value(doc,name),text=field.get('quote') or str(field.get('value')),box=None)


def _issue(document,field,found,expected,title,title_ar,fix,fix_ar,evidence,reference,severity=Severity.HIGH):
    return ValidationIssue(document_name=document,field_name=field,found_value=found,expected_value=expected,severity=severity,
        recommended_fix=fix,title_en=title,title_ar=title_ar,fix_ar=fix_ar,message_key='file.'+field,evidence=evidence,
        reference_evidence=reference,check_origin='local_key_value')


def _fits_birth(number,born):
    """An Egyptian ID starts with the century digit and the birth date (YYMMDD)."""
    day=_parse_date(born)
    return bool(day and re.fullmatch(r'\d{14}',number) and number[:7]==('3' if day.year>=2000 else '2')+day.strftime('%y%m%d'))


def _printed_id(doc,raws,born):
    """Read the ID line of the passport page on this computer; a misread birth date rules a reading out."""
    from offline_ocr import arabic_image_lines
    raw=raws.get(doc['filename'])
    if not raw:return None
    if doc['filename'].lower().endswith('.pdf'):
        with pymupdf.open(stream=raw,filetype='pdf') as pdf:
            raw=pdf[min(doc['pages'][0],len(pdf))-1].get_pixmap(matrix=pymupdf.Matrix(2,2),alpha=False).tobytes('png')
    found={number for line in arabic_image_lines(raw) if (line.get('confidence') or 0)>=.85
           for number in re.findall(r'\d{14}',normalize_identifier(line['text'])) if _fits_birth(number,born)}
    return found.pop() if len(found)==1 else None


def national_id_issues(data,docs,uploaded):
    """The number typed on the form must be the one printed on the passport."""
    born,number=data.passport.date_of_birth,normalize_identifier(data.passport.national_id_number)
    passports=[doc for doc in docs if doc['doc_type']=='passport']
    passport=next((doc for doc in passports if _value(doc,'passport_number') and
        normalize_identifier(_value(doc,'passport_number'))==normalize_identifier(data.passport.passport_number)),passports[0] if len(passports)==1 else None)
    for name,raw in uploaded.get('visa_form',[]):
        for page,text in enumerate(_pages(name,raw),1):
            match=re.search(r'national identity number[^\n:]*:?\s*([\d\u0660-\u0669]{8,20})(?!\d)',text,re.I)
            found=normalize_identifier(match[1]) if match else ''
            if not found or found==number or not passport:continue
            # Gemini may skip or misread this small line, so a second, local reading decides.
            local=_printed_id(passport,{file:content for group in uploaded.values() for file,content in group},born)
            expected=local or (number if _fits_birth(number,born) else None)
            if not expected or found==expected:continue
            data.passport.national_id_number=expected
            reference=dict(source_file=passport['filename'],page=passport['pages'][0],field_name='national_id_number',value=expected,text=expected,box=None)
            return [_issue('Visa Application Form','national_id_number',found,expected,
                'National ID number does not match the passport','الرقم القومي لا يطابق جواز السفر',
                'Copy the national ID number from the passport into the form.','انسخ الرقم القومي من جواز السفر إلى الاستمارة.',
                [dict(source_file=name,page=page,field_name='national_id_number',value=match[1],text=match[1],box=None)],
                [reference],Severity.CRITICAL)]
    return []


def _words(text,generic):
    import unicodedata
    plain=''.join(char for char in unicodedata.normalize('NFKD',str(text or '')) if not unicodedata.combining(char)).casefold()
    return {{'st':'saint','ste':'sainte'}.get(word,word) for word in re.findall(r'\w+',plain)}-generic


def job_start_issues(docs,uploaded):
    """"I have worked at X since <date>" against the start date on X's own letter."""
    issues,raws=[],{name:raw for group in uploaded.values() for name,raw in group}
    letters=[doc for doc in docs if doc['doc_type']=='hr_letter' and _value(doc,'hire_date') and _words(_value(doc,'employer_name'),_GENERIC)]
    for written in {doc['filename']:doc for doc in docs if doc['doc_type']=='motivation_letter'}.values():
        for number,sentence in _sentences(_pages(written['filename'],raws.get(written['filename'],b''))):
            if not _WORK.search(sentence):continue
            said=_words(sentence,set())
            named=[doc for doc in letters if _words(_value(doc,'employer_name'),_GENERIC)<=said]
            starts=[_iso(match) for match in _DATE.finditer(sentence)
                    if re.search(r'\b(?:since|from|on|in|joined|started)\s*$',sentence[:match.start()],re.I)]
            # One employer and one date in the sentence, otherwise which date belongs to whom is a guess.
            if len({_value(doc,'employer_name').casefold() for doc in named})!=1 or len(starts)!=1 or not starts[0]:continue
            dates={_value(doc,'hire_date') for doc in named}
            if len(dates)!=1 or starts[0] in dates or any(issue.found_value==starts[0] for issue in issues):continue
            expected=dates.pop()
            issues.append(_issue('Cover Letter','employment_start_date',starts[0],expected,
                'Job start date does not match the HR letter','تاريخ بدء العمل لا يطابق خطاب جهة العمل',
                f"Write the start date printed on the letter from {_value(named[0],'employer_name')}.",
                'اكتب تاريخ بدء العمل كما هو مطبوع في خطاب جهة العمل.',
                [dict(source_file=written['filename'],page=number,field_name='employment_start_date',value=starts[0],text=sentence,box=None)],
                [_place(named[0],'hire_date')]))
    return issues


def leave_issues(data,docs,uploaded,existing):
    """Approved leave must contain the booked trip. These letters are issued by the employer, so a new one is needed."""
    if any(issue.affects_score and ('leave' in issue.field_name or issue.field_name.startswith('hr.')) for issue in existing):return []
    start,end=travel_start(data),trip_window(data)[1];issues,raws=[],{name:raw for group in uploaded.values() for name,raw in group}
    if not start or not end:return []
    for doc in docs:
        if doc['doc_type']!='hr_letter':continue
        first,last=_value(doc,'leave_start'),_value(doc,'leave_end')
        a,b=_parse_date(first),_parse_date(last)
        if not a or not b or a>b or a<=start and b>=end:continue
        page=doc['fields']['leave_start'].get('page') or 1
        text=(_pages(doc['filename'],raws.get(doc['filename'],b''))+['']*page)[page-1]
        printed=re.search(re.escape(str(doc['fields']['leave_start']['value']))+r'.{1,20}?'+re.escape(str(doc['fields']['leave_end']['value'])),' '.join(text.split()))
        evidence=([dict(source_file=doc['filename'],page=page,field_name='approved_leave_dates',value=printed[0],text=printed[0],box=None)]
                  if printed else [_place(doc,'leave_start'),_place(doc,'leave_end')])
        issues.append(_issue('Employment Documents','approved_leave_dates',f'{a} – {b}',f'{start} – {end}',
            'Approved leave does not cover the trip','الإجازة المعتمدة لا تغطي الرحلة',
            f"Ask {_value(doc,'employer_name') or 'the employer'} for a new letter with leave covering {start} to {end}.",
            'اطلب من جهة العمل خطابًا جديدًا بإجازة تغطي تواريخ الرحلة.',evidence,[]))
    return issues


def hotel_issues(docs,uploaded):
    """The hotel named in the travel plan or letter must be a hotel that is booked."""
    booked=[doc for doc in docs if doc['doc_type']=='hotel_booking' and _value(doc,'hotel_name')]
    if not booked:return []
    cities=set().union(*(_words(_value(doc,'city'),set()) for doc in booked))
    generic=_HOTEL_GENERIC|cities
    issues,raws=[],{name:raw for group in uploaded.values() for name,raw in group}
    for written in docs:
        if written['doc_type'] not in ('travel_plan','motivation_letter') or not _value(written,'hotel_name'):continue
        name=str(written['fields']['hotel_name']['value']);said=_words(name,generic)
        def same(doc):
            real=_words(_value(doc,'hotel_name'),generic)
            return not said or not real or len(said&real)*2>=min(len(said),len(real))
        if any(same(doc) for doc in booked):continue
        places=[dict(source_file=written['filename'],page=number,field_name='hotel_name',value=name,text=sentence,box=None)
                for number,sentence in _sentences(_pages(written['filename'],raws.get(written['filename'],b'')))
                if ' '.join(name.split()).casefold() in sentence.casefold()]
        issues.append(_issue('Travel Itinerary' if written['doc_type']=='travel_plan' else 'Cover Letter','hotel_name',name,
            ' / '.join(dict.fromkeys(str(doc['fields']['hotel_name']['value']) for doc in booked)),
            'Hotel name does not match the booking','اسم الفندق لا يطابق الحجز',
            'Write the booked hotel everywhere this hotel is named.','اكتب اسم الفندق المحجوز في كل موضع ذُكر فيه هذا الفندق.',
            places or [_place(written,'hotel_name',name)],[_place(doc,'hotel_name') for doc in booked[:1]]))
    return issues


def file_consistency_issues(data,gemini_status,uploaded,existing=()):
    docs=(gemini_status or {}).get('documents') or []
    seen={(issue.document_name,issue.field_name) for issue in existing if issue.affects_score}
    found=national_id_issues(data,docs,uploaded)+job_start_issues(docs,uploaded)+leave_issues(data,docs,uploaded,existing)+hotel_issues(docs,uploaded)
    return [issue for issue in found if (issue.document_name,issue.field_name) not in seen]
