import { expect, test } from 'playwright/test';

const profile = () => ({ name: 'Alex Lee Morgan', first_name: 'Alex', middle_name: 'Lee', last_name: 'Morgan', email: 'alex@example.com', phone: '1512345678', phone_country_code: '+49', phone_type: 'Mobile', location: 'Example Street 1, Munich, Germany', address_line: 'Example Street 1', country: 'Germany', state: 'Bavaria', city: 'Munich', county: '', postal_code: '80331', linkedin_url: 'https://www.linkedin.com/in/alex-morgan', competencies: ['Research', 'Design', 'SQL'], education: [{ institution: 'Example University', degree_title: 'M.Sc.', field: 'Design', start_date: '2020-09', end_date: '2022-06', gpa: '3.8' }, { institution: 'Second University', degree_title: 'B.Sc.', field: 'Computing', start_date: '2016-09', end_date: '2020-06' }], recent_experience: [{ company: 'Example Studio', title: 'Designer', job_type: 'Full-time', start_date: '2022-07', end_date: '', current: true, description: 'Designed useful products.', bullets: ['Built a useful product', 'Led research'] }], application_details: { work_countries: ['United States'], work_authorizations: { 'United States': { citizen: 'No', authorized: 'Yes', requires_sponsorship: 'No', basis: 'Work visa' } }, disability: 'Decline to state', veteran: 'No', gender: 'Decline to state', lgbtq: 'Decline to state', race: 'Decline to state', hispanic_latino: 'Decline to state', sexual_orientation: ['Decline to state'], pronouns: 'They/Them' } });
async function setup(page, options = {}) {
  let settings = { account: { email: 'alex@example.com' }, profile: profile(), profile_edited_fields: [], ...options };
  const writes = [];
  let fail = false;
  await page.route('**/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/settings')) {
      if (route.request().method() === 'PUT') {
        const body = route.request().postDataJSON(); writes.push(body);
        if (fail) { fail = false; return route.fulfill({ status: 503, json: { error: 'Unable to save. Please try again.' } }); }
        settings = { ...settings, profile: { ...settings.profile, ...body.profile }, profile_edited_fields: [...new Set([...settings.profile_edited_fields, ...body.profile_edited_fields])] };
      }
      return route.fulfill({ json: settings });
    }
    if (path.endsWith('/personalized-jobs/preferences')) return route.fulfill({ json: { preferences: { target_roles: ['Designer'] } } });
    return route.fulfill({ json: {} });
  });
  await page.goto('/profile'); await expect(page.getByRole('heading', { name: settings.profile.name || 'Your name', exact: true })).toBeVisible();
  return { read: () => settings, writes, failNext: () => { fail = true; } };
}
const drawer = page => page.getByRole('dialog', { name: 'Edit profile section' });
async function select(page, label, value) { const field = drawer(page).getByRole('combobox', { name: label, exact: true }); await field.click(); await drawer(page).getByRole('option', { name: value, exact: true }).click(); }
async function save(page) { await drawer(page).getByRole('button', { name: 'UPDATE', exact: true }).click(); await expect(drawer(page)).toHaveCount(0); }

test('five sections, reference layout, personal edits, cancel, LinkedIn and resume actions', async ({ page }, info) => {
  const state = await setup(page);
  await expect(page.getByRole('navigation', { name: 'Profile overview sections' }).getByRole('link')).toHaveCount(5);
  await expect(page.getByText('Your profile data is kept private and secure.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Manage My Resume', exact: true })).toHaveAttribute('href', '/documents');
  await expect(page.getByRole('link', { name: 'Install Extension', exact: true })).toHaveAttribute('href', /chromewebstore/);
  await page.screenshot({ path: info.outputPath('profile-overview.png'), fullPage: true });
  await page.getByRole('button', { name: 'Edit personal details', exact: true }).click();
  const box = await drawer(page).boundingBox();
  expect(box?.width).toBe(Math.min(808, page.viewportSize().width));
  await expect(drawer(page).getByLabel('First Name', { exact: true })).toHaveValue('Alex');
  await drawer(page).getByLabel('First Name', { exact: true }).fill('Taylor');
  await drawer(page).getByLabel('Middle Name', { exact: true }).fill('');
  await drawer(page).getByLabel('County', { exact: true }).fill('Munich');
  await drawer(page).getByLabel('GitHub URL', { exact: true }).fill('https://github.com/taylor');
  await page.screenshot({ path: info.outputPath('profile-personal.png') }); await save(page);
  expect(state.read().profile.name).toBe('Taylor Morgan'); expect(state.read().profile.middle_name).toBe('');
  expect(state.writes[0].profile.competencies).toBeUndefined();
  await page.reload(); await expect(page.getByRole('heading', { name: 'Taylor Morgan' })).toBeVisible();
  const opener = page.getByRole('button', { name: 'Edit personal details', exact: true }); await opener.click();
  await drawer(page).getByLabel('First Name', { exact: true }).fill('Unsaved'); await page.keyboard.press('Escape'); await expect(opener).toBeFocused();
  expect(state.read().profile.first_name).toBe('Taylor');
  await page.getByRole('button', { name: 'Update Linkedin URL', exact: true }).click();
  await drawer(page).getByLabel('LinkedIn URL', { exact: true }).fill('https://www.linkedin.com/in/taylor-morgan'); await save(page);
  expect(state.writes.at(-1).profile).toEqual({ linkedin_url: 'https://www.linkedin.com/in/taylor-morgan' });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test('education and experience reorder, dates, current flags, bullets and removal persist', async ({ page }, info) => {
  const state = await setup(page); await page.getByRole('button', { name: 'Edit education', exact: true }).click();
  await drawer(page).getByRole('button', { name: 'Reorder Education 2', exact: true }).focus(); await page.keyboard.press('ArrowUp');
  await expect(drawer(page).getByLabel('School Name', { exact: true }).first()).toHaveValue('Second University');
  await drawer(page).getByLabel('Start Date', { exact: true }).first().fill('2015-09'); await page.keyboard.press('Escape');
  await drawer(page).getByLabel('I currently study here', { exact: true }).first().check();
  await page.screenshot({ path: info.outputPath('profile-education.png') }); await save(page);
  expect(state.read().profile.education[0].institution).toBe('Second University'); expect(state.read().profile.education[0].end_date).toBe('');
  await page.getByRole('button', { name: 'Edit work experience', exact: true }).click();
  await drawer(page).getByLabel('Work experience 1 bullet point 1', { exact: true }).fill('Designed a successful product');
  await drawer(page).getByRole('button', { name: 'Remove work experience 1 bullet point 2', exact: true }).click();
  await drawer(page).getByRole('button', { name: '＋ Bullet points', exact: true }).click();
  await drawer(page).getByLabel('Work experience 1 bullet point 2', { exact: true }).fill('Validated design decisions');
  await page.screenshot({ path: info.outputPath('profile-experience.png') }); await save(page);
  expect(state.read().profile.recent_experience[0].bullets).toEqual(['Designed a successful product', 'Validated design decisions']);
  await page.getByRole('button', { name: 'Edit education', exact: true }).click(); await drawer(page).getByRole('button', { name: 'Remove education 2', exact: true }).click(); await save(page);
  expect(state.read().profile.education).toHaveLength(1);
  await page.reload(); await expect(page.getByText('Validated design decisions', { exact: true })).toBeVisible();
});

test('skill clear stays clear, failed save keeps draft, and retry saves once', async ({ page }, info) => {
  const state = await setup(page); await page.getByRole('button', { name: 'Edit skills', exact: true }).click();
  for (const skill of ['Research', 'Design', 'SQL']) await drawer(page).getByRole('button', { name: `Remove ${skill}`, exact: true }).click();
  await save(page); await page.reload(); await expect(page.getByText('SQL', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Edit skills', exact: true }).click();
  await drawer(page).getByRole('combobox', { name: 'Skills', exact: true }).fill('GenAI (OpenAI, Hugging Face)'); await drawer(page).getByRole('combobox', { name: 'Skills', exact: true }).press('Enter');
  await page.screenshot({ path: info.outputPath('profile-skills.png') }); state.failNext();
  await drawer(page).getByRole('button', { name: 'UPDATE', exact: true }).click(); await expect(drawer(page).getByRole('alert')).toBeVisible();
  await expect(drawer(page).getByRole('button', { name: 'Remove GenAI (OpenAI, Hugging Face)', exact: true })).toBeVisible(); await save(page);
  expect(state.read().profile.competencies).toEqual(['GenAI (OpenAI, Hugging Face)']);
});

test('employment country-specific answers and multi-selection survive reload', async ({ page }, info) => {
  const state = await setup(page); await page.getByRole('button', { name: 'Edit equal employment', exact: true }).click();
  await drawer(page).getByRole('button', { name: 'Canada', exact: true }).click();
  const canada = drawer(page).getByRole('region', { name: 'Canada work authorization' });
  await canada.getByRole('radio', { name: 'Yes', exact: true }).check();
  await select(page, 'What is your gender?', 'Non-Binary'); await select(page, 'What Are Your Pronouns?', 'They/Them');
  await select(page, 'How would you describe your sexual orientation? (mark all that apply)', 'Queer'); await page.keyboard.press('Escape');
  await page.screenshot({ path: info.outputPath('profile-employment.png') }); await save(page);
  expect(state.read().profile.application_details.work_countries).toEqual(['United States', 'Canada']);
  expect(state.read().profile.application_details.work_authorizations.Canada.citizen).toBe('Yes');
  expect(state.read().profile.application_details.sexual_orientation).toContain('Queer');
  await page.reload(); await expect(page.getByText('Non-Binary', { exact: true })).toBeVisible();
});

test('month picker validates reversed dates and keyboard selection closes only the picker', async ({ page }) => {
  await setup(page); await page.getByRole('button', { name: 'Edit education', exact: true }).click();
  await drawer(page).getByLabel('Start Date', { exact: true }).first().fill('2025-01'); await page.keyboard.press('Escape');
  await drawer(page).getByRole('button', { name: 'UPDATE', exact: true }).click(); await expect(drawer(page).getByRole('alert')).toHaveText('End date must be after the start date.');
  await drawer(page).getByLabel('Start Date', { exact: true }).first().fill('2020-09'); await page.keyboard.press('Escape'); await save(page);
});

test('adding records accepts custom school and company values and preserves existing records', async ({ page }) => {
  const state = await setup(page); await page.getByRole('button', { name: 'Edit education', exact: true }).click();
  await drawer(page).getByRole('button', { name: '＋ Add Education', exact: true }).click();
  await drawer(page).getByLabel('School Name', { exact: true }).last().fill('New University');
  await drawer(page).getByLabel('Major', { exact: true }).last().fill('Business');
  await drawer(page).getByLabel('Degree Type', { exact: true }).last().fill('MBA'); await page.keyboard.press('Enter');
  await save(page); expect(state.read().profile.education).toHaveLength(3); expect(state.read().profile.education[2].institution).toBe('New University');
  await page.getByRole('button', { name: 'Edit work experience', exact: true }).click(); await drawer(page).getByRole('button', { name: '＋ Add Work Experience', exact: true }).click();
  await drawer(page).getByLabel('Job Title', { exact: true }).last().fill('Lead Designer');
  await drawer(page).getByLabel('Company', { exact: true }).last().fill('New Company');
  await drawer(page).getByLabel('Job Type', { exact: true }).last().click(); await drawer(page).getByRole('option', { name: 'Part-time', exact: true }).click();
  await save(page); expect(state.read().profile.recent_experience).toHaveLength(2); expect(state.read().profile.recent_experience[1].company).toBe('New Company');
});

test('section anchors and extension-required refresh give a real outcome', async ({ page }) => {
  await setup(page); const navigation = page.getByRole('navigation', { name: 'Profile overview sections' });
  await navigation.getByRole('link', { name: 'Skills', exact: true }).click();
  await expect(page).toHaveURL(/#skills$/); await expect(navigation.getByRole('link', { name: 'Skills', exact: true })).toHaveAttribute('aria-current', 'location');
  await page.getByRole('complementary', { name: 'Profile actions' }).getByRole('button', { name: 'Sync connections', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('Install the Runr browser extension');
});

test('section navigation visibly scrolls in both directions and pencil strokes fit the canvas', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' });
  const data = profile();
  data.recent_experience[0].bullets = Array.from({ length: 24 }, (_, i) => `Project ${i + 1}: delivered research and design outcomes.`);
  await setup(page, { profile: data });
  const navigation = page.getByRole('navigation', { name: 'Profile overview sections' });
  await page.evaluate(() => {
    window.__profileScrollSamples = [];
    window.addEventListener('scroll', () => window.__profileScrollSamples.push(window.scrollY));
  });
  for (const [label, target, direction] of [['Skills', 'skills', 1], ['Work Experience', 'work-experience', -1], ['Personal', 'personal', -1]]) {
    const before = await page.evaluate(() => { window.__profileScrollSamples = []; return scrollY; });
    await navigation.getByRole('link', { name: label, exact: true }).click();
    await expect.poll(() => page.locator(`#${target}`).evaluate(e => Math.round(e.getBoundingClientRect().top))).toBeLessThanOrEqual(121);
    await page.waitForTimeout(900);
    const samples = await page.evaluate(() => window.__profileScrollSamples);
    expect(samples.length).toBeGreaterThan(3);
    expect((samples.at(-1) - before) * direction).toBeGreaterThan(10);
    expect(new Set(samples.map(Math.round)).size).toBeGreaterThan(3);
    await expect(navigation.getByRole('link', { name: label, exact: true })).toHaveAttribute('aria-current', 'location');
  }
  const bounds = await page.getByRole('button', { name: 'Edit personal details', exact: true }).locator('svg').evaluate(svg => {
    const box = svg.getBBox(), inset = parseFloat(getComputedStyle(svg).strokeWidth) / 2;
    return { left: box.x - inset, top: box.y - inset, right: box.x + box.width + inset, bottom: box.y + box.height + inset };
  });
  expect(bounds.left).toBeGreaterThanOrEqual(0); expect(bounds.top).toBeGreaterThanOrEqual(0);
  expect(bounds.right).toBeLessThanOrEqual(24); expect(bounds.bottom).toBeLessThanOrEqual(24);
});


test('profile success uses the reference green ribbon only after a confirmed save', async ({ page }, info) => {
  const state=await setup(page);
  await page.getByRole('button',{name:'Edit personal details',exact:true}).click();
  await drawer(page).getByLabel('First Name',{exact:true}).fill('Taylor');state.failNext();
  await drawer(page).getByRole('button',{name:'UPDATE',exact:true}).click();
  await expect(drawer(page).getByRole('alert')).toBeVisible();await expect(page.locator('.runr-success-ribbon')).toHaveCount(0);
  await save(page);const ribbon=page.locator('.runr-success-ribbon');await expect(ribbon).toHaveText('Your profile has been updated.');
  const style=await ribbon.evaluate(e=>{const s=getComputedStyle(e);return{top:s.top,background:s.backgroundColor,padding:s.padding,radius:s.borderRadius};});
  expect(style).toEqual({top:'24px',background:'rgb(125, 245, 205)',padding:'12px',radius:'8px'});
  const bounds=await ribbon.boundingBox(),width=page.viewportSize().width;
  expect(bounds.x).toBeGreaterThanOrEqual(16);expect(bounds.x+bounds.width).toBeLessThanOrEqual(width-16);expect(Math.abs(bounds.x+bounds.width/2-width/2)).toBeLessThan(1);
  await page.screenshot({path:info.outputPath('profile-success-ribbon.png')});
  await expect(ribbon).toHaveCount(0,{timeout:6000});
});
