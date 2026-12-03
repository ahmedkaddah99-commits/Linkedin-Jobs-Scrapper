import { test, expect } from 'playwright/test';

async function navigation(page) {
  if ((page.viewportSize()?.width || 0) < 768) await page.getByRole('button', {name:'Open navigation', exact:true}).click();
  return page.getByRole('complementary', {name:'Main navigation'});
}

test.beforeEach(async ({page}) => {
  await page.route('**/v1/**', route => {
    const path = new URL(route.request().url()).pathname;
    const json = path.endsWith('/saved-search') ? {filters:{role:['Product Manager']}}
      : path.endsWith('/filter-sets') ? {filter_sets:[]}
      : path.endsWith('/personalized-jobs') ? {jobs:[],total:0}
      : path.endsWith('/companies') ? {companies:[{company_id:'acme',name:'Acme'}]}
      : path.endsWith('/settings') ? {profile:{name:'Alex'}}
      : path.endsWith('/billing/plans') ? {plans:[{plan_id:'free',display_name:'Free',limits:{}},{plan_id:'runr_pro',display_name:'Runr Sprint',limits:{},offers:[{offer_id:'one_month',price:20,currency:'EUR',display_name:'One month'}]}]}
      : path.endsWith('/billing/subscription') ? {plan_id:'free',plan:{display_name:'Free'}}
      : path.endsWith('/job-alerts') ? {preferences:{instant:false,digest:false,instant_limit:1,digest_frequency:'daily'},delivery_available:false}
      : {};
    return route.fulfill({json});
  });
});

test('Explore introduction keeps the underlying route, remembers dismissal and can be reopened', async ({page}, info) => {
  await page.goto('/jobs');
  await (await navigation(page)).getByRole('link',{name:'Explore',exact:true}).click();
  const dialog = page.getByRole('dialog',{name:'Meet your Runr search assistant'});
  await expect(dialog).toBeVisible(); await expect(page).toHaveURL(/\/jobs$/);
  await expect(dialog.getByRole('link',{name:'Try it now'})).toHaveAttribute('href','/agent');
  await page.screenshot({path:`test-results/guidance-intro-${info.project.name}.png`});
  await page.keyboard.press('Escape'); await expect(dialog).toHaveCount(0);
  await page.reload();
  await (await navigation(page)).getByRole('link',{name:'Explore',exact:true}).click();
  await expect(page).toHaveURL(/\/explore$/); await expect(dialog).toHaveCount(0);
  await page.getByRole('button',{name:'Help and walkthroughs'}).click();
  await page.getByRole('button',{name:'Meet the Runr assistant'}).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('link',{name:'Try it now'}).click();
  await expect(page).toHaveURL(/\/agent$/);
  await expect(page.getByRole('heading',{name:'Your personal job-search assistant'})).toBeVisible();
});

test('search ribbon selects a real employer and upgrade preserves the search', async ({page}, info) => {
  const queries = [];
  await page.route('**/v1/personalized-jobs?**', route => {queries.push(new URL(route.request().url()).searchParams);return route.fulfill({json:{jobs:[],total:0}});});
  await page.goto('/jobs');
  const search = page.getByRole('region',{name:'Search jobs'}).getByRole('combobox',{name:'Search job title or company'});
  await expect(page.locator('.reference-top-header').getByRole('combobox',{name:'Search job title or company'})).toBeVisible();
  const ribbon = await page.getByRole('region',{name:'Search jobs'}).boundingBox();
  const upgrade = await page.getByRole('button',{name:/^Upgrade to Sprint/}).boundingBox();
  if(page.viewportSize().width >= 768){
    expect(Math.abs((ribbon.y+ribbon.height/2)-(upgrade.y+upgrade.height/2))).toBeLessThan(3);
    expect(ribbon.x+ribbon.width).toBeLessThanOrEqual(upgrade.x);
  }
  await expect(page.locator('main .reference-search-ribbon')).toHaveCount(0);
  await page.screenshot({path:'test-results/header-search-'+info.project.name+'.png'});
  const filters = await page.getByRole('region',{name:'Job search filters'}).boundingBox();
  expect(ribbon.y + ribbon.height).toBeLessThanOrEqual(filters.y + 1);
  await search.fill('Acme'); await page.getByRole('option',{name:'Acme',exact:true}).click();
  await expect.poll(() => queries.at(-1)?.get('company_id')).toBe('acme');
  await page.getByRole('button',{name:/^Upgrade to Sprint/}).click();
  const plans = page.getByRole('dialog',{name:'Choose your Runr plan'});
  await expect(plans.getByRole('heading',{name:'Monthly',exact:true})).toBeVisible();
  await expect(plans.getByText('€20.00',{exact:false})).toBeVisible();
  await page.screenshot({path:`test-results/guidance-plans-${info.project.name}.png`});
  await page.keyboard.press('Escape');
  await expect(page).toHaveURL(/\/jobs$/); await expect(search).toHaveValue('Acme');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test('Explore promotion and plan comparison unwind one layer at a time', async ({page}) => {
  await page.goto('/explore');
  await page.getByRole('textbox',{name:'Your ideal role'}).fill('Product roles in Berlin');
  await page.getByRole('button',{name:'Explore Sprint'}).click();
  await page.getByRole('button',{name:'Compare Runr plans'}).click();
  await expect(page.getByRole('dialog',{name:'Choose your Runr plan'})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog',{name:'Take your search further with Runr Sprint'})).toBeVisible();
  await page.getByRole('button',{name:'Keep exploring'}).click();
  await expect(page.getByRole('textbox',{name:'Your ideal role'})).toHaveValue('Product roles in Berlin');
});

test('plan modal uses existing checkout offers and keeps errors reviewable', async ({page}) => {
  let checkout;
  await page.route('**/v1/billing/checkout', async route => {
    checkout = route.request().postDataJSON();
    await route.fulfill({status:503,json:{error:{message:'Checkout temporarily unavailable'}}});
  });
  await page.goto('/explore');
  await page.getByRole('button',{name:/^Upgrade to Sprint/}).click();
  const modal = page.getByRole('dialog',{name:'Choose your Runr plan'});
  await modal.getByRole('button',{name:'Upgrade Now',exact:true}).click();
  await expect.poll(() => checkout).toMatchObject({plan_id:'runr_pro',offer_id:'one_month',source_page:'/pricing'});
  await expect(modal).toBeVisible();
  await expect(modal.getByRole('button',{name:'Upgrade Now',exact:true})).toBeEnabled();
  await expect(page).toHaveURL(/\/explore$/);
});

test('Autofill promotion reopens and its CTA reaches the real setup guide', async ({page}, info) => {
  await page.goto('/explore');
  await (await navigation(page)).getByRole('button',{name:/Smart Job Autofill/}).click();
  const modal = page.getByRole('dialog',{name:'Less typing. More time for your next move.'});
  await expect(modal).toBeVisible(); await expect(page).toHaveURL(/\/explore$/);
  await page.screenshot({path:`test-results/guidance-autofill-${info.project.name}.png`});
  await modal.getByRole('button',{name:'Close guide'}).click();
  await (await navigation(page)).getByRole('button',{name:/Smart Job Autofill/}).click();
  await expect(modal.getByRole('link',{name:'Enable Runr Autofill'})).toHaveAttribute('href',/chromewebstore\.google\.com/);
  await expect(modal.getByRole('link',{name:'Enable Runr Autofill'})).toHaveAttribute('target','_blank');
  await modal.getByRole('link',{name:'Connection setup guide'}).click();
  await expect(page).toHaveURL(/\/apply-extension$/);
  await expect(page.getByRole('link',{name:/Install extension/})).toHaveAttribute('href',/chromewebstore\.google\.com/);
});

test('Messages routes to alert preferences over the same page and feedback downloads without sending', async ({page}) => {
  await page.goto('/explore');
  await (await navigation(page)).getByRole('button',{name:'Messages',exact:true}).click();
  await page.getByRole('button',{name:'Manage job alerts',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Job Alerts Preference'})).toBeVisible();
  await expect(page).toHaveURL(/\/explore$/);
  await page.getByRole('button',{name:'Close settings'}).click();
  await (await navigation(page)).getByRole('button',{name:'Feedback',exact:true}).click();
  await page.getByLabel('Details',{exact:true}).fill('The search example is useful.');
  const download = page.waitForEvent('download');
  await page.getByRole('button',{name:'Download feedback'}).click();
  expect((await download).suggestedFilename()).toBe('runr-feedback.txt');
  await expect(page.getByRole('status')).toContainText('It has not been sent');
});

test('walkthrough supports Back, Next, dismissal, replay and destinations', async ({page}, info) => {
  await page.goto('/agent');
  await page.getByRole('button',{name:'See how your search works'}).click();
  const modal = page.getByRole('dialog',{name:'Your Runr walkthrough'});
  await expect(modal).toContainText('Confirm your profile');
  await expect(modal.getByRole('button',{name:'Back',exact:true})).toBeDisabled();
  await modal.getByRole('button',{name:'Next',exact:true}).click();
  await expect(modal).toContainText('Refine your target role');
  await modal.getByRole('button',{name:'Back',exact:true}).click();
  await page.screenshot({path:`test-results/guidance-tour-${info.project.name}.png`});
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'See how your search works'}).click();
  await modal.getByRole('link',{name:'Review profile →'}).click();
  await expect(page).toHaveURL(/\/profile$/); await expect(modal).toHaveCount(0);
});

test('Hidden Jobs explains the free filter and enables it only after the CTA', async ({page}) => {
  const queries = [];
  await page.route('**/v1/personalized-jobs?**', route => {queries.push(new URL(route.request().url()).searchParams);return route.fulfill({json:{jobs:[],total:0}});});
  await page.goto('/jobs');
  const hidden = page.getByRole('button',{name:'Hidden Jobs',exact:true});
  await hidden.click();
  const modal = page.getByRole('dialog',{name:'Find jobs at the source'});
  await expect(modal).toContainText('available on every Runr plan');
  expect(queries.at(-1)?.get('employer_site_only')).not.toBe('true');
  await modal.getByRole('button',{name:'Show employer-sourced jobs'}).click();
  await expect(hidden).toHaveAttribute('aria-pressed','true');
  await expect.poll(() => queries.at(-1)?.get('employer_site_only')).toBe('true');
  await hidden.click(); await expect(hidden).toHaveAttribute('aria-pressed','false');
  await hidden.click(); await expect(modal).toHaveCount(0);
});

test('desktop filters use two rows at common widths and the final filter stays usable', async ({page}, info) => {
  test.skip(info.project.name.includes('mobile'), 'Desktop row layout; mobile keeps wrapped controls.');
  await page.goto('/jobs');
  await expect(page.locator('.jobs-quick-filter > button')).toHaveCount(8);
  for (const width of [1280, 1440, 1600, 1920]) {
    await page.setViewportSize({width,height:1000});
    const region = page.getByRole('region',{name:'Job search filters'});
    const rows = await region.locator('.jobs-quick-filter > button, .jobs-search-bar__actions > .jobs-filter-pill').evaluateAll(nodes => [...new Set(nodes.map(el => Math.round(el.getBoundingClientRect().top)))]);
    expect(rows.length, `Filter rows at ${width}px`).toBe(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({path:`test-results/two-row-filters-${width}.png`});
    await region.getByRole('button',{name:'Years of Experience: Years of Experience',exact:true}).click();
    await expect(region.getByRole('group',{name:'Years of Experience',exact:true})).toBeVisible();
    await page.keyboard.press('Escape');
  }
});

test('matching promotion artwork loads locally in the announcement, Autofill and source guide', async ({page}) => {
  await page.goto('/jobs');
  await expect(page.locator('.runr-upgrade-action img')).toHaveAttribute('src','/images/reference-guidance/sprint.svg');
  await page.getByRole('button',{name:'Help and walkthroughs'}).click();
  await page.getByRole('button',{name:'Meet the Runr assistant',exact:true}).click();
  await expect.poll(() => page.getByRole('dialog').locator('.runr-guidance__feature-icon').evaluateAll(images => images.filter(img => img.complete && img.naturalWidth > 0).length)).toBe(4);
  await page.keyboard.press('Escape');
  await (await navigation(page)).getByRole('button',{name:/Smart Job Autofill/}).click();
  const autofill = page.getByRole('img',{name:'Application autofill preview'});
  await expect.poll(() => autofill.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true);
  await page.screenshot({path:`test-results/reference-autofill-${page.viewportSize().width}.png`});
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Hidden Jobs',exact:true}).click();
  const preview = page.getByRole('img',{name:'Illustrative employer-job preview'});
  await expect.poll(() => preview.evaluate(img => img.complete && img.naturalWidth > 0)).toBe(true);
  await expect(page.getByRole('dialog')).toContainText('available on every Runr plan');
});

test('sidebar compacts automatically on laptops and short windows with a usable expand control', async ({page}, info) => {
  test.skip(info.project.name.includes('mobile'), 'Desktop responsive rail.');
  await page.setViewportSize({width:1366,height:900});
  await page.goto('/jobs');
  const sidebar = page.getByRole('complementary',{name:'Main navigation',exact:true});
  await expect(sidebar).toHaveAttribute('data-compact','true');
  expect((await sidebar.boundingBox()).width).toBe(72);
  await expect(sidebar.getByRole('link',{name:'Profile',exact:true})).toHaveAttribute('title','Profile');
  await sidebar.getByRole('button',{name:'Expand navigation',exact:true}).click();
  await expect(sidebar).toHaveAttribute('data-compact','false');
  expect((await sidebar.boundingBox()).width).toBe(240);
  await sidebar.getByRole('button',{name:'Compact navigation',exact:true}).click();
  await page.screenshot({path:'test-results/compact-laptop-1366.png'});
  await page.setViewportSize({width:1920,height:1080});
  await expect(sidebar).toHaveAttribute('data-compact','false');
  await page.setViewportSize({width:1920,height:720});
  await expect(sidebar).toHaveAttribute('data-compact','true');
});

test('job totals appear only inside filter selection and follow the unconfirmed draft', async ({page}, info) => {
  const queries = [];
  await page.route('**/v1/personalized-jobs?**', route => {
    const params = new URL(route.request().url()).searchParams;
    queries.push(params);
    return route.fulfill({json:{jobs:[],total:params.get('posted_within_days') === '1' ? 17 : 42}});
  });
  await page.goto('/jobs');
  await expect(page.getByRole('combobox',{name:'Sort jobs'})).toBeVisible();
  await expect(page.locator('.jobs-list-panel__header')).toHaveCount(0);
  await expect(page.getByText('42 matching jobs',{exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Date Posted: Date Posted',exact:true}).click();
  const picker = page.getByRole('group',{name:'Date Posted',exact:true});
  await expect(picker.getByRole('status')).toHaveText('42 jobs');
  await picker.getByRole('radio',{name:'Past 24 hours',exact:true}).check();
  await expect(picker.getByRole('status')).toHaveText('17 jobs');
  expect(queries.filter(query => query.get('limit') === '25').at(-1)?.get('posted_within_days')).not.toBe('1');
  await page.screenshot({path:`test-results/count-in-filter-${info.project.name}.png`});
  await picker.getByRole('button',{name:'Confirm',exact:true}).click();
  await expect.poll(() => queries.filter(query => query.get('limit') === '25').at(-1)?.get('posted_within_days')).toBe('1');
  await page.getByRole('button',{name:'All Filters',exact:true}).click();
  const dialog = page.getByRole('dialog',{name:'All Filters',exact:true});
  await expect(dialog.getByRole('status')).toHaveText('17 jobs');
  await dialog.getByRole('button',{name:'Close filters',exact:true}).click();
  await expect(page.getByRole('status').filter({hasText:'17 jobs'})).toHaveCount(0);
});
