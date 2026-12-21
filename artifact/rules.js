// Exact checks. No AI here: every finding comes from facts Claude read, with their quotes.
// A conflict that rests on a fact read from an image (or a quote not found in the PDF text)
// is reported as "verify", never as a proven error.
(function (root) {
  const CODES = {
    name_mismatch: ['Name differs from passport', 'الاسم مختلف عن الجواز'],
    name_partial: ['Name form differs from passport', 'صيغة الاسم مختلفة عن الجواز'],
    passport_number_mismatch: ['Passport number differs', 'رقم الجواز مختلف'],
    birth_date_mismatch: ['Birth date differs', 'تاريخ الميلاد مختلف'],
    national_id_birth: ['National ID does not match birth date', 'الرقم القومي لا يطابق تاريخ الميلاد'],
    passport_validity: ['Passport validity too short', 'صلاحية الجواز غير كافية'],
    passport_too_old: ['Passport issued more than 10 years ago', 'الجواز صادر منذ أكثر من 10 سنوات'],
    arrival_checkin: ['Arrival and first check-in differ', 'الوصول وأول تسجيل دخول مختلفان'],
    return_checkout: ['Last check-out and return flight differ', 'آخر مغادرة للفندق ورحلة العودة مختلفتان'],
    hotel_gap: ['Nights without accommodation', 'ليالٍ بدون إقامة'],
    hotel_overlap: ['Overlapping hotel bookings', 'حجوزات فنادق متداخلة'],
    nights_wrong: ['Nights do not match dates', 'عدد الليالي لا يطابق التواريخ'],
    insurance_dates: ['Insurance does not cover the trip', 'التأمين لا يغطي الرحلة'],
    insurance_amount: ['Insurance below EUR 30,000', 'التأمين أقل من 30,000 يورو'],
    leave_dates: ['Leave does not cover working days', 'الإجازة لا تغطي أيام العمل'],
    bank_period: ['Bank statement shorter than 6 months', 'كشف الحساب أقل من 6 أشهر'],
    bank_stale: ['Bank statement too old', 'كشف الحساب قديم'],
    letter_stale: ['Letter too old', 'الخطاب قديم'],
    future_date: ['Document dated in the future', 'مستند بتاريخ مستقبلي'],
    stay_over_90: ['Stay longer than 90 days', 'الإقامة أطول من 90 يوماً'],
    main_destination: ['Wrong embassy for the main destination', 'السفارة لا تطابق الوجهة الرئيسية'],
    invitation_dates: ['Invitation dates differ from trip', 'تواريخ الدعوة مختلفة عن الرحلة'],
    missing_document: ['Missing document', 'مستند ناقص'],
    translation_mismatch: ['Translation differs from the Arabic original', 'الترجمة مختلفة عن الأصل العربي'],
    translation_missing: ['No translation found for an Arabic document', 'مستند عربي من غير ترجمة'],
    // Categories Claude uses for judgement findings
    story: ['Trip story does not add up', 'قصة الرحلة غير متسقة'],
    cover_letter: ['Cover letter problem', 'مشكلة في خطاب التغطية'],
    translation: ['Translation problem', 'مشكلة في الترجمة'],
    funds: ['Funds or bank problem', 'مشكلة في الأموال أو الحساب'],
    employment: ['Employment document problem', 'مشكلة في مستند العمل'],
    invitation_content: ['Invitation content problem', 'مشكلة في محتوى الدعوة'],
    itinerary: ['Travel plan problem', 'مشكلة في برنامج الرحلة'],
    insurance_terms: ['Insurance terms problem', 'مشكلة في شروط التأمين'],
    form_answers: ['Application form answer problem', 'مشكلة في إجابات الاستمارة'],
    spelling: ['Spelling or leftover text', 'خطأ إملائي أو نص متبقٍ'],
    unreadable: ['Unreadable page', 'صفحة غير مقروءة'],
    other: ['Other', 'أخرى'],
  };

  const FACT_NAMES = {birth_date: ['birth date', 'تاريخ الميلاد'], passport_issue_date: ['passport issue date', 'تاريخ إصدار الجواز'],
    passport_expiry_date: ['passport expiry date', 'تاريخ انتهاء الجواز'], document_issue_date: ['issue date', 'تاريخ الإصدار'],
    employment_start_date: ['start date', 'تاريخ التعيين'], statement_start: ['statement start', 'بداية الكشف'], statement_end: ['statement end', 'نهاية الكشف'],
    leave_start: ['leave start', 'بداية الإجازة'], leave_end: ['leave end', 'نهاية الإجازة'], national_id_number: ['national ID number', 'الرقم القومي'],
    passport_number: ['passport number', 'رقم الجواز'], salary: ['salary', 'الراتب'], closing_balance: ['balance', 'الرصيد']};
  const DAY = 86400000;
  const day = s => {
    if (typeof s !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
    const t = Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
    return Number.isNaN(t) ? null : t / DAY;
  };
  const iso = d => new Date(d * DAY).toISOString().slice(0, 10);
  const addMonths = (d, m) => {
    const x = new Date(d * DAY);
    const t = Date.UTC(x.getUTCFullYear(), x.getUTCMonth() + m, x.getUTCDate());
    return t / DAY;
  };
  const weekday = d => new Date(d * DAY).getUTCDay(); // 0 Sunday … 6 Saturday

  const norm = s => String(s || '').toUpperCase().normalize('NFKD').replace(/[̀-ͯ]/g, '')
    .replace(/\b(MR|MRS|MS|MISS|DR)\b\.?/g, ' ').replace(/[^A-Z؀-ۿ ]+/g, ' ').trim().split(/\s+/).filter(Boolean);
  const latin = t => t.every(w => /^[A-Z]+$/.test(w));

  // Facts: doc.facts = [{key, value, quote, page, verified}]
  const fact = (doc, key) => (doc.facts || []).find(f => f.key === key && f.value != null && f.value !== '');
  const where = (doc, f) => ({file: doc.file, id: doc.id, page: f ? f.page : null, quote: f ? f.quote : '', box: f && f.box});

  function review(input) {
    const {docs = [], dest, group, purpose, profile = {}, today} = input;
    const out = [];
    const now = day(today);
    const add = (code, level, en, ar, places, fixEn, fixAr, trusted = true) =>
      out.push({code, level: !trusted && level === 'must' ? 'verify' : level, en, ar, where: places.filter(Boolean), fix: {en: fixEn, ar: fixAr}, source: 'rule'});
    const ok = (...fs) => fs.every(f => !f || f.verified !== false);

    const mine = docs.filter(d => !d.person || d.person === 'applicant');
    const passport = mine.find(d => d.type === 'passport');
    const P = k => passport && fact(passport, k);

    // 1. Identity
    if (passport) {
      const given = P('given_names'), sur = P('surname'), full = P('full_name');
      const pTokens = given && sur ? [...norm(given.value), ...norm(sur.value)] : full ? norm(full.value) : [];
      const short = given && sur ? [norm(given.value)[0], ...norm(sur.value)] : null;
      const same = (a, b) => a.length === b.length && [...a].sort().join() === [...b].sort().join();
      if (pTokens.length && latin(pTokens)) {
        for (const d of mine) {
          if (d === passport) continue;
          const f = fact(d, 'full_name');
          if (!f) continue;
          const t = norm(f.value);
          if (!t.length || !latin(t)) continue; // another alphabet is not a spelling mismatch
          if (same(t, pTokens) || (short && same(t, short))) continue;
          const extra = t.filter(w => !pTokens.includes(w));
          const pf = given && sur ? (ok(given, sur) ? given : {verified: false}) : full;
          if (!extra.length) add('name_partial', 'should', `${d.file}: name "${f.value}" leaves out part of the passport name.`, `الاسم في ${d.file} مكتوب "${f.value}" وناقص منه جزء من اسم الجواز.`,
            [where(d, f), where(passport, given || full)], 'Use the full passport name, or first name plus surname.', `يتكتب زي الجواز: ${pTokens.join(' ')}.`, ok(f, pf));
          else if (extra.length === t.length) add('name_mismatch', 'verify', `${d.file}: "${f.value}" shares no name with the passport. If it is a companion's document, ignore this; otherwise it was issued to the wrong person.`, `${d.file}: "${f.value}" لا يشترك في أي اسم مع الجواز. إن كان مستند مرافق فتجاهل هذا؛ وإلا فهو صادر لشخص آخر.`,
            [where(d, f), where(passport, given || full)], 'Confirm whose document this is.', 'تأكد لمن هذا المستند.');
          else add('name_mismatch', 'must', `${d.file}: "${f.value}" does not match the passport name "${pTokens.join(' ')}" (${extra.join(', ')}).`, `الاسم في ${d.file} مكتوب "${f.value}".`,
            [where(d, f), where(passport, given || full)], 'Correct the document to the exact passport spelling. Issued documents are corrected by their issuer.', `والصح زي الجواز: ${pTokens.join(' ')}.`, ok(f, pf));
        }
      }
      for (const [key, code, en, ar] of [['passport_number', 'passport_number_mismatch', 'passport number', 'رقم الجواز'], ['birth_date', 'birth_date_mismatch', 'birth date', 'تاريخ الميلاد']]) {
        const ref = P(key);
        if (!ref) continue;
        const clean = v => String(v).toUpperCase().replace(/[^A-Z0-9-]/g, '');
        for (const d of mine) {
          // An old passport or an old visa carries the old passport's number.
          if (d === passport || (key === 'passport_number' && ['old_passport', 'previous_visas'].includes(d.type))) continue;
          const f = fact(d, key);
          if (f && clean(f.value) !== clean(ref.value)) add(code, 'must', `${d.file}: ${en} "${f.value}" differs from the passport "${ref.value}".`, `${ar} في ${d.file} مكتوب "${f.value}".`,
            [where(d, f), where(passport, ref)], `Correct the ${en} to match the passport.`, `والصح زي الجواز: ${ref.value}.`, ok(f, ref));
        }
      }
      // Egyptian national ID: digit 1 = century (2 → 1900s, 3 → 2000s), digits 2-7 = YYMMDD
      const birth = P('birth_date');
      for (const d of mine) {
        const f = fact(d, 'national_id_number');
        if (!f || !birth) continue;
        const n = String(f.value).replace(/\D/g, '');
        if (n.length !== 14 || !'23'.includes(n[0])) continue;
        const iddate = `${n[0] === '2' ? '19' : '20'}${n.slice(1, 3)}-${n.slice(3, 5)}-${n.slice(5, 7)}`;
        if (iddate !== birth.value) add('national_id_birth', 'must', `${d.file}: national ID ${n} encodes birth date ${iddate}, passport says ${birth.value}.`, `${d.file}: الرقم القومي ${n} يدل على ميلاد ${iddate} والجواز يذكر ${birth.value}.`,
          [where(d, f), where(passport, birth)], 'Check the ID number digit by digit against the card.', 'راجع الرقم القومي رقماً رقماً مع البطاقة.', ok(f, birth));
      }
    }

    // 2. Trip dates
    const flight = mine.find(d => d.type === 'flight') || docs.find(d => d.type === 'flight');
    const arr = flight && fact(flight, 'trip_arrival_date'), ret = flight && fact(flight, 'trip_return_date');
    const start = arr && day(arr.value), end = ret && day(ret.value);
    const stays = docs.filter(d => d.type === 'hotel').flatMap(d => (d.stays || []).map(s => ({...s, doc: d, ci: day(s.checkin), co: day(s.checkout)})))
      .filter(s => s.ci != null && s.co != null).sort((a, b) => a.ci - b.ci);
    const sw = s => ({file: s.doc.file, id: s.doc.id, page: s.page, quote: s.quote, box: s.box});
    const sok = s => s.verified !== false;

    for (const s of stays) {
      if (s.nights != null && s.nights !== '' && +s.nights !== s.co - s.ci)
        add('nights_wrong', 'must', `${s.doc.file}: ${s.nights} nights printed, but ${s.checkin} to ${s.checkout} is ${s.co - s.ci}.`, `${s.doc.file}: مكتوب ${s.nights} ليالٍ لكن من ${s.checkin} إلى ${s.checkout} = ${s.co - s.ci}.`,
          [sw(s)], 'Ask the booking source to correct the reservation.', 'اطلب من جهة الحجز تصحيح الحجز.', sok(s));
    }
    // Gaps and overlaps only make sense for one traveller. A booking in another guest's name
    // (a companion's room) and an identical copy of the same stay are not the applicant's overlap.
    const guest = s => { const f = fact(s.doc, 'full_name'); return f && latin(norm(f.value)) ? norm(f.value) : null; };
    const fits = (x, y) => { if (!x || !y) return true; const [sm, lg] = x.length <= y.length ? [x, y] : [y, x]; return sm.every(w => lg.includes(w)); };
    const pg = P('given_names'), ps = P('surname'), pfn = P('full_name');
    const holder = pg && ps ? [...norm(pg.value), ...norm(ps.value)] : pfn ? norm(pfn.value) : null;
    const ref = holder && latin(holder) ? holder : (stays.map(guest).find(Boolean) || null);
    const sameStay = (a, b) => a.ci === b.ci && a.co === b.co && String(a.hotel || a.city || '').toUpperCase() === String(b.hotel || b.city || '').toUpperCase();
    const own = stays.filter(s => fits(guest(s), ref));
    const chain = own.filter((s, i) => !own.slice(0, i).some(x => sameStay(x, s)));
    for (let i = 1; i < chain.length; i++) {
      const a = chain[i - 1], b = chain[i];
      if (b.ci > a.co) add('hotel_gap', 'must', `No accommodation for ${b.ci - a.co} night(s) between ${a.checkout} and ${b.checkin}.`, `لا توجد إقامة لـ ${b.ci - a.co} ليلة بين ${a.checkout} و${b.checkin}.`,
        [sw(a), sw(b)], 'Book the missing nights or move the dates so every night is covered.', 'احجز الليالي الناقصة أو عدّل التواريخ لتغطية كل الليالي.', sok(a) && sok(b));
      else if (b.ci < a.co) add('hotel_overlap', 'must', `Bookings overlap: ${a.hotel || a.city} until ${a.checkout} and ${b.hotel || b.city} from ${b.checkin}.`, `تداخل حجوزات: ${a.hotel || a.city} حتى ${a.checkout} و${b.hotel || b.city} من ${b.checkin}.`,
        [sw(a), sw(b)], 'Cancel or move one booking so the nights do not overlap.', 'ألغِ أو عدّل أحد الحجزين لمنع التداخل.', sok(a) && sok(b));
    }
    if (start != null && chain.length && group !== 'uk') {
      const first = chain[0], last = chain.reduce((m, x) => x.co > m.co ? x : m, chain[0]);
      if (first.ci !== start) add('arrival_checkin', 'must', `Flight lands ${arr.value}, first check-in is ${first.checkin}.`, `الطائرة تصل ${arr.value} وأول تسجيل دخول ${first.checkin}.`,
        [where(flight, arr), sw(first)], 'Make the first night start on the landing day.', 'اجعل أول ليلة في يوم الوصول.', ok(arr) && sok(first));
      if (end != null && last.co !== end) {
        const gap = end - last.co;
        add('return_checkout', gap === 1 ? 'should' : 'must', `Last check-out ${last.checkout}, return flight ${ret.value}.`, `آخر مغادرة ${last.checkout} ورحلة العودة ${ret.value}.`,
          [where(flight, ret), sw(last)], gap === 1 ? 'Fine only if the client flies overnight or spends the last night in transit; otherwise book the last night.' : 'Align the last check-out with the return flight.', gap === 1 ? 'مقبول فقط إن كانت الرحلة ليلية أو ليلة ترانزيت؛ وإلا احجز الليلة الأخيرة.' : 'اجعل آخر مغادرة مطابقة لرحلة العودة.', ok(ret) && sok(last));
      }
    }

    // 3. Schengen stay length and main destination
    if (group === 'schengen' && start != null && end != null && end - start + 1 > 90)
      add('stay_over_90', 'must', `Trip is ${end - start + 1} days; a short-stay visa allows 90.`, `الرحلة ${end - start + 1} يوماً والحد 90.`, [where(flight, arr), where(flight, ret)], 'Shorten the trip to 90 days or fewer.', 'قصّر الرحلة إلى 90 يوماً أو أقل.', ok(arr, ret));
    if (group === 'schengen' && chain.length) {
      const nights = {};
      for (const s of chain) { const c = String(s.country || '').toLowerCase(); if (c) nights[c] = (nights[c] || 0) + (s.co - s.ci); }
      const max = Math.max(...Object.values(nights));
      const top = Object.keys(nights).filter(c => nights[c] === max);
      if (top.length && !top.includes(dest)) add('main_destination', 'must', `Most nights are in ${top.join(', ').toUpperCase()} (${max}), not ${dest.toUpperCase()} (${nights[dest] || 0}).`, `أغلب الليالي في ${top.join('، ').toUpperCase()} (${max}) وليس ${dest.toUpperCase()} (${nights[dest] || 0}).`,
        chain.map(sw), 'Apply to the country of the longest stay, or the main purpose; if equal, the first country entered.', 'قدّم لدولة الإقامة الأطول أو الغرض الرئيسي؛ وعند التساوي لدولة الدخول الأولى.', chain.every(sok));
      else if (top.length > 1) add('main_destination', 'verify', `Equal nights in ${top.join(', ').toUpperCase()}: the file goes to the first country entered.`, `ليالٍ متساوية في ${top.join('، ').toUpperCase()}: يقدَّم الملف لدولة الدخول الأولى.`, chain.map(sw), 'Confirm the first country entered matches this embassy.', 'تأكد أن دولة الدخول الأولى هي هذه السفارة.');
    }

    // 4. Passport validity and age
    if (passport) {
      const exp = P('passport_expiry_date'), iss = P('passport_issue_date');
      const e = exp && day(exp.value);
      if (e != null && end != null) {
        const need = group === 'schengen' ? addMonths(end, 3) : end;
        if (e < need) add('passport_validity', 'must', `Passport expires ${exp.value}; it must be valid until ${iso(need)}${group === 'schengen' ? ' (3 months after leaving)' : ''}.`, `الجواز ينتهي ${exp.value} ويجب أن يكون صالحاً حتى ${iso(need)}${group === 'schengen' ? ' (3 أشهر بعد المغادرة)' : ''}.`,
          [where(passport, exp), where(flight, ret)], 'Renew the passport before applying.', 'جدد الجواز قبل التقديم.', ok(exp, ret));
        else if ((group === 'us' || group === 'ca') && e < addMonths(end, 6)) add('passport_validity', 'verify', `Passport expires ${exp.value}, under 6 months after return. The validity rule was not confirmed today.`, `الجواز ينتهي ${exp.value} أي أقل من 6 أشهر بعد العودة. قاعدة الصلاحية غير مؤكدة اليوم.`,
          [where(passport, exp)], 'Check the official validity rule before applying.', 'راجع قاعدة الصلاحية الرسمية قبل التقديم.');
      }
      const i = iss && day(iss.value);
      if (group === 'schengen' && i != null && now != null && i < addMonths(now, -120))
        add('passport_too_old', 'must', `Passport issued ${iss.value}, more than 10 years ago.`, `الجواز صادر ${iss.value} منذ أكثر من 10 سنوات.`, [where(passport, iss)], 'Renew the passport.', 'جدد الجواز.', ok(iss));
    }

    // 5. Insurance
    if (start != null && end != null) {
      for (const d of docs.filter(x => x.type === 'insurance')) {
        const s = fact(d, 'insurance_start'), e = fact(d, 'insurance_end'), amt = fact(d, 'insurance_amount_eur');
        if (s && e && day(s.value) != null && day(e.value) != null && (day(s.value) > start || day(e.value) < end))
          add('insurance_dates', group === 'schengen' ? 'must' : 'should', `${d.file}: insurance ${s.value} to ${e.value} does not cover the trip ${iso(start)} to ${iso(end)}.`, `${d.file}: التأمين من ${s.value} إلى ${e.value} لا يغطي الرحلة ${iso(start)} إلى ${iso(end)}.`,
            [where(d, s), where(d, e)], 'Extend the insurance to cover every day of the trip.', 'مدّ التأمين ليغطي كل أيام الرحلة.', ok(s, e, arr, ret));
        if (group === 'schengen' && amt && +amt.value < 30000)
          add('insurance_amount', 'must', `${d.file}: cover EUR ${amt.value} is below EUR 30,000.`, `${d.file}: التغطية ${amt.value} يورو أقل من 30,000.`, [where(d, amt)], 'Buy a policy with at least EUR 30,000 cover.', 'استخرج وثيقة بتغطية 30,000 يورو على الأقل.', ok(amt));
      }
    }

    // 6. Leave covers working days (Egypt's working week: Sunday to Thursday)
    if (start != null && end != null && profile.employment === 'employee') {
      for (const d of mine.filter(x => x.type === 'hr_letter')) {
        const ls = fact(d, 'leave_start'), le = fact(d, 'leave_end');
        if (!ls || !le || day(ls.value) == null || day(le.value) == null) continue;
        const missed = [];
        for (let x = start; x <= end; x++) if ((x < day(ls.value) || x > day(le.value)) && weekday(x) <= 4) missed.push(iso(x));
        if (missed.length) add('leave_dates', group === 'schengen' ? 'must' : 'should', `${d.file}: leave ${ls.value} to ${le.value} leaves working days uncovered: ${missed.slice(0, 5).join(', ')}${missed.length > 5 ? '…' : ''}.`, `${d.file}: الإجازة ${ls.value} إلى ${le.value} لا تغطي أيام عمل: ${missed.slice(0, 5).join('، ')}${missed.length > 5 ? '…' : ''}.`,
          [where(d, ls), where(d, le)], 'Ask the employer for a letter whose leave covers every working day of the trip.', 'اطلب من جهة العمل خطاباً بإجازة تغطي كل أيام العمل في الرحلة.', ok(ls, le, arr, ret));
      }
    }

    // 7. Bank statements and letter ages
    for (const d of mine.filter(x => x.type === 'bank_statement')) {
      const s = fact(d, 'statement_start'), e = fact(d, 'statement_end');
      const ds = s && day(s.value), de = e && day(e.value);
      if (group === 'schengen' && ds != null && de != null && ds > addMonths(de, -6) + 7)
        add('bank_period', 'must', `${d.file}: statement covers ${s.value} to ${e.value}, less than 6 months.`, `${d.file}: الكشف يغطي ${s.value} إلى ${e.value} أي أقل من 6 أشهر.`, [where(d, s), where(d, e)], 'Get a stamped statement covering the last 6 months.', 'استخرج كشفاً مختوماً لآخر 6 أشهر.', ok(s, e));
      if (de != null && now != null) {
        if (dest === 'es' && de < addMonths(now, -1)) add('bank_stale', 'must', `${d.file}: statement ends ${e.value}; Spain accepts it for one month after its end date.`, `${d.file}: الكشف ينتهي ${e.value} وإسبانيا تقبله شهراً من تاريخ نهايته.`, [where(d, e)], 'Get a new statement before the appointment.', 'استخرج كشفاً جديداً قبل الموعد.', ok(e));
        else if (group === 'uk' && de < addMonths(now, -12)) add('bank_stale', 'should', `${d.file}: statement ends ${e.value}, more than a year ago; GOV.UK says such statements are not useful.`, `${d.file}: الكشف ينتهي ${e.value} منذ أكثر من سنة وGOV.UK لا يعتد به.`, [where(d, e)], 'Get a recent statement.', 'استخرج كشفاً حديثاً.', ok(e));
      }
    }
    for (const d of docs) {
      const f = fact(d, 'document_issue_date'), t = f && day(f.value);
      if (t == null || now == null) continue;
      if (t > now) add('future_date', 'must', `${d.file}: dated ${f.value}, after today.`, `${d.file}: بتاريخ ${f.value} بعد اليوم.`, [where(d, f)], 'Check the date with the issuer; day and month may be swapped.', 'راجع التاريخ مع الجهة المصدرة؛ ربما انعكس اليوم والشهر.', ok(f));
      else if (dest === 'es' && ['hr_letter', 'invitation'].includes(d.type) && t < addMonths(now, -3))
        add('letter_stale', 'must', `${d.file}: dated ${f.value}; Spain accepts HR and invitation letters for 3 months.`, `${d.file}: بتاريخ ${f.value} وإسبانيا تقبل خطابات العمل والدعوة 3 أشهر.`, [where(d, f)], 'Get a newly dated letter.', 'استخرج خطاباً بتاريخ حديث.', ok(f));
    }

    // 8. Invitation dates (business)
    if (purpose === 'business' && start != null && end != null) {
      for (const d of docs.filter(x => x.type === 'invitation')) {
        const s = fact(d, 'invite_start'), e = fact(d, 'invite_end');
        if (s && e && day(s.value) != null && day(e.value) != null && (day(s.value) > start + 2 || day(e.value) < end - 2))
          add('invitation_dates', 'should', `${d.file}: invitation ${s.value} to ${e.value}, trip ${iso(start)} to ${iso(end)}.`, `${d.file}: الدعوة ${s.value} إلى ${e.value} والرحلة ${iso(start)} إلى ${iso(end)}.`,
            [where(d, s), where(d, e)], 'Explain the extra days in the cover letter, or align the dates.', 'وضّح الأيام الزائدة في خطاب التغطية أو اضبط التواريخ.', ok(s, e, arr, ret));
      }
    }

    // 9. Translations: each Arabic original against its translation (same type, same person).
    // Names in two alphabets cannot be compared by code (Claude's full read does that); dates, numbers and amounts can.
    const digits = v => String(v).replace(/[٠-٩]/g, c => '٠١٢٣٤٥٦٧٨٩'.indexOf(c)).replace(/[۰-۹]/g, c => '۰۱۲۳۴۵۶۷۸۹'.indexOf(c));
    const plain = v => digits(v).toUpperCase().replace(/[^A-Z0-9]/g, '');
    const amount = v => { const n = parseFloat(digits(v).replace(/[^0-9.]/g, '')); return Number.isFinite(n) ? n : null; };
    const COMPARE = {birth_date: 'date', passport_issue_date: 'date', passport_expiry_date: 'date', document_issue_date: 'date',
      employment_start_date: 'date', statement_start: 'date', statement_end: 'date', leave_start: 'date', leave_end: 'date',
      national_id_number: 'id', passport_number: 'id', salary: 'amount', closing_balance: 'amount'};
    const NEEDS = ['hr_letter', 'bank_statement', 'national_id', 'family_record', 'commercial_register', 'tax_card', 'property', 'company_letter', 'sponsor_letter', 'invitation'];
    const owner = d => d.person || 'applicant';
    const originals = docs.filter(d => d.language === 'ar');
    const translations = docs.filter(d => d.language && !['ar', 'mixed'].includes(d.language));
    const used = new Set();
    const shared = (a, b) => Object.keys(COMPARE).filter(k => fact(a, k) && fact(b, k) && plain(fact(a, k).value) === plain(fact(b, k).value)).length;
    for (const o of originals) {
      const cands = translations.filter(x => x.type === o.type && owner(x) === owner(o) && !used.has(x));
      const tr = cands.length === 1 ? cands[0] : cands.map(x => [x, shared(o, x)]).sort((a, b) => b[1] - a[1]).filter(([, n]) => n > 0).map(([x]) => x)[0];
      if (!tr) {
        if (NEEDS.includes(o.type) && owner(o) === 'applicant')
          add('translation_missing', 'should', `${o.file}: Arabic document with no translation found in the file.`, `${o.file} مستند عربي ومفيش ترجمة ليه في الملف.`,
            [where(o, null)], 'Add a certified translation, or confirm this embassy accepts it in Arabic.', 'ضيف ترجمة معتمدة، أو اتأكد إن السفارة بتقبله بالعربي.');
        continue;
      }
      used.add(tr);
      for (const [k, kind] of Object.entries(COMPARE)) {
        const a = fact(o, k), b = fact(tr, k);
        if (!a || !b) continue;
        const differ = kind === 'amount' ? amount(a.value) != null && amount(b.value) != null && Math.abs(amount(a.value) - amount(b.value)) > 0.5
          : plain(a.value) !== plain(b.value);
        if (!differ) continue;
        const label = (FACT_NAMES[k] || [k, k]);
        add('translation_mismatch', 'must', `${tr.file}: ${label[0]} "${b.value}" in the translation, but "${a.value}" in the Arabic original ${o.file}.`,
          `في الترجمة ${tr.file} ${label[1]} مكتوب "${b.value}".`, [where(tr, b), where(o, a)],
          'Ask the translator to correct the translation to match the original.', `والصح زي الأصل العربي ${o.file}: "${a.value}".`, ok(a, b));
      }
    }

    return out;
  }

  // Missing documents from the checklist
  function missing(items, docs, profile, sources) {
    const have = new Set(docs.map(d => d.type));
    const applies = w => w === 'always' || w === profile.employment
      || (w === 'first' && profile.first) || (w === 'multi' && profile.multi)
      || (w === 'nonEgyptian' && profile.nonEgyptian) || (w === 'sponsored' && profile.sponsored);
    // One finding per missing document, listing every requirement it would meet.
    const rank = {must: 0, should: 1, verify: 2};
    const groups = new Map();
    for (const it of items.filter(i => i.docs && applies(i.when) && !i.docs.some(t => have.has(t)))) {
      const st = sources[it.src] ? sources[it.src].status : 'unconfirmed';
      const level = it.level === 'recommended' ? 'should' : st === 'unconfirmed' ? 'verify' : 'must';
      const key = it.docs.join('+');
      const g = groups.get(key) || {items: [], level};
      g.items.push(it);
      if (rank[level] < rank[g.level]) g.level = level;
      groups.set(key, g);
    }
    return [...groups.values()].map(g => ({code: 'missing_document', level: g.level,
      en: `Not found: ${g.items.map(i => i.en).join(' · ')}.`, ar: `غير موجود: ${g.items.map(i => i.ar).join(' · ')}.`, where: [], src: g.items[0].src,
      fix: {en: 'Add the document, or confirm it is not needed for this client.', ar: 'أضف المستند أو تأكد أنه غير مطلوب لهذا العميل.'},
      source: 'rule', item: g.items[0].id, items: g.items.map(i => i.id)}));
  }

  const api = {CODES, review, missing, day, iso, addMonths, norm};
  if (typeof module !== 'undefined') module.exports = api; else root.MG_RULES = api;
})(typeof window !== 'undefined' ? window : globalThis);
