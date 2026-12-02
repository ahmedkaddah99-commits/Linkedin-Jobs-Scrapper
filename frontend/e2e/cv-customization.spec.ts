import { test, expect } from 'playwright/test';
import { readFile } from 'node:fs/promises';

const job = { canonical_job_id: 'cv-job', title: 'Strategy Associate', company: 'Example', current_version_id: 'v1',
  description_intelligence: { state: 'available', prompt_version: 'runr_description_nemo_v3' },
  runr_summary: { overview: 'Develop business strategies.', required_qualifications: ['Strategy consulting and SQL skills.'] } };

test('CV quality repair, tailoring, account restore and real-format download journey', async ({ page }) => {
  const baseline = { name: 'Journey Candidate', email: 'candidate@example.com', headline: 'Analyst', summary: 'SQL analyst',
    skills: ['SQL'], experience: [{ title: 'Analyst', company: 'Example', period: '2020 - 2024', bullets: ['Responsible for various reports'] }],
    projects: [], education: [], languages: [], custom: [], order: ['summary', 'experience', 'skills'] };
  const issue = { id: 'weak-contribution', anchor: { section: 'experience', entry: 0, bullet: 0, field: null }, text: baseline.experience[0].bullets[0],
    title: 'Lead with your contribution', reason: 'Explain what you did and the outcome.', severity: 'urgent', category: 'Impact' };
  const versions: any[] = [];
  await page.route('**/v1/documents?*', route => route.fulfill({ json: { documents: [{ asset_id: 'mine', filename: 'Primary CV.docx', asset_kind: 'workspace_cv' }] } }));
  await page.route('**/v1/resume-preference', route => route.fulfill({ json: { asset_id: 'mine' } }));
  await page.route('**/v1/documents/assets/mine/editor', route => route.fulfill({ json: { editor: { revision: 2, profile: baseline } } }));
  await page.route('**/v1/cv-customization/*', async route => {
    const action = new URL(route.request().url()).pathname.split('/').at(-1);
    const body = route.request().postDataJSON();
    if (action === 'analyze') return route.fulfill({ json: { requirements: { years: 3, industries: ['Consulting'], roleTerms: ['Strategy'], priorities: ['SQL'], keywords: [{ label: 'SQL', source: 'SQL skills' }] } } });
    if (action === 'quality' || action === 'quality-ai') {
      const unresolved = body.cv.experience[0].bullets[0] === issue.text;
      return route.fulfill({ json: { quality: { grade: unresolved ? 'C' : 'A', counts: { urgent: unresolved ? 1 : 0, critical: 0, optional: 0 }, issues: unresolved ? [issue] : [], analyzed_at: new Date().toISOString(), summary: 'Evidence-grounded quality review.', method: action === 'quality-ai' ? 'ai-and-rules' : 'rules' } } });
    }
    if (action === 'repair') return route.fulfill({ json: { suggestion: { before: issue.text, after: 'Delivered SQL reports for the operations team', explanation: 'Names the contribution and context.' } } });
    if (action === 'generate') {
      expect(body.working_cv.experience[0].bullets[0]).toBe('Delivered SQL reports for the operations team');
      return route.fulfill({ json: { draft: { ...body.working_cv, summary: 'SQL analyst delivering strategy reporting insights.' } } });
    }
    if (action === 'versions') return route.fulfill({ json: { versions } });
    if (action === 'save') {
      versions.push({ asset_id: 'saved-version', cv: body.cv, style: body.style, source_revision: 2, saved_at: new Date().toISOString() });
      return route.fulfill({ json: { asset_id: 'saved-version', saved_at: versions[0].saved_at } });
    }
    if (action === 'export') return route.fulfill({ json: { data_base64: Buffer.from('%PDF-1.7\nJourney Candidate').toString('base64'), mime_type: 'application/pdf', filename: 'Journey-Candidate-CV.pdf' } });
    return route.fulfill({ json: {} });
  });
  await page.goto('/jobs/cv-job?customize=1&cv=mine');
  const drawer = page.getByRole('dialog', { name: 'Customize CV' });
  await expect(drawer.getByRole('combobox', { name: 'Baseline CV' })).toHaveValue('mine');
  await page.screenshot({ path: `test-results/preapply-alignment-${test.info().project.name}.png` });
  await drawer.getByRole('button', { name: 'CV quality & fixes', exact: true }).click();
  await drawer.getByRole('button', { name: 'Analyze CV in depth', exact: true }).click();
  await expect(drawer.getByText(/AI review and completeness checks/)).toBeVisible();
  await page.screenshot({ path: `test-results/preapply-quality-${test.info().project.name}.png` });
  await drawer.getByRole('button', { name: 'Fix: Lead with your contribution', exact: true }).click();
  await drawer.getByRole('button', { name: 'Suggest better wording' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Proposed wording' })).toHaveValue('Delivered SQL reports for the operations team');
  await page.screenshot({ path: `test-results/preapply-repair-${test.info().project.name}.png`, fullPage: false });
  await drawer.getByRole('button', { name: 'Accept repair' }).click();
  await expect(drawer.getByRole('button', { name: 'Fix: Lead with your contribution', exact: true })).toHaveCount(0);
  await drawer.getByRole('button', { name: '3 Review your CV', exact: true }).click();
  await drawer.getByRole('button', { name: 'Undo edit', exact: true }).click();
  await expect(drawer.getByRole('textbox', { name: 'experience 1 bullet 1', exact: true })).toHaveText(issue.text);
  await drawer.getByRole('textbox', { name: 'experience 1 bullet 1', exact: true }).fill('Delivered SQL reports for the operations team');
  await drawer.getByRole('textbox', { name: 'Full name', exact: true }).click();
  await drawer.getByRole('button', { name: '1 Compare your CV', exact: true }).click();
  await drawer.getByRole('button', { name: 'Customize this CV' }).click();
  await page.screenshot({ path: `test-results/preapply-enhancements-${test.info().project.name}.png` });
  await drawer.getByRole('button', { name: 'Generate tailored CV' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Full name', exact: true })).toHaveText('Journey Candidate');
  await page.screenshot({ path: `test-results/preapply-review-${test.info().project.name}.png`, fullPage: false });
  await drawer.getByRole('button', { name: 'Save tailored version', exact: true }).click();
  await expect(drawer.getByText('Saved to your account · available in Documents')).toBeVisible();
  await drawer.getByRole('button', { name: 'Export preview', exact: true }).click();
  await expect(drawer.getByTitle('Final CV export preview')).toBeVisible();
  const download = page.waitForEvent('download');
  await drawer.getByRole('button', { name: 'Download PDF', exact: true }).click();
  expect((await download).suggestedFilename()).toBe('Journey-Candidate-CV.pdf');
  await page.screenshot({ path: `test-results/preapply-export-${test.info().project.name}.png`, fullPage: false });
  await drawer.getByRole('button', { name: 'Close customization' }).click();
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await drawer.getByRole('combobox', { name: 'Saved tailored versions' }).selectOption('saved-version');
  await expect(drawer.getByRole('textbox', { name: 'Professional summary', exact: true })).toHaveText('SQL analyst delivering strategy reporting insights.');
  await expect(drawer.getByText('Saved to your account · available in Documents')).toBeVisible();
  await page.screenshot({ path: `test-results/preapply-restored-${test.info().project.name}.png`, fullPage: false });
});

test('uploaded CV continues through extraction review into the same selected job', async ({ page }) => {
  let uploaded = false;
  const profile = { name: 'Uploaded Candidate', email: 'uploaded@example.com', summary: 'SQL analyst', competencies: ['SQL'], recent_experience: [] };
  await page.route('**/v1/documents?*', route => route.fulfill({ json: { documents: uploaded ? [{ asset_id: 'uploaded', asset_kind: 'workspace_cv', filename: 'Uploaded CV.docx' }] : [] } }));
  await page.route('**/v1/documents/upload?*', route => { uploaded = true; return route.fulfill({ json: { asset: { asset_id: 'uploaded' }, status: 'queued', status_url: '/cv-upload/upload-job' } }); });
  await page.route('**/v1/cv-upload/upload-job', route => route.fulfill({ json: { status: 'ready', asset_id: 'uploaded' } }));
  await page.route('**/v1/documents/assets/uploaded/editor', route => route.fulfill({ json: { document: { asset_id: 'uploaded', asset_kind: 'workspace_cv', display_name: 'Uploaded CV.docx' }, editor: { revision: 0, profile } } }));
  await page.route('**/v1/cv-customization/quality', route => route.fulfill({ json: { quality: { grade: 'A', counts: { urgent: 0, critical: 0, optional: 0 }, issues: [], analyzed_at: new Date().toISOString(), summary: 'Review the extracted content.' } } }));
  await page.goto('/documents?job=cv-job');
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: /Upload resume/ }).click();
  await (await chooser).setFiles({ name: 'Uploaded CV.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from('Fixture upload; server parsing is mocked.') });
  await expect(page).toHaveURL(/documents\/assets\/uploaded\/edit\?review=1&job=cv-job/);
  await expect(page.getByRole('region', { name: 'CV quality report' })).toBeVisible();
  await page.screenshot({ path: `test-results/preapply-upload-review-${test.info().project.name}.png` });
  await page.getByRole('button', { name: 'Continue to job alignment' }).click();
  await expect(page.getByRole('dialog', { name: 'Customize CV' }).getByRole('combobox', { name: 'Baseline CV' })).toHaveValue('uploaded');
});
test.beforeEach(async ({ page }) => {
  await page.route('**/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    return route.fulfill({ json: path.endsWith('/personalized-jobs/cv-job') ? job : path.endsWith('/documents') ? { documents: [] } : {} });
  });
});

test('selected-job sample generates, edits, reopens and exports the current CV', async ({ page }) => {
  await page.goto('/jobs/cv-job');
  await page.getByRole('button', { name: 'Customize CV', exact: true }).click();
  const drawer = page.getByRole('dialog', { name: 'Customize CV' });
  await drawer.getByRole('button', { name: 'Try working sample' }).click();
  for (const title of ['Job title', 'Years of experience', 'Industry experience', 'ATS keywords', 'Summary']) await expect(drawer.getByText(title, { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: `test-results/cv-compare-${test.info().project.name}.png`, fullPage: true });
  await drawer.getByRole('button', { name: 'Customize this CV' }).click();
  await expect(drawer.getByRole('checkbox', { name: 'Investment banking', exact: true })).toBeDisabled();
  await drawer.getByRole('button', { name: 'Summary help' }).click();
  await expect(drawer.getByRole('tooltip')).toBeVisible();
  await drawer.getByRole('button', { name: 'Summary help' }).click();
  await page.screenshot({ path: `test-results/cv-options-${test.info().project.name}.png`, fullPage: true });
  await drawer.getByRole('button', { name: 'Generate sample CV' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Full name', exact: true })).toBeVisible();
  await drawer.getByRole('textbox', { name: 'Full name', exact: true }).fill('Edited Candidate');
  await drawer.getByRole('textbox', { name: 'Headline', exact: true }).click();
  await expect(drawer.getByText('Saved on this device', { exact: true })).toBeVisible();
  await page.screenshot({ path: `test-results/cv-editor-${test.info().project.name}.png`, fullPage: true });
  const download = page.waitForEvent('download');
  await drawer.getByRole('button', { name: 'Download CV', exact: true }).click();
  const file = await download;
  expect(file.suggestedFilename()).toContain('Edited-Candidate');
  const exported = await readFile((await file.path())!, 'utf8');
  expect(exported).toContain('Edited Candidate');
  expect(exported).not.toContain('contenteditable');
  await drawer.getByRole('button', { name: 'Close customization' }).click();
  await page.getByRole('button', { name: 'Customize CV', exact: true }).click();
  await drawer.getByRole('button', { name: 'Try working sample' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Full name', exact: true })).toHaveText('Edited Candidate');
  await drawer.getByRole('button', { name: 'Undo edit' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Full name', exact: true })).toHaveText('Alex Morgan');
  await drawer.getByRole('textbox', { name: 'Full name', exact: true }).fill('Escape preserves this');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Customize CV', exact: true })).toBeFocused();
  await page.getByRole('button', { name: 'Customize CV', exact: true }).click();
  await drawer.getByRole('button', { name: 'Try working sample' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Full name', exact: true })).toHaveText('Escape preserves this');
  await page.screenshot({ path: `test-results/cv-viewport-${test.info().project.name}.png` });
});

test('actual CV analyzes, generates through the API and edits in the side panel', async ({ page }) => {
  await page.route('**/v1/documents?*', route => route.fulfill({ json: { documents: [{ asset_id: 'mine', filename: 'My CV.pdf', document_type: 'cv' }] } }));
  await page.route('**/v1/documents/assets/mine/editor', route => route.fulfill({ json: { editor: { revision: 2, profile: { name: 'Real Candidate', summary: 'SQL analyst', competencies: ['SQL'], recent_experience: [{ title: 'Analyst', company: 'Example', period: '2020 - 2022', bullets: ['Built reports using SQL'] }] } } } }));
  await page.route('**/v1/cv-customization/analyze', route => route.fulfill({ json: { requirements: { title: 'Strategy Associate', years: 3, yearsBasis: 'inferred', industries: ['Consulting'], roleTerms: ['Strategy'], priorities: ['SQL'], keywords: [{ label: 'SQL', source: 'SQL skills' }, { label: 'Data analysis', source: 'Analyze data', evidence: 'Built reports using SQL' }] } } }));
  await page.route('**/v1/cv-customization/generate', route => route.fulfill({ json: { draft: { name: 'Real Candidate', headline: 'Analyst', summary: 'Generated analysis summary', skills: ['SQL', 'Data analysis'], experience: [{ title: 'Analyst', company: 'Example', period: '2020 - 2022', bullets: ['Delivered SQL reporting insights'] }], projects: [], education: [], languages: [], custom: [], order: ['summary', 'experience', 'skills'] } } }));
  await page.goto('/jobs/cv-job');
  await page.getByRole('button', { name: 'Customize CV', exact: true }).click();
  const drawer = page.getByRole('dialog', { name: 'Customize CV' });
  await drawer.getByRole('combobox', { name: 'Baseline CV' }).selectOption('mine');
  await expect(drawer.getByText('Real Candidate', { exact: true })).toBeVisible();
  await drawer.getByRole('button', { name: 'Customize this CV' }).click();
  await expect(drawer.getByText(/Live AI generation is not connected yet/)).toHaveCount(0);
  await drawer.getByRole('button', { name: 'Select supported' }).click();
  await expect(drawer.getByRole('checkbox', { name: 'Data analysis', exact: true })).toBeChecked();
  await drawer.getByRole('button', { name: 'Generate tailored CV' }).click();
  await expect(drawer.getByRole('textbox', { name: 'Full name', exact: true })).toHaveText('Real Candidate');
  await drawer.getByRole('button', { name: 'Edit', exact: true }).click();
  await drawer.locator('.cv-side-editor textarea').fill('Edited from the side panel');
  await expect(drawer.locator('.cv-paper').getByRole('textbox', { name: 'Professional summary', exact: true })).toHaveText('Edited from the side panel');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
});

test('connection cards expand real people and designed empty states without images', async ({ page }) => {
  await page.route('**/v1/personalized-jobs/cv-job', route => route.fulfill({ json: { ...job, network_connections: [{ name: 'Existing Contact', role: 'Engineer', linkedin_url: 'https://linkedin.com/in/example' }], shared_background_connections: [] } }));
  await page.goto('/jobs/cv-job');
  await expect(page.locator('.jobs-setup-rail')).toHaveCount(0);
  await page.getByRole('button', { name: /Your connections/ }).click();
  await expect(page.getByText('Existing Contact', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: /Shared background/ }).click();
  await expect(page.getByText(/No confirmed overlap yet/)).toBeVisible();
  await expect(page.locator('.job-connections img')).toHaveCount(0);
  await page.screenshot({ path: `test-results/job-connections-v2-${test.info().project.name}.png`, fullPage: true });
});
