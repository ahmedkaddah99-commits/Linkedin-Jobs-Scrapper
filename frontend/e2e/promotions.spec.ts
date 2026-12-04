import {test, expect} from 'playwright/test';

async function setup(page, {paid=false, delay=0, fail=false}={}) {
 const events=[], checkouts=[];
 const campaign={campaign_id:'thanksgiving-2026',title:'Thanksgiving Sale',banner_title:'Thanksgiving Sales',subtitle:'Get 3x more interviews with Sprint',badge_note:'Time Limited Offer',cta:'Get Special Offer',discount_percent:60,ends_at:new Date(Date.now()+3*86400000).toISOString(),plan_id:'runr_pro',offer_id:'three_months',popup_delay_ms:delay,benefits:[{heading:'Quality',body:'Hidden jobs'},{heading:'Unlimited',body:'Tailored Resumes'},{heading:'Free',body:'Live Career Coaching'}]};
 let dismissed=false, shown=false;
 const snapshot=()=>({campaign:paid?null:campaign,delivery:{first_recommend_day:shown?'2026-12-01':null},show_banner:!dismissed&&!paid,allow_popup:!shown&&!paid});
 await page.route('**/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname, method=route.request().method();
  if(path.endsWith('/promotions/preview'))return route.fulfill({json:{campaign,preview:true}});
  if(path.endsWith('/promotions/events')){const body=route.request().postDataJSON();events.push(body);let accepted=true;if(body.event==='dismiss_banner')dismissed=true;if(body.event==='popup_shown'){accepted=!shown;shown=true;}return route.fulfill({json:{...snapshot(),accepted,allow_popup:body.event==='popup_shown'?accepted:!shown}});}
  if(path.endsWith('/promotions'))return route.fulfill(fail?{status:503,json:{error:'Unavailable'}}:{json:snapshot()});
  if(path.endsWith('/billing/plans'))return route.fulfill({json:{plans:[{plan_id:'free',display_name:'Free',currency:'USD',quotas:{}},{plan_id:'runr_pro',display_name:'Runr Sprint',currency:'USD',quotas:{runs_per_month:-1},offers:[{offer_id:'one_month',price:39.99,currency:'USD'},{offer_id:'three_months',price:89.99,currency:'USD'},{offer_id:'one_week',price:19.99,currency:'USD'}]}]}});
  if(path.endsWith('/billing/subscription'))return route.fulfill({json:{plan_id:paid?'runr_pro':'free'}});
  if(path.endsWith('/billing/checkout')){checkouts.push(route.request().postDataJSON());return route.fulfill({status:503,json:{error:'Payments are temporarily unavailable. Please try again later.'}});}
  if(path.endsWith('/settings'))return route.fulfill({json:{profile:{name:'Alex',competencies:['SQL']}}});
  if(path.endsWith('/personalized-jobs'))return route.fulfill({json:{jobs:[],total:0}});
  if(path.endsWith('/filter-sets'))return route.fulfill({json:{filter_sets:[]}});
  if(path.endsWith('/auth/me'))return route.fulfill({json:{user:{user_id:'promo-test',plan_id:paid?'runr_pro':'free'}}});
  return route.fulfill({json:{}});
 });
 return {events,checkouts,campaign};
}

test('automatic sale popup matches reference geometry, closes and respects cooldown on reload',async({page},info)=>{
 const state=await setup(page);await page.goto('/jobs');const popup=page.getByRole('dialog',{name:'Thanksgiving Sale',exact:true});await expect(popup).toBeVisible();
 await expect(popup.getByRole('heading',{name:'60% off'})).toBeVisible();await expect(popup.getByRole('region',{name:'Sprint benefits'}).locator('li')).toHaveCount(3);
 const bounds=await popup.boundingBox();expect(Math.round(bounds.width)).toBe(Math.min(560,page.viewportSize().width-32));
 expect(Math.abs(bounds.height-(page.viewportSize().width>600?480:bounds.height))).toBeLessThan(3);
 await page.screenshot({path:info.outputPath('sale-popup.png')});await page.keyboard.press('Escape');await expect(popup).toHaveCount(0);
 await page.reload();await expect(page.locator('.sales-banner')).toBeVisible();await expect(popup).toHaveCount(0);
 expect(state.events.filter(e=>e.event==='popup_shown')).toHaveLength(1);
});

test('banner opens pricing directly; offer preserves server campaign and errors allow retry',async({page},info)=>{
 const state=await setup(page);await page.goto('/profile');await page.locator('.sales-banner-link').click();
 const pricing=page.getByRole('dialog',{name:'Runr Sprint promotion details'});await expect(pricing).toBeVisible();
 await expect(page.getByRole('dialog',{name:'Thanksgiving Sale',exact:true})).toHaveCount(0);
 const quarter=pricing.locator('article.is-featured');await expect(quarter).toContainText('$36.00');await expect(quarter).toContainText('Save 60%');
 await page.screenshot({path:info.outputPath('sale-pricing.png')});await quarter.getByRole('button').click();
 await expect(pricing.getByRole('alert')).toContainText('Payments are temporarily unavailable');
 expect(state.checkouts[0]).toMatchObject({campaign_id:'thanksgiving-2026',plan_id:'runr_pro',offer_id:'three_months'});
 expect(state.checkouts[0]).not.toHaveProperty('discount_percent');await expect(quarter.getByRole('button')).toBeEnabled();
 await pricing.getByRole('button',{name:'Close promotion details'}).click();await expect(pricing).toHaveCount(0);
 await page.getByRole('button',{name:'Dismiss Thanksgiving offer'}).click();await expect(page.locator('.sales-banner')).toHaveCount(0);
 await page.reload();await expect(page.locator('.rp-profile-card')).toBeVisible();await expect(page.locator('.sales-banner')).toHaveCount(0);
});

test('sale CTA reviews details and does not create checkout before a plan is selected',async({page})=>{
 const state=await setup(page);await page.goto('/jobs');const popup=page.getByRole('dialog',{name:'Thanksgiving Sale',exact:true});await popup.getByRole('button',{name:/Get Special Offer/}).click();
 await expect(page.getByRole('dialog',{name:'Runr Sprint promotion details'})).toBeVisible();expect(state.checkouts).toHaveLength(0);
 expect(state.events.some(e=>e.event==='offer_clicked'&&e.placement==='popup')).toBe(true);
});

test('unavailable promotions never block the app and paid accounts have no campaign',async({page})=>{
 await setup(page,{paid:true});await page.goto('/profile');await expect(page.locator('.rp-profile-card')).toBeVisible();await expect(page.locator('.sales-banner')).toHaveCount(0);await expect(page.locator('.sales-popup')).toHaveCount(0);
});

test('campaign service failure leaves the jobs page usable',async({page})=>{
 await setup(page,{fail:true});await page.goto('/jobs');await expect(page.locator('.jobs-list-panel')).toBeVisible();await expect(page.locator('.sales-banner')).toHaveCount(0);
});

test('action-triggered promotion waits for an existing editor to close',async({page})=>{
 await setup(page);await page.goto('/profile');await expect(page.locator('.sales-banner')).toBeVisible();
 await page.getByRole('button',{name:'Edit skills',exact:true}).click();
 await page.evaluate(()=>window.dispatchEvent(new CustomEvent('runr:promotion-action',{detail:'apply'})));
 const popup=page.getByRole('dialog',{name:'Thanksgiving Sale',exact:true});await expect(popup).toHaveCount(0);
 await page.getByRole('button',{name:'Close profile editor'}).click();await expect(popup).toBeVisible();
});

test('paid accounts can preview the campaign without delivery claims or checkout access',async({page})=>{
 const state=await setup(page,{paid:true});await page.goto('/profile');await page.getByRole('button',{name:'Help and walkthroughs'}).click();await page.getByRole('button',{name:'Preview current promotion'}).click();
 const popup=page.getByRole('dialog',{name:'Thanksgiving Sale',exact:true});await expect(popup).toBeVisible();await popup.getByRole('button',{name:'Review details before payment.'}).click();
 const pricing=page.getByRole('dialog',{name:'Runr Sprint promotion details'});await expect(pricing).toBeVisible();await expect(pricing.locator('article.is-featured button')).toBeDisabled();
 expect(state.events.filter(e=>e.event==='popup_shown'||e.event==='offer_clicked')).toHaveLength(0);expect(state.checkouts).toHaveLength(0);
});

test('paid accounts can preview and close the top ribbon independently of the popup',async({page})=>{
 const state=await setup(page,{paid:true});await page.goto('/profile');
 await page.getByRole('button',{name:'Help and walkthroughs'}).click();await page.getByRole('button',{name:'Preview promotion ribbon'}).click();
 const ribbon=page.locator('.sales-banner');await expect(ribbon).toBeVisible();expect((await ribbon.boundingBox()).height).toBe(40);
 const button=await ribbon.getByRole('button',{name:'Dismiss Thanksgiving offer'}).boundingBox(), icon=await ribbon.locator('.sales-banner-close svg').boundingBox();
 expect(button.y+button.height/2).toBe(20);expect(icon.y+icon.height/2).toBe(20);expect(icon.x+icon.width/2).toBe(button.x+button.width/2);
 const upgrade=await page.locator('.runr-upgrade-action').boundingBox(), lightning=await page.locator('.runr-upgrade-action>.runr-sprint-artwork').boundingBox();
 expect(lightning.x-upgrade.x).toBe(4);expect(lightning.y+lightning.height/2).toBe(upgrade.y+upgrade.height/2);
 expect(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--runr-promotion-height'))).toBe('40px');
 await expect(ribbon.getByRole('timer')).toBeVisible();await expect(page.locator('.sales-popup')).toHaveCount(0);
 await ribbon.locator('.sales-banner-link').click();const pricing=page.getByRole('dialog',{name:'Runr Sprint promotion details'});await expect(pricing).toBeVisible();await expect(pricing.locator('article.is-featured button')).toBeDisabled();
 await pricing.getByRole('button',{name:'Close promotion details'}).click();await expect(ribbon).toBeVisible();
 await ribbon.getByRole('button',{name:'Dismiss Thanksgiving offer'}).click();await expect(ribbon).toHaveCount(0);
 expect(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--runr-promotion-height'))).toBe('0px');
 expect(state.events).toHaveLength(0);expect(state.checkouts).toHaveLength(0);
});
