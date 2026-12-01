import test from 'node:test';
import assert from 'node:assert/strict';
import {cleanJobTitle, jobLocations, workModelLabel, salaryText, matchCoverage, missingMatchExplanation} from './jobCardPresentation.js';
test('locations accept structured source arrays and remove street-level noise', () => {
  assert.deepEqual(jobLocations('[{"city":"Munich","country":"DE"},{"city":"Berlin","country":"DE"}]'), ['Munich, DE', 'Berlin, DE']);
  assert.deepEqual(jobLocations('Rückertstraße 4, 91054 Erlangen, DE, DE'), ['Erlangen, DE']);
  assert.deepEqual(jobLocations('Puma Way 1, Herzogenaurach, Germany Corporate, Germany'), ['Herzogenaurach, Germany']);
  assert.deepEqual(jobLocations('Oslo, Norway'), ['Oslo, Norway']);
  assert.deepEqual(jobLocations('Unknown'), []);
});
test('raw workplace values never appear in display labels', () => {
  assert.equal(workModelLabel('hybrid_(remote/office)'), 'Hybrid');
  assert.equal(workModelLabel('work-from-home'), 'Remote');
  assert.equal(workModelLabel('unknown'), '');
});
test('pay requires a real amount, currency and period and retains OTE', () => {
  assert.equal(salaryText({salary:{min:50000,max:70000,currency:'EUR',period:'year',is_ote:true}}), '€50,000–€70,000/year OTE');
  assert.equal(salaryText({salary:{min:50000,currency:'EUR'}}), '');
  assert.equal(salaryText({salary:{min:50000,max:40000,currency:'EUR',period:'year'}}), '');
  assert.equal(salaryText({salary:{min:50000,currency:'EUR',period:'unknown'}}), '');
  assert.equal(salaryText({salary:{min:null,max:50000,currency:'EUR',period:'year'}}), 'Up to €50,000/year');
});
test('partial assessment exposes coverage even at a perfect score', () => {
  assert.equal(matchCoverage({state:'partial',score:100,coverage:1}), '1/3 dimensions assessed');
  assert.equal(matchCoverage({state:'complete',score:100,coverage:3}), '');
});
test('employer gaps do not send users to edit unrelated profile facts', () => {
  assert.equal(missingMatchExplanation('skill', {}).href, undefined);
  assert.equal(missingMatchExplanation('experience_level', {}).href, undefined);
  assert.equal(missingMatchExplanation('experience_level', {required_years:3}).href, '/profile#profile-experience');
  assert.equal(missingMatchExplanation('skill', {score:0}), null);
});

test('title cleanup requires the exact corroborated employer suffix', () => {
  assert.equal(cleanJobTitle('Engineer Job Details | Corning','Corning'),'Engineer');
  assert.equal(cleanJobTitle('Engineer Job Details | Another','Corning'),'Engineer Job Details | Another');
  assert.equal(cleanJobTitle('Job Details Engineer','Corning'),'Job Details Engineer');
});
