"""USA file checks about people, phone numbers and invitation letters. Local only: nothing leaves this computer."""
from collections import Counter
from difflib import SequenceMatcher
from io import BytesIO
import re

import pymupdf

from usa_templates import MONTHS

PARENTS=('father','mother')
DATE=r'(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)'
PLACEHOLDER=r'\[[A-Za-z][^\[\]\n]{2,40}\]'


def _entry(documents,category,field):
    found=[doc['fields'][field] for doc in documents if doc['category']==category and field in doc['fields']]
    return found[0] if len(found)==1 and found[0]['status']=='extracted' and found[0]['value'] else None


def _words(name):
    return re.findall(r'[A-Z]+',str(name or '').upper())


def _same_people(left,right):
    """The same words in any order. Two people of one family share most of their names, so nothing looser counts."""
    return bool(left) and Counter(_words(left))==Counter(_words(right))


def _spelling(left,right):
    """The same name with one word spelled differently (WALED / WALID)."""
    a,b=Counter(_words(left)),Counter(_words(right))
    x,y=list((a-b).elements()),list((b-a).elements())
    return len(x)==len(y)==1 and sum((a&b).values())>=1 and SequenceMatcher(None,x[0],y[0]).ratio()>=.7


def _check(field,status,target,reference,expected,fix_en,fix_ar,target_category='ds160',reference_category='ds160'):
    return dict(field=field,status=status,target_category=target_category,reference_category=reference_category,
        found=target['value'],expected=expected,sources=target['sources'],references=reference['sources'] if reference else [],
        fix_en=fix_en,fix_ar=fix_ar)


def _payer(documents):
    payer=_entry(documents,'ds160','payer_name');relation=_entry(documents,'ds160','payer_relationship')
    if not payer:return []
    if relation and 'parent' in relation['value'].casefold():
        people=[p for key in PARENTS if (p:=_entry(documents,'ds160',key+'_full_name'))]
    else:
        phone,contact_phone=_entry(documents,'ds160','payer_phone'),_entry(documents,'ds160','us_contact_phone')
        contact=_entry(documents,'ds160','us_contact_person')
        people=[contact] if contact and phone and contact_phone and _digits(phone['value'])==_digits(contact_phone['value']) else []
    if not people:return []
    same=next((p for p in people if _same_people(payer['value'],p['value'])),None)
    if same:return [_check('payer_name','match',payer,same,same['value'],'','')]
    close=next((p for p in people if _spelling(payer['value'],p['value'])),None)
    if not close:
        return []  # a shorter name, a step-parent or another person: nothing here proves a mistake
    wrong,right=(list((Counter(_words(a))-Counter(_words(b))).elements())[0] for a,b in ((payer['value'],close['value']),(close['value'],payer['value'])))
    # Keep the order printed in this section, so only the misspelled word is marked.
    expected=re.sub(rf'\b{wrong}\b',right,payer['value'].upper(),count=1)
    return [_check('payer_name','mismatch',payer,close,expected,
        'The person paying for the trip is spelled differently in another part of the DS-160. Write the name the same way everywhere.',
        'اسم المتكفل بالرحلة مكتوب بشكل مختلف في جزء آخر من DS-160. اكتب الاسم بنفس الطريقة في كل الأقسام.')]


def _relatives(documents):
    checks=[];client=[doc for doc in documents if doc['category']=='client_form']
    for number in range(1,6):
        relative=_entry(documents,'ds160',f'relative_name_{number}');relation=_entry(documents,'ds160',f'relative_relationship_{number}')
        if not relative or not relation:continue
        for key,owner_en,owner_ar in (('father_full_name','father','الأب'),('mother_full_name','mother','الأم'),('full_name','applicant','مقدم الطلب')):
            owner=_entry(documents,'ds160',key)
            # Only an identical name is proof: AMIRA and AMIR can be a sister and a brother.
            if not owner or not _same_people(relative['value'],owner['value']):continue
            named=_entry(client,'client_form','relative_sibling') if 'sibling' in relation['value'].casefold() else None
            checks.append(_check('relative_name','mismatch',relative,named or owner,
                named['value'] if named else f"Not the {owner_en}'s name ({owner['value']})",
                f"The {relation['value'].lower()} has exactly the same name as the {owner_en}. Write the {relation['value'].lower()}'s own name.",
                f'الاسم المكتوب لهذا القريب هو نفس اسم {owner_ar}. اكتب اسم القريب نفسه.',
                reference_category='client_form' if named else 'ds160'))
            break
        else:checks.append(_check('relative_name','match',relative,relation,relation['value'],'',''))
    return checks


def _digits(value):
    return re.sub(r'\D','',str(value or ''))


def _egyptian_mobile(value):
    """National digits (10 expected) when the number is clearly an Egyptian mobile, else None."""
    text=re.sub(r'[\s().-]','',str(value or ''))
    match=re.fullmatch(r'(?:\+20|0020|0)(1[0125]\d*)',text)
    return match[1] if match else None


def _phones(documents):
    checks=[]
    client_phone=_entry(documents,'client_form','previous_employer_phone')
    several=bool(_entry(documents,'ds160','previous_employer_phone_2'))
    for field in ('phone','employer_phone','payer_phone',*(f'previous_employer_phone_{n}' for n in range(1,6))):
        phone=_entry(documents,'ds160',field)
        if not phone:continue
        number=_egyptian_mobile(phone['value'])
        label='previous_employer_phone' if field.startswith('previous_') else field
        reference=client_phone if label=='previous_employer_phone' and not several else None
        wanted=_egyptian_mobile(reference['value']) if reference else None
        if number is not None and len(number)!=10:
            checks.append(_check(label,'mismatch',phone,reference,reference['value'] if reference else '+20 and 10 digits',
                f'This phone number has {len(number)} digits after +20; an Egyptian mobile has 10. Correct it.',
                f'رقم الهاتف به {len(number)} أرقام بعد ‎+20، ورقم المحمول المصري 10 أرقام. صحح الرقم.',
                reference_category='client_form' if reference else 'ds160'))
        elif number and wanted and len(wanted)==10:
            checks.append(_check(label,'match' if number==wanted else 'mismatch',phone,reference,reference['value'],
                'The phone number differs from the client form.','رقم الهاتف مختلف عن استمارة العميل.',reference_category='client_form'))
    return checks


def _month(value):
    text=str(value or '').strip()
    if match:=re.fullmatch(r'(?:\d{1,2} )?([A-Za-z]+) (\d{4})',text):
        month=MONTHS.get(match[1].casefold());return (int(match[2]),month) if month else None
    match=re.fullmatch(r'(\d{1,2})/(\d{4})',text)
    return (int(match[2]),int(match[1])) if match and 1<=int(match[1])<=12 else None


def _previous_job(documents):
    if _entry(documents,'ds160','previous_start_date_2') or _entry(documents,'ds160','previous_employer_phone_2'):return []
    checks=[]
    for key in ('previous_start_date','previous_end_date'):
        ds,client=_entry(documents,'ds160',key+'_1'),_entry(documents,'client_form',key)
        a,b=_month(ds and ds['value']),_month(client and client['value'])
        if a and b:
            checks.append(_check(key,'match' if a==b else 'mismatch',ds,client,client['value'],
                'The previous job date differs from the client form.','تاريخ العمل السابق مختلف عن استمارة العميل.',reference_category='client_form'))
    return checks


def is_invitation(category,fields,rows):
    return category=='hotel' and not fields and bool(re.search(r'\binvit(?:e|ing|ation)\b',' '.join(row['text'] for row in rows),re.I))


def invitation_fields(rows,name):
    """Only the invited person's identity and unfilled template blanks; the inviter's details are not copied."""
    fields={}
    def put(key,value,row):
        source=dict(document='invitation',source_file=name,page=row['page'],field_name=key,value=value,text=row['text'],box=row['box'],
            local_source=True,method=row['method'],**({'native_section':row['native_section']} if 'native_section' in row else {}))
        if key in fields:
            if key=='placeholders':
                fields[key]['value']+=', '+value;fields[key]['sources'].append(source)
            elif fields[key]['value']!=value:fields[key]['status']='needs_verification'
            return
        fields[key]=dict(value=value,status='needs_verification' if row['method']=='local_ocr' else 'extracted',sources=[source],alternatives=[value])
    month_first=any(int(b)>12>=int(a) for row in rows for a,b,_ in re.findall(DATE,row['text']))
    day_first=any(int(a)>12>=int(b) for row in rows for a,b,_ in re.findall(DATE,row['text']))
    order='month' if month_first and not day_first else 'day' if day_first and not month_first else 'unknown'
    for index,row in enumerate(rows):
        for blank in re.findall(PLACEHOLDER,row['text']):put('placeholders',blank,row)
        for match in re.finditer(r'passport\s*(?:number|no\.?)\s*[:#]?\s*([A-Z]\d{6,9})\b',row['text'],re.I):put('passport_number',match[1].upper(),row)
        label=re.search(r'date\s+of\s+birth|\bDOB\b',row['text'],re.I)
        if label:
            # The date often wraps onto the next printed line.
            for place,text in ((row,row['text'][label.end():]),*(((rows[index+1],rows[index+1]['text'][:25]),) if index+1<len(rows) else ())):
                if match:=re.search(DATE,text):
                    put('date_of_birth',match[0],place);fields['date_of_birth']['date_order']=order
                    break
    return fields


def _invitations(documents,passport_number,passport_birth):
    checks=[]
    for doc in documents:
        if doc['category']!='invitation':continue
        blanks=doc['fields'].get('placeholders')
        if blanks:
            checks.append(_check('placeholders','mismatch',blanks,None,'Completed letter / خطاب مكتمل',
                'This letter still has blanks from the template. Complete it or remove it from the file.',
                'الخطاب ما زال به خانات فارغة من النموذج. أكمله أو احذفه من الملف.','invitation','invitation'))
        number=doc['fields'].get('passport_number')
        if number and number['status']=='extracted' and passport_number['status']=='extracted' and passport_number['value']:
            same=_digits(number['value'])==_digits(passport_number['value']) and number['value'][0]==passport_number['value'].strip().upper()[:1]
            checks.append(_check('passport_number','match' if same else 'mismatch',number,passport_number,passport_number['value'],
                'The passport number in the invitation letter differs from the passport.','رقم الجواز في خطاب الدعوة مختلف عن جواز السفر.','invitation','passport'))
        birth=doc['fields'].get('date_of_birth')
        from usa_review import _date
        born=_date(passport_birth['value']) if passport_birth['status']=='extracted' else None
        if birth and born and birth['status']=='extracted':
            a,b,year=map(int,re.fullmatch(DATE,birth['value']).groups())
            day_first,month_first=(year,b,a)==(born.year,born.month,born.day),(year,a,b)==(born.year,born.month,born.day)
            order=birth.get('date_order')
            good=day_first or month_first if order=='unknown' else month_first if order=='month' else day_first
            swapped=not good and (day_first or month_first)
            checks.append(_check('date_of_birth','match' if good else 'mismatch',birth,passport_birth,
                f'{born.day} {born.strftime("%B %Y")}',
                'Other dates in this letter are written month first, so this birth date reads as another day. Write the month in words.' if swapped else
                'The birth date in the invitation letter differs from the passport.',
                'باقي تواريخ الخطاب مكتوبة بالشهر أولاً، فيُقرأ تاريخ الميلاد كيوم آخر. اكتب الشهر بالحروف.' if swapped else
                'تاريخ الميلاد في خطاب الدعوة مختلف عن جواز السفر.','invitation','passport'))
            if swapped:
                from datetime import date
                read=date(year,a,b) if order=='month' else date(year,b,a)
                checks[-1]['found']=f"{birth['value']} (= {read.day} {read.strftime('%B %Y')})"
    return checks


def people_checks(documents,aggregate):
    return [*_payer(documents),*_relatives(documents),*_phones(documents),*_previous_job(documents),
            *_invitations(documents,aggregate(documents,'passport','passport_number'),aggregate(documents,'passport','date_of_birth'))]


def upright(name,raw):
    """A sideways or upside-down passport page turned so that its code lines read normally, or None."""
    from offline_ocr import image_lines,pdf_lines
    def readable(lines):return any(re.match(r'P<[A-Z]{3}',line['text'].replace(' ','')) for line in lines)
    if name.lower().endswith('.pdf'):
        with pymupdf.open(stream=raw,filetype='pdf') as pdf:
            if len(pdf[0].get_text().strip())>=20:return None
        for turn in (90,270,180):
            with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                pdf[0].set_rotation((pdf[0].rotation+turn)%360);turned=pdf.tobytes()
            if readable(pdf_lines(turned,pages=[1])):return turned
        return None
    from PIL import Image,ImageOps
    with Image.open(BytesIO(raw)) as image:
        image=ImageOps.exif_transpose(image).convert('RGB')
        for turn in (90,270,180):
            stream=BytesIO();image.rotate(turn,expand=True).save(stream,format='PNG' if name.lower().endswith('.png') else 'JPEG',quality=95)
            if readable(image_lines(stream.getvalue())):return stream.getvalue()
    return None
