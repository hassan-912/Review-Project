"""English/Arabic strings for Gemini extraction, registered into i18n.STRINGS on import."""
from i18n import _add

_add('gemini_wait', "Waiting {seconds} s for Gemini's per-minute limit…",
     'في انتظار {seconds} ثانية بسبب حد الطلبات في الدقيقة لدى Gemini…')
_add('gemini_reading', 'Gemini is reading the documents…', 'يقرأ Gemini المستندات…')
_add('extracted_heading', 'Extracted data', 'البيانات المستخرجة')
_add('extracted_engine_gemini', 'Read by {model}. Every value was checked by code.',
     'قرأها {model}. تم فحص كل قيمة برمجيًا.')
_add('extracted_engine_local', 'Read locally: Gemini extraction was not used for this review.',
     'قُرئت محليًا: لم تُستخدم قراءة Gemini في هذه المراجعة.')
_add('extracted_low_count', '{count} value(s) need checking against the original.',
     '{count} قيمة تحتاج إلى مراجعة مع المستند الأصلي.')
_add('gemini_partial', 'Gemini returned no values for: {files}. Check these files yourself.',
     'لم يُرجع Gemini أي قيم من: {files}. يُرجى مراجعة هذه الملفات يدويًا.')
_add('extra_papers_not_read', 'Not checked, the connection was too slow: {files}. Check these files yourself.',
     'لم تُفحص بسبب بطء الاتصال: {files}. يُرجى مراجعة هذه الملفات يدويًا.')
_add('review_incomplete_files', 'This review is NOT complete: {files} could not be read. Do not rely on it. Press Review to run it again.',
     'هذه المراجعة غير مكتملة: تعذرت قراءة {files}. لا تعتمد عليها. اضغط «مراجعة» لإعادتها.')
_add('review_incomplete', 'This review is NOT complete: the documents could not be read. Do not rely on it. Press Review to run it again.',
     'هذه المراجعة غير مكتملة: تعذرت قراءة المستندات. لا تعتمد عليها. اضغط «مراجعة» لإعادتها.')
_add('gemini_status_unavailable', 'Gemini extraction was unavailable, so the local reading was used. You can run the review again.',
     'تعذرت قراءة Gemini، لذلك استُخدمت القراءة المحلية. يمكنك إعادة المراجعة.')
_add('gemini_status_timeout', 'Gemini did not answer in time, so the local reading was used. You can run the review again.',
     'لم يستجب Gemini في الوقت المحدد، لذلك استُخدمت القراءة المحلية. يمكنك إعادة المراجعة.')
_add('gemini_status_daily_limit', "Today's Gemini requests are used up (resets {reset}). The local reading was used.",
     'انتهت طلبات Gemini لهذا اليوم (يُعاد التعيين {reset}). استُخدمت القراءة المحلية.')
_add('gemini_status_blocked_free_tier', 'Gemini is on the free tier, so no client files were sent. An admin must set a paid key (GEMINI_BILLING_TIER=paid).',
     'مفتاح Gemini على الفئة المجانية، لذلك لم تُرسل ملفات العملاء. يجب على المسؤول ضبط مفتاح مدفوع (GEMINI_BILLING_TIER=paid).')
_add('gemini_status_not_ready', 'Gemini extraction is not set up yet: the database update for request limits has not been applied.',
     'لم يتم إعداد قراءة Gemini بعد: لم يُطبَّق تحديث قاعدة البيانات الخاص بحدود الطلبات.')
_add('gemini_requests_left', 'Gemini requests left today: {left} / {limit} for {model} (resets {reset})',
     'طلبات Gemini المتبقية اليوم: {left} / {limit} لـ {model} (يُعاد التعيين {reset})')
_add('confidence_high', 'High', 'عالية')
_add('confidence_medium', 'Medium', 'متوسطة')
_add('confidence_low', 'Check', 'تحقق')
_add('extracted_col_field', 'Field', 'الحقل')
_add('extracted_col_value', 'Value', 'القيمة')
_add('extracted_col_confidence', 'Confidence', 'الثقة')
_add('extracted_col_page', 'Page', 'الصفحة')
_add('extracted_col_source', 'Printed text', 'النص المطبوع')
_add('extracted_reasons', 'Why', 'السبب')
_add('extracted_pages', 'pages {pages}', 'الصفحات {pages}')

DOC_TYPE_LABELS = {
    'passport': ('Passport', 'جواز السفر'), 'national_id': ('National ID', 'بطاقة الرقم القومي'),
    'application_form': ('Visa application form', 'استمارة طلب التأشيرة'), 'hotel_booking': ('Hotel booking', 'حجز الفندق'),
    'flight_booking': ('Flight booking', 'حجز الطيران'), 'insurance': ('Travel insurance', 'تأمين السفر'),
    'bank_statement': ('Bank statement', 'كشف الحساب البنكي'), 'hr_letter': ('HR letter', 'خطاب جهة العمل'),
    'commercial_register': ('Commercial register', 'السجل التجاري'), 'sponsor_letter': ('Sponsor letter', 'خطاب الكفيل'),
    'family_record': ('Family record', 'قيد عائلي'), 'old_visa': ('Previous visa', 'تأشيرة سابقة'),
    'refusal_letter': ('Refusal letter', 'خطاب الرفض'), 'motivation_letter': ('Motivation letter', 'الخطاب التحفيزي'),
    'travel_plan': ('Travel plan', 'خطة الرحلة'), 'appointment_letter': ('Appointment letter', 'خطاب الموعد'),
}
for _key, (_en, _ar) in DOC_TYPE_LABELS.items():
    _add('doctype_' + _key, _en, _ar)

FIELD_LABELS = {
    'surname': ('Surname', 'اللقب'), 'given_names': ('Given names', 'الأسماء'), 'passport_number': ('Passport number', 'رقم الجواز'),
    'nationality': ('Nationality', 'الجنسية'), 'sex': ('Sex', 'النوع'), 'date_of_birth': ('Date of birth', 'تاريخ الميلاد'),
    'place_of_birth': ('Place of birth', 'محل الميلاد'), 'issue_date': ('Issue date', 'تاريخ الإصدار'),
    'expiry_date': ('Expiry date', 'تاريخ الانتهاء'), 'national_id_number': ('National ID number', 'الرقم القومي'),
    'full_name': ('Full name', 'الاسم الكامل'), 'passport_issue': ('Passport issue date', 'تاريخ إصدار الجواز'),
    'passport_expiry': ('Passport expiry date', 'تاريخ انتهاء الجواز'), 'destination_country': ('Destination country', 'دولة الوجهة'),
    'intended_arrival': ('Intended arrival', 'تاريخ الوصول'), 'intended_departure': ('Intended departure', 'تاريخ المغادرة'),
    'occupation': ('Occupation', 'المهنة'), 'employer': ('Employer', 'جهة العمل'), 'guest_name': ('Guest name', 'اسم النزيل'),
    'hotel_name': ('Hotel', 'الفندق'), 'city': ('City', 'المدينة'), 'check_in': ('Check-in', 'تسجيل الوصول'),
    'check_out': ('Check-out', 'تسجيل المغادرة'), 'nights': ('Nights', 'عدد الليالي'), 'total_price': ('Total price', 'السعر الإجمالي'),
    'currency': ('Currency', 'العملة'), 'booking_reference': ('Booking reference', 'رقم الحجز'),
    'passenger_name': ('Passenger name', 'اسم المسافر'), 'outbound_date': ('Outbound date', 'تاريخ الذهاب'),
    'outbound_from': ('Outbound from', 'الذهاب من'), 'outbound_to': ('Outbound to', 'الذهاب إلى'),
    'outbound_departure_time': ('Outbound departure time', 'وقت إقلاع الذهاب'),
    'outbound_arrival_date': ('Outbound arrival date', 'تاريخ وصول الذهاب'),
    'outbound_arrival_time': ('Outbound arrival time', 'وقت وصول الذهاب'), 'return_date': ('Return date', 'تاريخ العودة'),
    'return_from': ('Return from', 'العودة من'), 'return_to': ('Return to', 'العودة إلى'),
    'return_departure_time': ('Return departure time', 'وقت إقلاع العودة'), 'insured_name': ('Insured name', 'اسم المؤمَّن عليه'),
    'policy_number': ('Policy number', 'رقم الوثيقة'), 'valid_from': ('Valid from', 'صالح من'), 'valid_until': ('Valid until', 'صالح حتى'),
    'coverage_amount': ('Coverage amount', 'مبلغ التغطية'), 'holder_name': ('Holder name', 'اسم صاحب الحساب'),
    'account_number': ('Account number', 'رقم الحساب'), 'period_start': ('Period start', 'بداية الفترة'),
    'period_end': ('Period end', 'نهاية الفترة'), 'opening_balance': ('Opening balance', 'الرصيد الافتتاحي'),
    'closing_balance': ('Closing balance', 'الرصيد الختامي'), 'total_credits': ('Total credits', 'إجمالي الإيداعات'),
    'total_debits': ('Total debits', 'إجمالي المسحوبات'), 'largest_credit_date': ('Largest credit date', 'تاريخ أكبر إيداع'),
    'largest_credit_amount': ('Largest credit', 'أكبر إيداع'), 'employee_name': ('Employee name', 'اسم الموظف'),
    'employer_name': ('Employer', 'جهة العمل'), 'job_title': ('Job title', 'المسمى الوظيفي'), 'hire_date': ('Hire date', 'تاريخ التعيين'),
    'monthly_salary': ('Monthly salary', 'الراتب الشهري'), 'salary_currency': ('Salary currency', 'عملة الراتب'),
    'leave_start': ('Leave start', 'بداية الإجازة'), 'leave_end': ('Leave end', 'نهاية الإجازة'),
    'leave_approved': ('Leave approval', 'اعتماد الإجازة'), 'company_name': ('Company', 'الشركة'), 'owner_name': ('Owner', 'المالك'),
    'registration_number': ('Registration number', 'رقم القيد'), 'activity': ('Activity', 'النشاط'),
    'sponsor_name': ('Sponsor', 'الكفيل'), 'relationship': ('Relationship', 'صلة القرابة'), 'applicant_name': ('Applicant', 'مقدم الطلب'),
    'sponsor_id_number': ('Sponsor ID number', 'رقم هوية الكفيل'), 'spouse_name': ('Spouse', 'الزوج/الزوجة'),
    'children_count': ('Children', 'عدد الأبناء'), 'marriage_date': ('Marriage date', 'تاريخ الزواج'), 'country': ('Country', 'الدولة'),
    'visa_number': ('Visa number', 'رقم التأشيرة'), 'refusal_date': ('Refusal date', 'تاريخ الرفض'), 'reasons': ('Reasons', 'الأسباب'),
    'arrival': ('Arrival', 'الوصول'), 'departure': ('Departure', 'المغادرة'), 'purpose': ('Purpose', 'الغرض'),
    'cities': ('Cities', 'المدن'), 'appointment_date': ('Appointment date', 'تاريخ الموعد'),
    'appointment_time': ('Appointment time', 'وقت الموعد'),
}
for _key, (_en, _ar) in FIELD_LABELS.items():
    _add('xfield_' + _key, _en, _ar)
_add('extracted_show_on_document', 'Show a value on the document', 'اعرض قيمة على المستند')
_add('extracted_no_fields', 'No values were read from this document.', 'لم تُقرأ أي قيم من هذا المستند.')
_add('cost_col_purpose', 'Purpose', 'الغرض')
_add('cost_purpose_extraction', 'Extraction', 'قراءة المستندات')
_add('cost_purpose_review', 'Review', 'المراجعة')
_add('cost_context_inline_file', 'Whole file sent to Gemini', 'الملف كاملاً أُرسل إلى Gemini')
