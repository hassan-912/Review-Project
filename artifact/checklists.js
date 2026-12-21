// Official requirements per destination and purpose.
// Every item names its source. status: confirmed = read on the official page on `checked`;
// older = read, but the page is an older version; unconfirmed = the page could not be read, verify it yourself.
// Update `checked` whenever a source is opened again.
(function (root) {
  const SOURCES = {
    eu_egypt: {status: 'confirmed', checked: '2026-12-19', url: 'https://home-affairs.ec.europa.eu/system/files/2023-05/C-2023-2743-annex_en.PDF',
      en: 'EU list of supporting documents for applicants in Egypt, C(2023) 2743 annex', ar: 'القائمة الأوروبية الموحدة للمستندات للمتقدمين في مصر C(2023) 2743'},
    eu_rules: {status: 'confirmed', checked: '2026-12-17', url: 'https://home-affairs.ec.europa.eu/policies/schengen/visa-policy/applying-schengen-visa_en',
      en: 'European Commission: applying for a Schengen visa', ar: 'المفوضية الأوروبية: التقديم على تأشيرة شنغن'},
    visa_code: {status: 'confirmed', checked: '2026-12-17', url: 'https://eur-lex.europa.eu/eli/reg/2009/810',
      en: 'Schengen Visa Code, Regulation 810/2009, Art. 12 and 15', ar: 'قانون تأشيرات شنغن 810/2009 المادتان 12 و15'},
    es_tourism: {status: 'confirmed', checked: '2026-12-19', url: 'https://egypt.blsspainvisa.com/tourist-visit.php',
      en: 'BLS Spain Egypt: tourist visit', ar: 'BLS إسبانيا مصر: زيارة سياحية'},
    es_business: {status: 'confirmed', checked: '2026-12-19', url: 'https://egypt.blsspainvisa.com/business-visa.php',
      en: 'BLS Spain Egypt: business visa', ar: 'BLS إسبانيا مصر: تأشيرة أعمال'},
    de_visit: {status: 'older', checked: '2026-12-19', url: 'https://static.tlscontact.com/media/eg/tlscontact_documents_list_eg_en_visitor_visa.pdf',
      en: 'TLScontact Egypt, Germany visit visa list (older version: its fee is out of date)', ar: 'قائمة TLS مصر لألمانيا – زيارة (نسخة قديمة: الرسوم فيها غير محدثة)'},
    de_business: {status: 'older', checked: '2026-12-19', url: 'https://static.tlscontact.com/media/eg/tlscontact_documents_list_eg_en_business_visa.pdf',
      en: 'German Embassy Cairo business factsheet (2022 version)', ar: 'نشرة السفارة الألمانية بالقاهرة للأعمال (نسخة 2022)'},
    fr: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://france-visas.gouv.fr/web/france-visas/egypte',
      en: 'France-Visas, Egypt (site blocked automated reading)', ar: 'France-Visas مصر (الموقع منع القراءة الآلية)'},
    nl: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://www.netherlandsworldwide.nl/visa-the-netherlands/schengen-visa/apply-egypt',
      en: 'Netherlands Worldwide, Egypt (could not be read)', ar: 'هولندا حول العالم – مصر (تعذرت القراءة)'},
    gr: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://www.vfsglobal.com/one-pager/greece/egypt/english/',
      en: 'VFS Greece Egypt (could not be read)', ar: 'VFS اليونان مصر (تعذرت القراءة)'},
    it: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://ambilcairo.esteri.it/wp-content/uploads/2026/08/2.-Affari-inglese.pdf',
      en: 'Embassy of Italy Cairo checklists (could not be read)', ar: 'قوائم سفارة إيطاليا بالقاهرة (تعذرت القراءة)'},
    uk_docs: {status: 'confirmed', checked: '2026-12-19', url: 'https://www.gov.uk/government/publications/visitor-visa-guide-to-supporting-documents/guide-to-supporting-documents-visiting-the-uk',
      en: 'GOV.UK guide to supporting documents, updated 8 Oct 2026', ar: 'دليل المستندات الداعمة GOV.UK، تحديث 8 أكتوبر 2026'},
    uk_visitor: {status: 'confirmed', checked: '2026-12-19', url: 'https://www.gov.uk/standard-visitor',
      en: 'GOV.UK Standard Visitor and business activities', ar: 'GOV.UK الزائر العادي وأنشطة الأعمال'},
    us: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://travel.state.gov/content/travel/en/us-visas/tourism-visit/visitor.html',
      en: 'travel.state.gov visitor visa (site blocked automated reading)', ar: 'travel.state.gov تأشيرة الزيارة (الموقع منع القراءة الآلية)'},
    ca: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada/apply-visitor-visa.html',
      en: 'IRCC visitor visa (site could not be read)', ar: 'IRCC تأشيرة الزيارة (تعذرت القراءة)'},
    ca_business: {status: 'unconfirmed', checked: '2026-12-19', url: 'https://www.canada.ca/en/immigration-refugees-citizenship/services/visit-canada/business.html',
      en: 'IRCC business visitors (could not be read)', ar: 'IRCC زوار الأعمال (تعذرت القراءة)'},
  };

  // Document types Claude assigns while reading. Used to detect missing documents.
  const DOC_TYPES = {
    passport: ['Passport', 'جواز السفر'], old_passport: ['Old passport', 'جواز سابق'],
    application_form: ['Application form', 'استمارة الطلب'], photo: ['Photo', 'صورة شخصية'],
    flight: ['Flight booking', 'حجز الطيران'], hotel: ['Hotel booking', 'حجز الفندق'],
    itinerary: ['Travel plan', 'برنامج الرحلة'], insurance: ['Travel insurance', 'تأمين السفر'],
    bank_statement: ['Bank statement', 'كشف حساب بنكي'], hr_letter: ['Employment (HR) letter', 'خطاب جهة العمل'],
    commercial_register: ['Commercial register', 'السجل التجاري'], tax_card: ['Tax card', 'البطاقة الضريبية'],
    enrolment: ['Enrolment letter', 'إفادة قيد دراسي'], family_register: ['Family register (Kid Aely)', 'قيد عائلي'],
    national_id: ['National ID', 'بطاقة الرقم القومي'], movement_cert: ['Movement certificate (Mogamma)', 'شهادة تحركات'],
    cover_letter: ['Cover letter', 'خطاب التغطية'], invitation: ['Invitation letter', 'خطاب الدعوة'],
    company_letter: ['Sending company letter', 'خطاب الشركة الموفدة'], company_bank: ['Company bank statement', 'كشف حساب الشركة'],
    sponsor_letter: ['Sponsor letter', 'خطاب الكفيل'], previous_visas: ['Previous visas', 'تأشيرات سابقة'],
    residence_permit: ['Residence permit', 'إقامة'], other: ['Other', 'أخرى'],
  };

  // when: always | employee | owner | student | first | multi | nonEgyptian
  const it = (id, docs, when, src, en, ar, level = 'required') => ({id, docs, when, src, en, ar, level});

  const SCHENGEN_BASE = [
    it('sch_form', ['application_form'], 'always', 'eu_rules', 'Signed Schengen application form', 'استمارة شنغن موقعة'),
    it('sch_passport', ['passport'], 'always', 'visa_code', 'Passport issued within the last 10 years, valid 3 months after leaving Schengen, 2 blank pages', 'جواز صادر خلال 10 سنوات، صالح 3 أشهر بعد مغادرة شنغن، وبه صفحتان فارغتان'),
    it('sch_photo', ['photo'], 'always', 'eu_rules', 'Recent photo', 'صورة حديثة'),
    it('sch_insurance', ['insurance'], 'always', 'visa_code', 'Medical insurance of at least EUR 30,000, all Schengen states, whole stay, with repatriation', 'تأمين طبي لا يقل عن 30,000 يورو لكل دول شنغن وطوال الإقامة ويشمل الإعادة للوطن'),
    it('sch_transport', ['flight'], 'always', 'eu_egypt', 'Proof of transport and itinerary', 'إثبات وسيلة السفر وخط السير'),
    it('sch_accommodation', ['hotel', 'invitation'], 'always', 'eu_egypt', 'Proof of accommodation (a confirmed reservation is enough)', 'إثبات الإقامة (يكفي حجز مؤكد)'),
    it('sch_bank', ['bank_statement'], 'always', 'eu_egypt', 'Original bank statements, bank stamp and signature, translated, last 6 months', 'كشوف حساب أصلية مختومة وموقعة من البنك ومترجمة لآخر 6 أشهر'),
    it('sch_employee', ['hr_letter'], 'employee', 'eu_egypt', 'Employment certificate with recruitment date, position and salary', 'شهادة عمل بتاريخ التعيين والوظيفة والراتب'),
    it('sch_owner', ['commercial_register', 'tax_card'], 'owner', 'eu_egypt', 'Original commercial register and tax card', 'السجل التجاري والبطاقة الضريبية الأصليان'),
    it('sch_student', ['enrolment'], 'student', 'eu_egypt', 'Proof of enrolment', 'إثبات القيد الدراسي'),
    it('sch_family', ['family_register'], 'always', 'eu_egypt', 'Family register extract (Kid Aely) for family ties and marital status', 'قيد عائلي لإثبات الروابط الأسرية والحالة الاجتماعية'),
    it('sch_movement', ['movement_cert'], 'first', 'eu_egypt', 'Movement certificate (Mogamma) for first-time applicants or lost passport', 'شهادة تحركات لأول مرة أو عند فقد الجواز'),
    it('sch_residence', ['residence_permit'], 'nonEgyptian', 'eu_egypt', 'Non-Egyptians: legal residence in Egypt valid 3 months after leaving', 'لغير المصريين: إقامة سارية 3 أشهر بعد المغادرة'),
  ];
  const SCHENGEN_TOURISM = [
    it('sch_leave', ['hr_letter'], 'employee', 'eu_egypt', 'Employees: confirmation of leave approval', 'للموظفين: موافقة على الإجازة'),
    it('sch_itinerary', ['itinerary'], 'multi', 'eu_egypt', 'Trip itinerary when visiting more than one Schengen country', 'برنامج رحلة عند زيارة أكثر من دولة شنغن'),
  ];
  const SCHENGEN_BUSINESS = [
    it('sch_invitation', ['invitation'], 'always', 'eu_egypt', 'Invitation on company paper, stamped and signed: company address and contacts, nature of business, signer name and position, purpose and duration, who pays', 'دعوة على ورق الشركة مختومة وموقعة: العنوان وجهات الاتصال، طبيعة النشاط، اسم ووظيفة الموقّع، الغرض والمدة، ومن يتحمل التكاليف'),
    it('sch_sending', ['company_letter'], 'always', 'eu_egypt', 'Sending company statement: applicant name, position, salary, years employed, purpose, contract, who pays; plus its registry and tax card copy', 'خطاب الشركة الموفدة: الاسم والوظيفة والراتب وسنوات العمل والغرض والعقد ومن يتحمل التكاليف، مع صورة سجلها وبطاقتها الضريبية'),
  ];

  const EXTRA = {
    es: {
      both: [
        it('es_old_passports', ['old_passport', 'previous_visas'], 'first', 'es_tourism', 'Old passports covering the last 7 years with no gaps, if no Schengen visa yet', 'الجوازات القديمة لآخر 7 سنوات دون فجوات إن لم توجد تأشيرة شنغن'),
        it('es_id', ['national_id'], 'always', 'es_tourism', 'Copy of the national ID, translated', 'صورة الرقم القومي مترجمة'),
        it('es_hr', ['hr_letter'], 'employee', 'es_tourism', 'Original signed and stamped HR letter with leave approval; valid 3 months', 'خطاب عمل أصلي مختوم وموقع بموافقة الإجازة؛ صالح 3 أشهر'),
        it('es_bank_age', ['bank_statement'], 'always', 'es_tourism', 'Bank statement valid one month from its end date', 'كشف الحساب صالح شهراً من تاريخ نهايته'),
      ],
      business: [it('es_invite_age', ['invitation'], 'always', 'es_business', 'Invitation letter valid 3 months', 'خطاب الدعوة صالح 3 أشهر')],
    },
    de: {
      both: [
        it('de_translation', null, 'always', 'de_visit', 'Every Arabic document has a certified German or English translation (Mogamma certificate excepted)', 'كل مستند عربي مترجم ترجمة معتمدة للألمانية أو الإنجليزية (عدا شهادة التحركات)'),
        it('de_hr', ['hr_letter'], 'employee', 'de_visit', 'Employer letter: position, start date, monthly income, leave with start and end dates', 'خطاب العمل: الوظيفة وتاريخ البدء والدخل الشهري والإجازة ببدايتها ونهايتها'),
        it('de_company_bank', ['company_bank'], 'employee', 'de_visit', 'Private-sector employees: company bank statements', 'موظفو القطاع الخاص: كشوف حساب الشركة'),
        it('de_hotel_pin', ['hotel'], 'always', 'de_business', 'Hotel reservation with booking number or PIN', 'حجز فندق برقم الحجز أو PIN'),
      ],
      business: [
        it('de_invite', ['invitation'], 'always', 'de_business', 'Invitation from a German company with address, phone, e-mail, business area, purpose, duration, inviter passport copy, cost declaration §§66-68 AufenthG', 'دعوة من شركة ألمانية بالعنوان والهاتف والبريد والنشاط والغرض والمدة وصورة جواز الداعي وإقرار تحمل التكاليف §§66-68'),
        it('de_own_bank', ['bank_statement'], 'always', 'de_business', 'Own bank statements are required even when the company pays', 'كشوف الحساب الشخصية مطلوبة حتى لو تحملت الشركة التكاليف'),
        it('de_owner_bank', ['company_bank'], 'owner', 'de_business', 'Self-employed: stamped company bank statements, last 6 months', 'لأصحاب الأعمال: كشوف حساب الشركة المختومة لآخر 6 أشهر'),
      ],
    },
    fr: {both: [it('fr_check', null, 'always', 'fr', 'France-specific list not confirmed today: open France-Visas and the TLScontact list', 'قائمة فرنسا الخاصة غير مؤكدة اليوم: راجع France-Visas وقائمة TLS', 'recommended')]},
    nl: {both: [it('nl_check', null, 'always', 'nl', 'Netherlands-specific list not confirmed today: open the VFS checklist', 'قائمة هولندا الخاصة غير مؤكدة اليوم: راجع قائمة VFS', 'recommended')]},
    gr: {both: [it('gr_old_passports', ['old_passport', 'previous_visas'], 'first', 'gr', 'Older passports covering 7 years (search excerpt: gap no more than 3 months) — verify', 'جوازات سابقة تغطي 7 سنوات (من مقتطف بحث: فجوة لا تتجاوز 3 أشهر) — للتحقق', 'recommended')]},
    it: {business: [it('it_invite_template', ['invitation'], 'always', 'it', 'Invitation on the embassy business template, stamped and signed by the legal representative (search excerpt) — verify', 'دعوة على نموذج السفارة مختومة وموقعة من الممثل القانوني (من مقتطف بحث) — للتحقق', 'recommended')]},
  };

  const UK = {
    both: [
      it('uk_passport', ['passport'], 'always', 'uk_visitor', 'Passport valid for the whole stay', 'جواز صالح طوال مدة الإقامة'),
      it('uk_funds', ['bank_statement'], 'always', 'uk_docs', 'Bank statements showing the origin of the funds (less than 1 year old)', 'كشوف حساب توضح مصدر الأموال (أحدث من سنة)'),
      it('uk_employee', ['hr_letter'], 'employee', 'uk_docs', 'Employer letter on headed paper: role, salary, length of employment', 'خطاب عمل على ورق رسمي: الوظيفة والراتب ومدة العمل'),
      it('uk_owner', ['commercial_register', 'tax_card'], 'owner', 'uk_docs', 'Self-employed: business registration or recent invoices', 'لأصحاب الأعمال: تسجيل النشاط أو فواتير حديثة'),
      it('uk_translation', null, 'always', 'uk_docs', 'Translations: full, verifiable, with translator confirmation, date, full name, signature and contact details', 'الترجمة كاملة وقابلة للتحقق مع إقرار المترجم والتاريخ والاسم الكامل والتوقيع وبيانات الاتصال'),
      it('uk_sponsor', ['sponsor_letter'], 'sponsored', 'uk_docs', 'If someone else pays: their support, relationship and funds', 'إن كان هناك ممول: إثبات الدعم وصلة القرابة وأمواله'),
    ],
    business: [it('uk_business', ['invitation', 'company_letter'], 'always', 'uk_visitor', 'Letter from the event organiser or the UK company; activity must be permitted (meetings, conferences, negotiating, site visits), no work for a UK company', 'خطاب من منظم الفعالية أو الشركة البريطانية؛ ويكون النشاط مسموحاً (اجتماعات ومؤتمرات وتفاوض وزيارات مواقع) دون عمل لشركة بريطانية')],
  };

  const USA = {
    both: [
      it('us_ds160', ['application_form'], 'always', 'us', 'DS-160 confirmation page; every answer must match the passport and documents', 'صفحة تأكيد DS-160؛ وكل إجابة تطابق الجواز والمستندات', 'required'),
      it('us_passport', ['passport'], 'always', 'us', 'Valid passport (validity rule not confirmed today)', 'جواز ساري (قاعدة الصلاحية غير مؤكدة اليوم)'),
      it('us_ties', ['hr_letter', 'commercial_register', 'enrolment', 'bank_statement'], 'always', 'us', 'Proof of ties and funds to bring to the interview (not confirmed today)', 'إثبات الروابط والقدرة المالية للمقابلة (غير مؤكد اليوم)', 'recommended'),
    ],
    business: [it('us_business', ['invitation', 'company_letter'], 'always', 'us', 'Business purpose letter or invitation (not confirmed today)', 'خطاب غرض الأعمال أو دعوة (غير مؤكد اليوم)', 'recommended')],
  };

  const CANADA = {
    both: [
      it('ca_form', ['application_form'], 'always', 'ca', 'IRCC visitor application forms (not confirmed today)', 'استمارات IRCC للزيارة (غير مؤكد اليوم)'),
      it('ca_passport', ['passport'], 'always', 'ca', 'Valid passport (not confirmed today)', 'جواز ساري (غير مؤكد اليوم)'),
      it('ca_funds', ['bank_statement'], 'always', 'ca', 'Proof of funds for the stay (not confirmed today)', 'إثبات القدرة المالية (غير مؤكد اليوم)'),
      it('ca_ties', ['hr_letter', 'commercial_register', 'enrolment'], 'always', 'ca', 'Proof of ties to Egypt: job, business or studies (not confirmed today)', 'إثبات الارتباط بمصر: عمل أو نشاط أو دراسة (غير مؤكد اليوم)', 'recommended'),
      it('ca_translation', null, 'always', 'ca', 'Documents not in English or French need a translation; translator rules not confirmed today', 'المستندات بغير الإنجليزية أو الفرنسية تحتاج ترجمة؛ قواعد المترجم غير مؤكدة اليوم', 'recommended'),
    ],
    business: [it('ca_business', ['invitation'], 'always', 'ca_business', 'Invitation from the Canadian business (not confirmed today)', 'دعوة من الشركة الكندية (غير مؤكد اليوم)', 'recommended')],
  };

  const DESTINATIONS = {
    es: {en: 'Spain', ar: 'إسبانيا', group: 'schengen'}, fr: {en: 'France', ar: 'فرنسا', group: 'schengen'},
    de: {en: 'Germany', ar: 'ألمانيا', group: 'schengen'}, nl: {en: 'Netherlands', ar: 'هولندا', group: 'schengen'},
    gr: {en: 'Greece', ar: 'اليونان', group: 'schengen'}, it: {en: 'Italy', ar: 'إيطاليا', group: 'schengen'},
    us: {en: 'USA (B1/B2)', ar: 'أمريكا (B1/B2)', group: 'us'}, uk: {en: 'United Kingdom (Standard Visitor)', ar: 'المملكة المتحدة (زائر عادي)', group: 'uk'},
    ca: {en: 'Canada (visitor visa)', ar: 'كندا (تأشيرة زيارة)', group: 'ca'},
  };

  function checklist(dest, purpose) {
    const d = DESTINATIONS[dest];
    if (!d) return [];
    const pick = set => [...(set.both || []), ...(set[purpose] || [])];
    if (d.group === 'schengen') {
      return [...SCHENGEN_BASE, ...(purpose === 'business' ? SCHENGEN_BUSINESS : SCHENGEN_TOURISM), ...pick(EXTRA[dest] || {})];
    }
    return pick({uk: UK, us: USA, ca: CANADA}[d.group]);
  }

  const api = {SOURCES, DOC_TYPES, DESTINATIONS, checklist};
  if (typeof module !== 'undefined') module.exports = api; else root.MG_CHECKLISTS = api;
})(typeof window !== 'undefined' ? window : globalThis);
