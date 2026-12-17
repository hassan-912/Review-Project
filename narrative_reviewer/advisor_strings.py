"""English/Arabic strings for the whole-file advice, registered into i18n.STRINGS on import."""
import gemini_strings  # noqa: F401
from i18n import _add

for _key, _en, _ar in (
    ('advice_heading', 'Does the whole file match?', 'هل الملف متطابق بالكامل؟'),
    ('advice_working', 'Comparing the whole file and writing recommendations…', 'جارٍ مقارنة الملف بالكامل وكتابة التوصيات…'),
    ('advice_failed', 'The whole-file comparison could not be completed. The checks below are not affected.',
     'تعذر إكمال مقارنة الملف بالكامل. لم تتأثر الفحوصات أدناه.'),
    ('advice_verdict_consistent', 'The documents that were read agree with each other.', 'المستندات التي تمت قراءتها متطابقة مع بعضها.'),
    ('advice_verdict_inconsistent', 'The documents do not fully match. Fix the items in red.', 'المستندات غير متطابقة بالكامل. يُرجى تصحيح البنود الحمراء.'),
    ('advice_verdict_unclear', 'No conflict found, but some items could not be confirmed.', 'لم يُعثر على تعارض، لكن تعذر تأكيد بعض البنود.'),
    ('advice_unread', 'Not compared, because these files could not be read: {files}. Run the review again.',
     'لم تتم مقارنة هذه الملفات لتعذر قراءتها: {files}. يُرجى إعادة المراجعة.'),
    ('advice_status_match', 'Matches', 'متطابق'), ('advice_status_mismatch', 'Does not match', 'غير متطابق'),
    ('advice_status_unclear', 'Check it', 'يحتاج إلى مراجعة'),
    ('advice_topic_identity', 'Identity', 'الهوية'), ('advice_topic_passport', 'Passport', 'جواز السفر'),
    ('advice_topic_trip_dates', 'Trip dates', 'تواريخ السفر'), ('advice_topic_destination', 'Destination', 'الوجهة'),
    ('advice_topic_accommodation', 'Accommodation', 'الإقامة'), ('advice_topic_transport', 'Transport', 'المواصلات'),
    ('advice_topic_insurance', 'Insurance', 'التأمين'), ('advice_topic_employment', 'Work', 'العمل'),
    ('advice_topic_finances', 'Finances', 'الوضع المالي'), ('advice_topic_family', 'Family', 'الأسرة'),
    ('advice_topic_purpose', 'Purpose of travel', 'الغرض من السفر'), ('advice_topic_other', 'Other', 'أخرى'),
    ('advice_col_document', 'Document', 'المستند'), ('advice_col_file', 'File', 'الملف'),
    ('advice_col_certain', 'Clear reading?', 'قراءة واضحة؟'), ('advice_yes', 'Yes', 'نعم'), ('advice_check_it', 'Check it', 'يحتاج إلى مراجعة'),
    ('advice_recommendations', 'What to change in the file', 'ما يجب تعديله في الملف'),
    ('advice_must_fix', 'Must fix', 'يجب التصحيح'), ('advice_should_fix', 'Should fix', 'يُفضل التصحيح'), ('advice_optional', 'Optional', 'اختياري'),
    ('advice_drafts', 'Drafts for the client to confirm', 'مسودات يجب أن يؤكدها العميل'),
    ('advice_letter', 'Motivation letter', 'خطاب الدافع'), ('advice_plan', 'Travel plan', 'خطة السفر'),
    ('advice_placeholders', 'Fill in: {items}', 'يُرجى استكمال: {items}'),
    ('advice_unsupported', 'These details are not in the file. Check or remove them: {items}', 'هذه التفاصيل غير موجودة في الملف. راجعها أو احذفها: {items}'),
    ('advice_download_letter', 'Download letter (Word)', 'تحميل الخطاب (Word)'), ('advice_download_plan', 'Download plan (Word)', 'تحميل الخطة (Word)'),
    ('advice_plan_date', 'Date', 'التاريخ'), ('advice_plan_city', 'City', 'المدينة'), ('advice_plan_plan', 'Plan', 'البرنامج'),
    ('advice_plan_transport', 'Transport', 'المواصلات'), ('advice_plan_overnight', 'Overnight', 'المبيت'),
):
    _add(_key, _en, _ar)
