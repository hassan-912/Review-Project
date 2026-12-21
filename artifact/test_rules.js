// Run: node artifact/test_rules.js   (synthetic data only, no client documents)
const assert = require('assert');
const R = require('./rules.js');
const C = require('./checklists.js');

const F = (key, value, page = 1, verified = true) => ({key, value, quote: String(value), page, verified});
const base = () => [
  {file: 'passport.pdf', type: 'passport', person: 'applicant', facts: [
    F('given_names', 'AHMED SAMIR'), F('surname', 'HASSAN'), F('passport_number', 'A12345678'),
    F('birth_date', '1990-05-14'), F('passport_issue_date', '2020-01-10'), F('passport_expiry_date', '2030-01-09')]},
  {file: 'id.pdf', type: 'national_id', person: 'applicant', facts: [F('national_id_number', '29005140101234')]},
  {file: 'flight.pdf', type: 'flight', person: 'applicant', facts: [F('full_name', 'AHMED HASSAN'), F('trip_arrival_date', '2027-03-11'), F('trip_return_date', '2027-03-18')]},
  {file: 'hotel.pdf', type: 'hotel', person: 'applicant', facts: [F('full_name', 'Mr Ahmed Samir Hassan')], stays: [
    {checkin: '2027-03-11', checkout: '2027-03-15', nights: 4, city: 'Madrid', country: 'es', quote: 'Madrid', page: 1},
    {checkin: '2027-03-15', checkout: '2027-03-18', nights: 3, city: 'Barcelona', country: 'es', quote: 'Barcelona', page: 1}]},
  {file: 'insurance.pdf', type: 'insurance', person: 'applicant', facts: [F('insurance_start', '2027-03-11'), F('insurance_end', '2027-04-01'), F('insurance_amount_eur', 30000)]},
  {file: 'hr.pdf', type: 'hr_letter', person: 'applicant', facts: [F('leave_start', '2027-03-11'), F('leave_end', '2027-03-18'), F('document_issue_date', '2026-12-01')]},
  {file: 'bank.pdf', type: 'bank_statement', person: 'applicant', facts: [F('statement_start', '2026-06-01'), F('statement_end', '2026-12-10')]},
];
const run = docs => R.review({docs, dest: 'es', group: 'schengen', purpose: 'tourism', profile: {employment: 'employee'}, today: '2026-12-19'});
const codes = list => list.map(f => `${f.code}:${f.level}`).sort();

// A correct file must stay clean.
assert.deepStrictEqual(run(base()), [], 'clean file produced findings');

// Each error is caught.
let d = base(); d[2].facts[0] = F('full_name', 'AHMAD HASSAN');
assert.deepStrictEqual(codes(run(d)), ['name_mismatch:must']);
d = base(); d[2].facts[0] = F('full_name', 'AHMAD HASSAN', 1, false);
assert.deepStrictEqual(codes(run(d)), ['name_mismatch:verify'], 'image-read conflict must be verify');
d = base(); d[1].facts[0] = F('national_id_number', '29005410101234');
assert.deepStrictEqual(codes(run(d)), ['national_id_birth:must']);
d = base(); d[3].stays[1].checkin = '2027-03-16'; d[3].stays[1].nights = 2;
assert.deepStrictEqual(codes(run(d)), ['hotel_gap:must']);
d = base(); d[3].stays[1].checkin = '2027-03-14'; d[3].stays[1].nights = 4;
assert.deepStrictEqual(codes(run(d)), ['hotel_overlap:must'], 'real overlap for the applicant');
// A companion's booking on the same or overlapping dates is not an overlap.
d = base(); d.push({file: 'hotel2.pdf', type: 'hotel', person: 'companion', facts: [F('full_name', 'MR KARIM ADEL')], stays: [
  {checkin: '2027-03-11', checkout: '2027-03-15', nights: 4, city: 'Madrid', country: 'es', quote: 'Madrid', page: 1}]});
assert.deepStrictEqual(run(d), [], 'companion booking same dates');
d = base(); d.push({file: 'hotel2.pdf', type: 'hotel', person: 'applicant', facts: [F('full_name', 'KARIM ADEL')], stays: [
  {checkin: '2027-03-13', checkout: '2027-03-16', nights: 3, city: 'Madrid', country: 'es', quote: 'Madrid', page: 1}]});
assert.deepStrictEqual(codes(run(d)), ['name_mismatch:verify'], 'other guest name, mislabelled applicant: verify only, no hotel overlap');
// A second copy of the applicant's own booking is not an overlap.
d = base(); d.push({...d[3], file: 'hotel-copy.pdf'});
assert.deepStrictEqual(run(d), [], 'duplicate copy of the same booking');
d = base(); d[3].stays[0].nights = 5;
assert.deepStrictEqual(codes(run(d)), ['nights_wrong:must']);
d = base(); d[3].stays[0].checkin = '2027-03-12'; d[3].stays[0].nights = 3;
assert.deepStrictEqual(codes(run(d)), ['arrival_checkin:must']);
d = base(); d[3].stays[1].checkout = '2027-03-17'; d[3].stays[1].nights = 2;
assert.deepStrictEqual(codes(run(d)), ['return_checkout:should']);
d = base(); d[0].facts[5] = F('passport_expiry_date', '2027-05-01');
assert.deepStrictEqual(codes(run(d)), ['passport_validity:must']);
d = base(); d[4].facts[2] = F('insurance_amount_eur', 25000);
assert.deepStrictEqual(codes(run(d)), ['insurance_amount:must']);
d = base(); d[4].facts[0] = F('insurance_start', '2027-03-12');
assert.deepStrictEqual(codes(run(d)), ['insurance_dates:must']);
// Leave ending Thursday 2027-03-18 is fine; ending Tuesday 16th misses Wed 17 and Thu 18.
d = base(); d[5].facts[1] = F('leave_end', '2027-03-16');
assert.deepStrictEqual(codes(run(d)), ['leave_dates:must']);
// Leave missing only Friday/Saturday is not flagged: trip 11 Thu … ; leave from 13 Sat misses Thu 11, Fri 12.
d = base(); d[5].facts[0] = F('leave_start', '2027-03-12');
assert.deepStrictEqual(codes(run(d)), ['leave_dates:must'], 'Thursday 11 uncovered');
d = base(); d[6].facts[0] = F('statement_start', '2026-09-01');
assert.deepStrictEqual(codes(run(d)), ['bank_period:must']);
d = base(); d[6].facts[1] = F('statement_end', '2026-10-31'); d[6].facts[0] = F('statement_start', '2026-04-30');
assert.deepStrictEqual(codes(run(d)), ['bank_stale:must']);
d = base(); d[5].facts[2] = F('document_issue_date', '2026-08-01');
assert.deepStrictEqual(codes(run(d)), ['letter_stale:must']);
d = base(); d[5].facts[2] = F('document_issue_date', '2027-01-05');
assert.deepStrictEqual(codes(run(d)), ['future_date:must']);
d = base(); d[3].stays[1].country = 'fr'; d[3].stays[1].checkout = '2027-03-18'; d[3].stays[0].checkout = '2027-03-14'; d[3].stays[0].nights = 3; d[3].stays[1].checkin = '2027-03-14'; d[3].stays[1].nights = 4;
assert.deepStrictEqual(codes(run(d)), ['main_destination:must']);
// Arabic names are not compared with Latin spelling.
d = base(); d[2].facts[0] = F('full_name', 'أحمد سمير حسن');
assert.deepStrictEqual(run(d), []);
// Middle name left out entirely is a note, not an error.
d = base(); d[2].facts[0] = F('full_name', 'AHMED HASSAN');
assert.deepStrictEqual(run(d), []);

// Missing documents
const items = C.checklist('es', 'tourism');
const miss = R.missing(items, base(), {employment: 'employee'}, C.SOURCES).map(m => m.item);
assert.deepStrictEqual(miss.sort(), ['sch_family', 'sch_form', 'sch_photo'].sort());
const ukMiss = R.missing(C.checklist('uk', 'business'), base(), {employment: 'employee'}, C.SOURCES).map(m => m.item);
assert.deepStrictEqual(ukMiss, ['uk_business']);
const caMiss = R.missing(C.checklist('ca', 'tourism'), base(), {employment: 'employee'}, C.SOURCES);
assert.ok(caMiss.every(m => m.level !== 'must'), 'unconfirmed Canada items must not be must-fix');
for (const k of Object.keys(C.DESTINATIONS)) for (const p of ['tourism', 'business'])
  for (const it of C.checklist(k, p)) assert.ok(C.SOURCES[it.src], `${k}/${p}/${it.id} has unknown source`);

// Translations: an Arabic original against its English translation (invented values).
const withTranslation = (trFacts, arFacts) => { const x = base(); x[5].language = 'en'; x[5].facts.push(...trFacts);
  x.push({file: 'hr-ar.pdf', type: 'hr_letter', person: 'applicant', language: 'ar', facts: arFacts}); return x; };
assert.deepStrictEqual(run(withTranslation([F('salary', 25000)], [F('salary', '٢٥٠٠٠'), F('document_issue_date', '2026-12-01')])), [], 'matching translation stays clean');
assert.deepStrictEqual(codes(run(withTranslation([F('salary', 52000)], [F('salary', '٢٥٠٠٠')]))), ['translation_mismatch:must'], 'wrong salary in translation');
assert.deepStrictEqual(codes(run(withTranslation([], [F('document_issue_date', '2026-11-01', 1, false)]))), ['translation_mismatch:verify'], 'scan-read original gives verify');
d = base(); d.push({file: 'register-ar.pdf', type: 'commercial_register', person: 'applicant', language: 'ar', facts: []});
assert.deepStrictEqual(codes(run(d)), ['translation_missing:should'], 'Arabic document without a translation');
d = base(); d.push({file: 'friend-ar.pdf', type: 'national_id', person: 'companion', language: 'ar', facts: []});
assert.deepStrictEqual(run(d), [], 'a companion document is not the applicant\'s missing translation');

console.log('rules: all tests passed');
