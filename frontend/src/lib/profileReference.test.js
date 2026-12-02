import test from 'node:test';
import assert from 'node:assert/strict';
import { personalDraft, personalPayload, countryAuthorization, employmentRows, moveRecord, referenceEducationRecord, referenceEducationPayload } from './profileReference.js';
test('legacy names become editable without inventing missing address facts', () => {
  const draft = personalDraft({ name: 'Alex Lee Morgan', location: 'Berlin' });
  assert.equal(draft.first_name, 'Alex'); assert.equal(draft.middle_name, 'Lee'); assert.equal(draft.last_name, 'Morgan'); assert.equal(draft.address_line, 'Berlin'); assert.equal(draft.country, undefined);
  assert.equal(personalDraft({ name: 'Alex Morgan', middle_name: '', first_name: '' }).first_name, '');
  assert.equal(personalPayload({ ...draft, middle_name: '', city: 'Munich', country: 'Germany', address_line: '' }).name, 'Alex Morgan');
});
test('legacy authorization answers remain visible without selecting countries for the user', () => {
  const details = { us_work_authorized: 'Yes', requires_sponsorship: 'No' };
  assert.equal(countryAuthorization(details, 'United States').authorized, 'Yes');
  assert.equal(employmentRows(details).find(([label]) => label.startsWith('Are you legally'))[1], 'Yes');
  assert.equal(employmentRows(details)[0][1], '');
});
test('reordering is immutable and preserves complete records', () => {
  const records = [{ company: 'A', bullets: ['One'] }, { company: 'B', current: true }, { company: 'C' }];
  const moved = moveRecord(records, 0, 2);
  assert.deepEqual(moved.map(record => record.company), ['B', 'C', 'A']); assert.deepEqual(moved[2].bullets, ['One']); assert.equal(records[0].company, 'A'); assert.equal(moveRecord(records, 0, -1), records);
});
test('legacy combined degrees fill the major and preserve canonical CV text after edits', () => {
  const record = referenceEducationRecord({ institution: 'University', degree_title: 'M.A. Entrepreneurship and Innovation', field: '' });
  assert.equal(record.degree_type, 'M.A.'); assert.equal(record.field, 'Entrepreneurship and Innovation');
  assert.equal(referenceEducationPayload(record).degree_title, 'M.A. in Entrepreneurship and Innovation');
  assert.equal(referenceEducationPayload({ ...record, field: 'Business' }).degree_title, 'M.A. in Business');
  const cleared = referenceEducationPayload({ ...record, field: '' });
  assert.equal(cleared.field, ''); assert.equal(cleared.degree_title, 'M.A.');
});
