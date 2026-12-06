import { test, expect } from 'playwright/test';

const file = { name: 'Same-Baseline.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.7 fixture') };
async function fixture(page) {
  const state = { status: 'processing', uploads: 0, deletes: 0, details: null as any, profile: null as any };
  await page.route('**/v1/**', async route => {
    const url = new URL(route.request().url()), method = route.request().method();
    if (url.pathname === '/v1/documents/upload') { state.uploads++; return route.fulfill({ json: { status: 'queued', status_url: '/cv-upload/upload-job', asset: { asset_id: 'uploaded' } } }); }
    if (url.pathname === '/v1/cv-upload/upload-job') return route.fulfill({ json: { status: state.status, asset_id: 'uploaded' } });
    if (url.pathname === '/v1/documents/assets/uploaded' && method === 'DELETE') { state.deletes++; return route.fulfill({ status: 204 }); }
    if (url.pathname.endsWith('/details')) { state.details = route.request().postDataJSON(); if (state.details.sync_profile) state.profile = { profile: { name: 'Candidate' } }; return route.fulfill({ json: { asset_id: 'uploaded', ...state.details } }); }
    if (url.pathname.endsWith('/editor')) return route.fulfill({ json: { document: { asset_id: 'uploaded', display_name: 'Same Baseline' }, editor: { revision: 0, profile: { name: 'Candidate', summary: 'Analyst', skills: ['SQL'], experience: [], projects: [], education: [], languages: [] } } } });
    if (url.pathname === '/v1/settings' && method === 'PUT') state.profile = route.request().postDataJSON();
    return route.fulfill({ json: url.pathname === '/v1/documents' ? { documents: [{ document_id: 'doc-uploaded', asset_id: 'uploaded', asset_kind: 'workspace_cv', source_origin: 'upload', display_name: 'Same-Baseline.pdf', status: 'failed' }] } : {} });
  });
  return state;
}
async function start(page) {
  await page.goto('/documents');
  await page.getByRole('button', { name: /Upload resume/ }).click();
  await expect(page.getByRole('dialog', { name: 'Upload Resume to Get Started' })).toBeVisible();
  await page.screenshot({ animations: 'disabled', path: `test-results/upload-initial-${test.info().project.name}.png` });
  await page.getByLabel('Resume file', { exact: true }).setInputFiles(file);
  await expect(page.getByRole('dialog', { name: 'Analyzing Your Resume' })).toBeVisible();
  await page.screenshot({ animations: 'disabled', path: `test-results/upload-processing-${test.info().project.name}.png` });
}

test('upload continues across navigation and saves success details', async ({ page }) => {
  const state = await fixture(page);
  await start(page);
  await expect(page.getByRole('progressbar', { name: 'Analyzing resume' })).toBeVisible();
  await expect(page.getByRole('progressbar')).toHaveCSS('height', '4px');
  await expect(page.locator('.resume-upload-progress span').first()).toHaveCSS('background-color', 'rgba(0, 240, 160, 0.8)');
  await expect(page.locator('.resume-upload-backdrop')).toHaveCSS('background-color', 'rgba(0, 0, 0, 0.8)');
  if (test.info().project.name.startsWith('desktop')) await expect(page.getByRole('progressbar')).toHaveCSS('width', '480px');
  await expect(page.locator('.documents-table__row').getByRole('button', { name: 'Edit', exact: true })).toBeDisabled();
  await expect(page.locator('.documents-table__row')).toContainText('Uploading...');
  await page.getByRole('button', { name: 'Continue Browsing', exact: true }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.evaluate(() => { history.pushState({}, '', '/profile'); window.dispatchEvent(new PopStateEvent('popstate')); });
  await expect(page).toHaveURL(/\/profile/);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  state.status = 'ready';
  const success = page.getByRole('dialog', { name: 'Upload Success!' });
  await expect(success).toBeVisible();
  await page.screenshot({ animations: 'disabled', path: `test-results/upload-success-${test.info().project.name}.png` });
  await success.getByLabel('Resume Name').fill('Identical Baseline');
  await success.getByLabel('Target Job Title').fill('Consultant');
  await success.getByRole('button', { name: 'View My Resume' }).click();
  await expect(page).toHaveURL(/\/documents\/assets\/uploaded\/edit/);
  expect(state.details).toEqual({ display_name: 'Identical Baseline', target_job_title: 'Consultant' });
  expect(state.uploads).toBe(1);
  expect(state.deletes).toBe(0);
});

test('cancel removes pending upload and never shows a late success', async ({ page }) => {
  const state = await fixture(page);
  await start(page);
  await page.getByRole('button', { name: 'Cancel Upload' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(state.deletes).toBe(1);
  state.status = 'ready';
  await page.waitForTimeout(1700);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem('runr.resumeUpload'))).toBeNull();
});

test('late cancellation never deletes an existing ready copy of the same PDF', async ({ page }) => {
  const state = await fixture(page);
  let release;
  const response = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/v1/documents/upload?*', async route => {
    state.uploads++;
    await response;
    await route.fulfill({ json: { status: 'queued', status_url: '/cv-upload/upload-job', asset: { asset_id: 'uploaded', metadata: { status: 'ready' } } } });
  });
  await start(page);
  await expect.poll(() => state.uploads).toBe(1);
  await page.getByRole('button', { name: 'Cancel Upload' }).click();
  release();
  await page.waitForTimeout(300);
  expect(state.deletes).toBe(0);
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('validation, failure recovery, reload recovery and profile action', async ({ page }) => {
  const state = await fixture(page);
  await page.goto('/documents');
  await page.getByRole('button', { name: /Upload resume/ }).click();
  await page.getByLabel('Resume file', { exact: true }).setInputFiles({ name: 'bad.txt', mimeType: 'text/plain', buffer: Buffer.from('not a cv') });
  await expect(page.getByRole('alert')).toHaveText('Please upload a PDF or Word document.');
  expect(state.uploads).toBe(0);
  await page.getByLabel('Resume file', { exact: true }).setInputFiles(file);
  state.status = 'failed';
  await expect(page.getByRole('dialog', { name: 'Resume Upload Failed' })).toBeVisible();
  await page.getByRole('button', { name: 'Upload New Resume' }).click();
  state.status = 'processing';
  await page.getByLabel('Resume file', { exact: true }).setInputFiles(file);
  await expect.poll(() => page.evaluate(() => JSON.parse(sessionStorage.getItem('runr.resumeUpload') || '{}').phase)).toBe('processing');
  await page.reload();
  state.status = 'ready';
  await expect(page.getByRole('dialog', { name: 'Upload Success!' })).toBeVisible();
  await page.getByRole('button', { name: 'Update to Profile' }).click();
  await expect(page).toHaveURL(/\/profile/);
  expect(state.profile.profile.name).toBe('Candidate');
  expect(state.uploads).toBe(2);
});
