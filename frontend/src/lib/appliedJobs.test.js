import {test} from 'node:test';
import assert from 'node:assert/strict';
import {applicationStatus, appliedDate, csvApplications} from './appliedJobs.js';
import {buildLetterExport} from './letterExport.js';
test('applied export preserves multiline data and neutralizes spreadsheet formulas', () => {
  const csv=csvApplications([{company:'=CMD()',title:'Role, "one"\nsecond line',tracker_status:'email_confirmed',application_date:'2026-12-03',apply_link:'https://example.com/job'}]);
  assert.ok(csv.includes('"\'=CMD()"'));assert.ok(csv.includes('"Role, ""one""\nsecond line"'));assert.ok(csv.includes('"Applied"'));
  assert.equal(applicationStatus({tracker_status:'withdrawn'}),'withdrawn');assert.equal(appliedDate({application_date:'invalid'}),'');
});
test('letter preview and PDF HTML escape user input and preserve paragraphs', () => {
  const html=buildLetterExport('Dear Hiring Team,\n\n<script>alert(1)</script>\nA second line.');
  assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));assert.equal((html.match(/<p>/g)||[]).length,2);
});
