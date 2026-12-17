"""Provisional, label-anchored reads of an Egyptian passport's visual zone.

This does not turn an incomplete MRZ or OCR confidence into verified identity.
It keeps neighbouring columns separate and retains complete multi-line names.
"""
import re


def _key(value):return ''.join(c for c in value.casefold() if c.isalnum())


LABELS={'fullname':'full_name','fullnane':'full_name','passportno':'passport_number','passportnumber':'passport_number',
        'dateofbirth':'date_of_birth','dateofissue':'passport_issue','dateofexpiry':'passport_expiry',
        'nationality':'nationality','sex':'gender','placeofbirth':'birth_city'}


def visual_fields(rows,name):
    anchors={}
    for row in rows:
        key=LABELS.get(_key(row['text']))
        if key and row.get('box') and (row.get('confidence') or 0)>=.75:
            anchors.setdefault(key,[]).append(row)
    # A partial photo can be read provisionally only when these distinct labels
    # establish its visual layout. No applicant/application values are consulted.
    if sum(len(anchors.get(key,[]))==1 for key in ('full_name','date_of_birth','passport_issue','passport_expiry'))<3:
        return {}
    if not anchors.get('passport_number'):
        for row in rows:
            if row.get('box') and 'passportno' in _key(row['text']) and (row.get('confidence') or 0)>=.7:
                # The English passport-number label can share one OCR run with
                # Type and Country Code; its answer is in the rightmost column.
                box=list(row['box']);box[0]+=2*(box[2]-box[0])/3
                anchors.setdefault('passport_number',[]).append(dict(row,box=box))
    fields={}
    for key,choices in anchors.items():
        if len(choices)!=1:continue
        anchor=choices[0];x=anchor['box'][0];y=sum(anchor['box'][1::2])/2
        stop=min((sum(other['box'][1::2])/2 for group in anchors.values() for other in group
                  if sum(other['box'][1::2])/2>y+.015 and (key=='full_name' or abs(other['box'][0]-x)<.06)),default=y+.095)
        candidates=[]
        for row in rows:
            if row is anchor or not row.get('box') or (row.get('confidence') or 0)<.90:continue
            center=sum(row['box'][1::2])/2
            aligned=(x-.045<=row['box'][0]<.98) if key=='full_name' else abs(row['box'][0]-x)<(.08 if key=='passport_number' else .045)
            if not (y+.005<center<stop and aligned):continue
            value=row['text'].strip()
            if key in ('passport_issue','passport_expiry','date_of_birth'):
                valid=bool(re.fullmatch(r'\d{2}/\d{2}/\d{4}',value))
            elif key=='gender':valid=value.upper() in ('M','F','MALE','FEMALE')
            elif key=='passport_number':valid=bool(re.fullmatch(r'[A-Z0-9]{6,12}',value))
            else:valid=bool(re.fullmatch(r"[A-Z][A-Z .'-]{2,}",value)) and _key(value) not in LABELS
            if valid:candidates.append(row)
        candidates.sort(key=lambda row:sum(row['box'][1::2])/2)
        if key=='full_name':
            # Read separate OCR runs on the same baseline left to right, while
            # preserving genuine second name lines. Do not guess word spacing.
            groups=[]
            for row in candidates:
                center=sum(row['box'][1::2])/2
                if not groups or abs(center-groups[-1][0])>.012:groups.append((center,[]))
                groups[-1][1].append(row)
            candidates=[row for _,group in groups for row in sorted(group,key=lambda r:r['box'][0])]
        if not candidates or key!='full_name' and len(candidates)!=1:continue
        value=' '.join(row['text'].strip() for row in candidates)
        fields[key]=dict(value=value,status='needs_verification',alternatives=[value],
            basis='Label-anchored visual OCR; a complete MRZ has not verified this reading.',
            sources=[dict(document='passport',source_file=name,page=row['page'],field_name=key,value=value,
                text=row['text'],box=row['box'],local_source=True,method='local_visual_ocr',confidence=row['confidence']) for row in candidates])
    return fields


def merge_identity(fields,key,reading):
    # A later OCR pass must not erase a disagreement, even if its checksum passes.
    old=fields.get(key)
    if not old:
        fields[key]=reading
        return
    values=list(dict.fromkeys(value for entry in (old,reading)
        for value in (entry.get('alternatives') or [entry.get('value')]) if value))
    aliases={'EGYPTIAN':'EGY','EGYPT':'EGY','MALE':'M','FEMALE':'F'} if key!='passport_number' else {}
    sources=old.get('sources',[])+[s for s in reading.get('sources',[]) if s not in old.get('sources',[])]
    if len({aliases.get(value.upper(),value.upper()) for value in values})>1:
        fields[key]=dict(value=old.get('value'),status='needs_verification',sources=sources,alternatives=values,
            basis='Passport readings disagree. Verify against the original.')
    else:
        best=old if old['status']=='extracted' else reading
        fields[key]=dict(best,sources=sources)


def _mrz_identity(fields,values,b,rows,name):
    # Only the number is covered by a check digit. A second MRZ read cannot
    # independently confirm nationality or sex.
    def source(row,key,answer,method):
        return dict(document='passport',source_file=name,page=row['page'],field_name=key,value=answer,
            text=row['text'],box=row.get('box'),local_source=True,method=method,confidence=row['confidence'])
    # Small scans may lack the surrounding labels needed by visual_fields.
    patterns={'passport_number':r'(?:Passport\s*(?:No\.?|Number)\s*:?\s*)?([A-Z]\d{8})',
              'gender':r'(?:(?:Sex|Gender)\s*:?\s*)?(M|F|MALE|FEMALE)',
              'nationality':r'Nationality\s*:?\s*([A-Z ]+)|(EGYPTIAN)'}
    for row in rows:
        if row['page']!=b['page'] or (row.get('confidence') or 0)<.90 or not row.get('box') or row['box'][1]>=b['box'][1]:continue
        for key,pattern in patterns.items():
            if match:=re.fullmatch(pattern,row['text'].strip(),re.I):
                answer=match[match.lastindex].upper()
                merge_identity(fields,key,dict(value=answer,status='needs_verification',alternatives=[answer],
                    sources=[source(row,key,answer,'local_visual_ocr')]))
    for key,value in (('passport_number',values['passport_number']),('nationality',values['nationality_code']),('gender',b['text'][20])):
        if key=='gender' and value not in ('M','F'):continue
        printed=any(s.get('page')==b['page'] and s.get('method') in ('local_visual_ocr','local_ocr','pdf_text')
                    for s in fields.get(key,{}).get('sources',[]))
        verified=key=='passport_number' or printed
        basis=('Passport number check digit passed.' if key=='passport_number' else
               'Printed field agrees with the MRZ.' if printed else 'No printed confirmation. This field has no check digit.')
        merge_identity(fields,key,dict(value=value,status='extracted' if verified else 'needs_verification',
            alternatives=[value],sources=[source(b,key,value,'verified_passport_mrz')],basis=basis))
        if not verified:fields[key]['status']='needs_verification'


def verified_fields(rows,name,previous_fields=None):
    """Verify each readable visual value against this passport's complete MRZ."""
    from datetime import datetime
    from passport_template_extractor import parse_td3
    fields=dict(previous_fields or {})
    for key,reading in visual_fields(rows,name).items():
        if key in ('passport_number','gender','nationality'):merge_identity(fields,key,reading)
        else:fields[key]=reading
    first=[r for r in rows if re.fullmatch(r'P<EGY[A-Z<]{39}',r['text']) and r.get('box')]
    second=[r for r in rows if re.fullmatch(r'[A-Z0-9<]{44}',r['text']) and not r['text'].startswith('P<') and r.get('box')]
    if len(first)!=1 or len(second)!=1:return fields
    a,b=first[0],second[0]
    # Lines must belong to one adjacent machine-readable zone on this page.
    if a['page']!=b['page'] or not 0<b['box'][1]-a['box'][1]<.12:return fields
    if min(a.get('confidence') or 0,b.get('confidence') or 0)<.90:return fields
    parsed=parse_td3(a['text'],b['text'])
    if parsed['status']!='check_digits_valid':return fields
    values=parsed['values']
    def put(key,value,source,visual=None):
        locations=list(visual.get('sources',[])) if visual else []
        locations.append(dict(document='passport',source_file=name,page=source['page'],field_name=key,value=value,
            text=source['text'],box=source['box'],local_source=True,method='verified_passport_mrz',confidence=source['confidence']))
        fields[key]=dict(value=value,status='extracted',alternatives=[value],sources=locations,
            basis='Complete MRZ passed all check digits; visual fields corroborate the transcription where available.')
    visible=fields.get('full_name')
    # The name line has no checksum: require an independent visual-zone read,
    # not a DS-160/client name, before accepting its surname/given-name split.
    if visible and visible.get('value') and _key(visible['value'])==_key(values['full_name']):
        for key in ('full_name','surname','given_names'):put(key,values[key],a,visible)
    _mrz_identity(fields,values,b,rows,name)
    for key,mrz_key in (('date_of_birth','date_of_birth_yymmdd'),('passport_expiry','expiry_date_yymmdd')):
        visual=fields.get(key)
        if not visual:continue
        try:day=datetime.strptime(visual['value'],'%d/%m/%Y').date()
        except ValueError:continue
        if day.strftime('%y%m%d')==values[mrz_key]:put(key,day.isoformat(),b,visual)
    # Issue date has no MRZ field. Keep its original high-confidence labelled
    # source and require verified birth/expiry dates and a coherent ordering.
    issued=fields.get('passport_issue')
    if issued and all(fields.get(k,{}).get('status')=='extracted' for k in ('date_of_birth','passport_expiry')):
        try:
            day=datetime.strptime(issued['value'],'%d/%m/%Y').date().isoformat()
            if fields['date_of_birth']['value']<day<fields['passport_expiry']['value']:
                fields['passport_issue']={**issued,'value':day,'status':'extracted',
                    'basis':'High-confidence label-anchored issue date in a passport with verified birth/expiry dates. Issue date is not in the MRZ.'}
        except ValueError:pass
    return fields


def read_fields(rows,name,raw,limitations=None):
    """Locate a photographed spread's identity section and retry it once locally.

    All returned coordinates remain on the original upload. The original image
    is never modified and application/client answers are never consulted.
    """
    fields=verified_fields(rows,name)
    core=('full_name','passport_number','date_of_birth','passport_issue','passport_expiry')
    if all(fields.get(k,{}).get('status')=='extracted' for k in core):return fields
    headers=[r for r in rows if r.get('box') and 'passportno' in _key(r['text']) and
             (r.get('confidence') or 0)>=.7]
    labels={LABELS.get(_key(r['text'])) for r in rows if (r.get('confidence') or 0)>=.75}
    mrz=[r for r in rows if r.get('box') and r['text'].startswith('P<EGY')]
    if len(headers)!=1 or len(mrz)!=1 or not {'date_of_birth','passport_issue','passport_expiry'}<=labels:return fields
    top=max(0,headers[0]['box'][1]-.025)
    if mrz[0]['box'][1]<=top:return fields
    from io import BytesIO
    from PIL import Image
    from offline_ocr import image_lines
    with Image.open(BytesIO(raw)) as image:
        # Small photographs benefit from a larger text recognition pass.
        box=(0,max(0,int(top*image.height)),image.width,image.height)
        crop=image.convert('RGB').crop(box)
        scale=min(2,2400/max(crop.size))
        crop=crop.resize((round(crop.width*scale),round(crop.height*scale)),Image.Resampling.LANCZOS)
        stream=BytesIO();crop.save(stream,format='PNG')
        retry=[]
        try:readings=image_lines(stream.getvalue())
        except Exception:
            if limitations is not None:limitations.append('The local passport detail re-read failed; provisional original readings were retained.')
            return fields
        for row in readings:
            x0,y0,x1,y1=row['region_normalized']
            retry.append(dict(text=row['text'],page=1,confidence=row['confidence'],method='local_ocr',
                box=[x0,(box[1]+y0*(image.height-box[1]))/image.height,x1,(box[1]+y1*(image.height-box[1]))/image.height]))
    better=verified_fields(retry,name,fields)
    for key,value in better.items():
        if key in ('passport_number','gender','nationality') or value['status']=='extracted' or key not in fields:fields[key]=value
    return fields


def _enlarged_mrz(raw,name,page,left,top,right,bottom):
    """Re-read only the strip holding the two code lines, enlarged; boxes stay on the original page."""
    from io import BytesIO
    from offline_ocr import image_lines
    if name.lower().endswith('.pdf'):
        import pymupdf
        with pymupdf.open(stream=raw,filetype='pdf') as pdf:
            rect=pdf[page-1].rect
            clip=pymupdf.Rect(left*rect.width,top*rect.height,right*rect.width,bottom*rect.height)
            png=pdf[page-1].get_pixmap(dpi=300,clip=clip,alpha=False).tobytes('png')
    else:
        from PIL import Image
        with Image.open(BytesIO(raw)) as image:
            crop=image.convert('RGB').crop((int(left*image.width),int(top*image.height),int(right*image.width),int(bottom*image.height)))
            scale=min(3,1500/crop.width)
            if scale>1:crop=crop.resize((round(crop.width*scale),round(crop.height*scale)),Image.Resampling.LANCZOS)
            stream=BytesIO();crop.save(stream,format='PNG');png=stream.getvalue()
    return [dict(text=line['text'],page=page,confidence=line['confidence'],method='local_ocr',
        box=[left+line['region_normalized'][0]*(right-left),top+line['region_normalized'][1]*(bottom-top),
             left+line['region_normalized'][2]*(right-left),top+line['region_normalized'][3]*(bottom-top)]) for line in image_lines(png)]


def _printed_name(mrz_words,truncated,rows,surnames=0):
    """Passport name words, each backed by a separate reading of the printed name on the same page.

    The name line has no check digit, so a word with no similar printed word is never accepted.
    A last word cut off by the 44-character line is completed only from the printed name."""
    from difflib import SequenceMatcher
    printed=[(word,row) for row in rows if (row.get('confidence') or 0)>=.85
             for word in re.findall(r'[A-Z]{2,}',row['text']) if not row['text'].startswith('P<')]
    words=list(mrz_words);sources=[];exact=True
    if not truncated and surnames:
        # Small print is often read without spaces: the whole name in its printed order is an exact confirmation.
        whole=''.join(words[surnames:]+words[:surnames])
        if row:=next((row for word,row in printed if word==whole and row['text'].strip()==whole),None):return words,[row]*len(words),True
    # Reserve exact matches first, sharing one pool across surname and given names.
    for index,word in enumerate(words):
        if truncated and index==len(words)-1:
            longer={w for w,_ in printed if w.startswith(word)}
            if len(longer)>1:return None
            if longer:words[index]=word=longer.pop()
        match=next((item for item in printed if item[0]==word),None)
        if match:printed.remove(match)
        sources.append(match[1] if match else None)
    for index,word in enumerate(words):
        if sources[index] is not None:continue
        best=max(printed,key=lambda item:SequenceMatcher(None,word,item[0]).ratio(),default=None)
        if not best or SequenceMatcher(None,word,best[0]).ratio()<.8:return None
        printed.remove(best);sources[index]=best[1];exact=False
    return words,sources,exact


def mrz_zone_fields(rows,name,raw,fields):
    """Read a small scanned passport from its code lines, enlarged.

    Number, birth and expiry dates are accepted only when every check digit passes. Nothing is
    repaired, and no DS-160 or client-form answer is consulted."""
    from datetime import date,datetime,timedelta
    from passport_template_extractor import parse_td3
    starts=[row for row in rows if row.get('box') and re.match(r'P<[A-Z]{3}',row['text'])]
    if len(starts)!=1:return fields
    start=starts[0];height=max(.02,start['box'][3]-start['box'][1]);page=start['page']
    top=max(0,start['box'][1]-height);bottom=min(1,start['box'][3]+2.5*height)
    left,right=max(0,start['box'][0]-.04),min(1,start['box'][2]+.04)
    zone=_enlarged_mrz(raw,name,page,left,top,right,bottom)
    first=[r for r in zone if re.fullmatch(r'P<[A-Z]{3}[A-Z<]{39}',r['text'])]
    second=[r for r in zone if re.fullmatch(r'[A-Z0-9<]{44}',r['text']) and not r['text'].startswith('P<')]
    if len(first)!=1 or len(second)!=1 or min(first[0]['confidence'],second[0]['confidence'])<.85:return fields
    a,b=first[0],second[0];parsed=parse_td3(a['text'],b['text'])
    if parsed['status']!='check_digits_valid':return fields
    values=parsed['values'];result=dict(fields)
    def put(key,value,sources,basis):
        result[key]=dict(value=value,status='extracted',alternatives=[value],basis=basis,
            sources=[dict(document='passport',source_file=name,page=row['page'],field_name=key,value=value,text=row['text'],
                box=row['box'],local_source=True,method='verified_passport_mrz',confidence=row['confidence']) for row in sources])
    checked='Passport code line; every check digit passed.'
    page_rows=[row for row in rows if row['page']==page]
    for key,reading in visual_fields(page_rows,name).items():
        if key in ('passport_number','gender','nationality'):merge_identity(result,key,reading)
    _mrz_identity(result,values,b,page_rows,name)
    # Full dates printed on this page confirm the century and provide the issue date.
    printed={}
    for row in rows:
        if row['page']!=page or (row.get('confidence') or 0)<.9:continue
        # Neighbouring dates can be read as one run: 21/05/202420/05/2031.
        glued=re.fullmatch(r'(?:\d{2}/\d{2}/(?:19|20)\d{2}){2,}',row['text'].strip())
        for text in re.findall(r'\d{2}/\d{2}/\d{4}' if glued else r'(?<!\d)\d{2}/\d{2}/\d{4}(?!\d)',row['text']):
            try:printed.setdefault(datetime.strptime(text,'%d/%m/%Y').date(),row)
            except ValueError:pass
    dates={}
    for key,code in (('date_of_birth',values['date_of_birth_yymmdd']),('passport_expiry',values['expiry_date_yymmdd'])):
        seen=[day for day in printed if day.strftime('%y%m%d')==code]
        if len(seen)==1:
            dates[key]=seen[0];put(key,seen[0].isoformat(),[b,printed[seen[0]]],checked+' The full printed date agrees.')
    birth,expiry=dates.get('date_of_birth'),dates.get('passport_expiry')
    if birth and expiry:
        between=[day for day in printed if birth<day<expiry]
        # Egyptian passports run seven years less a day, so the two printed dates confirm each other.
        if len(between)==1:
            following=expiry+timedelta(days=1)
            if following.year-between[0].year==7 and (following.month,following.day)==(between[0].month,between[0].day):
                put('passport_issue',between[0].isoformat(),[printed[between[0]]],
                    'Printed issue date, exactly seven years before the verified expiry date.')
    line=a['text'][5:];surname,given=line.split('<<',1)
    truncated=not line.endswith('<')
    surnames=[w for w in surname.split('<') if w];givens=[w for w in given.split('<') if w]
    # Line 1 must read the same at both sizes: a single reading could hide one wrong letter.
    if surnames and givens and start['text']==a['text']:
        visible=[r for r in rows if r['page']==page and r.get('box') and r['box'][3]<=start['box'][1]+.02]
        match=_printed_name(surnames+givens,truncated,visible,len(surnames))
        if match:
            words,sources,exact=match
            split=len(surnames)
            basis=('Passport code line read twice; each name also found in the printed name.' if exact else
                   'Printed name only approximately matches the MRZ. Verify the spelling.')
            for key,parts,evidence in (('surname',words[:split],sources[:split]),('given_names',words[split:],sources[split:]),
                    ('full_name',words[split:]+words[:split],sources)):
                unique=[row for i,row in enumerate(evidence) if row not in evidence[:i]]
                put(key,' '.join(parts),[a,*unique],basis)
                if not exact:result[key]['status']='needs_verification'
    return result
