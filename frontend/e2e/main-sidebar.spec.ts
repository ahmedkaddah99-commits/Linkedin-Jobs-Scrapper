import {test,expect} from 'playwright/test';
async function setup(page,{extension=true,synced=false}={}){
 const writes=[],feeds=[];let profile={name:'Alex',linkedin_url:'https://www.linkedin.com/in/alex'},status={last_sync_at:synced?'2026-12-01T10:00:00Z':'',connection_count:10,can_sync:true};
 let sets=[{filter_set_id:'search-a',name:'Product Manager, Germany + United States',filters:{role:['Product Manager','Business Analyst','Data Analyst'],country:['Germany','United States'],work_arrangement:['remote','hybrid']}}];
 await page.addInitScript(({extension})=>{
   if(!extension)return;
   window.chrome=window.chrome||{};window.chrome.runtime={sendMessage:(_id,msg,callback)=>{
     window.__extensionMessages=(window.__extensionMessages||[]).concat(msg.type);
     if(msg.type==='RUNR_WEB_SYNC_LINKEDIN_CONNECTIONS')fetch('/v1/test-sync',{method:'POST'}).then(()=>callback({ok:true,sync:{summary:{parsed:2}}}));
     else callback({ok:true,sync:{extension_connected:true,linkedin_tab_open:true}});
   }};
 },{extension});
 await page.route('**/v1/**',async route=>{
   const url=new URL(route.request().url()),path=url.pathname,method=route.request().method(),body=method==='POST'||method==='PUT'?route.request().postDataJSON():null;
   if(path.endsWith('/test-sync')){status={...status,last_sync_at:'2026-12-02T10:00:00Z',connection_count:2};return route.fulfill({json:{}});}
   if(path.endsWith('/settings')){if(method==='PUT'){writes.push(body);profile={...profile,...body.profile};}return route.fulfill({json:{profile}});}
   if(path.endsWith('/referrals/import/status'))return route.fulfill({json:status});
   if(path.endsWith('/resume-preference'))return route.fulfill({json:{asset_id:'resume-a'}});
   if(path.endsWith('/saved-search'))return route.fulfill({json:{filters:sets[0].filters,active_filter_set_id:'search-a'}});
   if(path.endsWith('/filter-sets')){if(method==='POST'){writes.push(body);const saved={...body,filter_set_id:body.filter_set_id||'new'};sets=[saved];return route.fulfill({json:saved});}return route.fulfill({json:{filter_sets:sets,active_filter_set_id:'search-a'}});}
   if(path.includes('/filter-sets/')&&method==='DELETE'){sets=[];return route.fulfill({json:{deleted:true}});}
   if(path.endsWith('/personalized-jobs')){feeds.push(url.searchParams);return route.fulfill({json:{jobs:[],total:0}});}
   return route.fulfill({json:{}});
 });
 return {writes,feeds,read:()=>({profile,sets,status})};
}
test('saved filters are compact and editing is a draft until confirmed; multi-country survives',async({page},info)=>{
 const state=await setup(page);await page.goto('/jobs');
 const panel=page.getByRole('complementary',{name:'Saved filters',exact:true});await expect(panel.getByRole('button',{name:/Activate Product/})).toBeVisible();
 const searchBox=await page.getByRole('region',{name:'Job search filters'}).boundingBox();
 const listHeader=await page.locator('.jobs-list-panel__header').boundingBox();
 expect(listHeader.y).toBeGreaterThanOrEqual(searchBox.y+searchBox.height);
 await expect(panel).not.toContainText('Active ·');await expect(panel).not.toContainText('Save current search');
 await page.getByRole('button',{name:/Edit Product/}).click();const drawer=page.getByRole('dialog',{name:'All Filters'});
 await expect(drawer.getByLabel('Filter name',{exact:true})).toHaveValue('Product Manager, Germany + United States');
 await drawer.getByRole('combobox',{name:'Country',exact:true}).fill('Canada');await drawer.getByRole('option',{name:'Canada',exact:true}).click();
 await drawer.getByRole('button',{name:'Close filters'}).click();expect(state.writes.length).toBe(0);
 await page.getByRole('button',{name:/Edit Product/}).click();await drawer.getByRole('combobox',{name:'Country',exact:true}).fill('Canada');await drawer.getByRole('option',{name:'Canada',exact:true}).click();
 await drawer.getByLabel('Filter name',{exact:true}).fill('Three countries');await drawer.getByRole('button',{name:'Confirm',exact:true}).click();
 await expect(drawer).toHaveCount(0);expect(state.writes.at(-1).filter_set_id).toBe('search-a');expect(state.writes.at(-1).filters.country).toEqual(['Germany','United States','Canada']);
 await expect.poll(()=>state.feeds.at(-1)?.getAll('country')).toEqual(['Germany','United States','Canada']);
 await expect(page.getByRole('link',{name:'Connections',exact:true})).toHaveCount(0);
 await page.screenshot({path:`test-results/main-sidebar-${info.project.name}.png`,fullPage:true});
 await page.getByRole('button',{name:'Edit Three countries',exact:true}).click();await drawer.getByRole('button',{name:'Delete saved filter'}).click();await expect(drawer).toHaveCount(0);expect(state.read().sets).toEqual([]);
});
test('setup actions use saved resume and real sync messages; Explore keeps LinkedIn closed',async({page})=>{
 const state=await setup(page);await page.goto('/jobs');const tools=page.getByRole('region',{name:'Quick access and tools'});
 await tools.locator('summary').filter({hasText:'Customize Your Resume'}).click();await expect(tools.getByRole('link',{name:'Customize resume',exact:true})).toHaveAttribute('href','/documents/assets/resume-a/edit');
 await tools.locator('summary').filter({hasText:'LinkedIn Connections'}).click();await tools.getByLabel('LinkedIn profile URL').fill('https://www.linkedin.com/in/new-alex');await tools.getByRole('button',{name:'Update URL'}).click();await expect(page.locator('.runr-success-ribbon')).toContainText('updated');expect(state.read().profile.linkedin_url).toContain('new-alex');
 await tools.getByRole('button',{name:'Import connections',exact:true}).click();await expect(page.locator('.runr-success-ribbon')).toContainText('2 connections processed');await expect(tools.getByRole('button',{name:'Sync connections'})).toBeVisible();
 expect(await page.evaluate(()=>window.__extensionMessages)).toContain('RUNR_WEB_SYNC_LINKEDIN_CONNECTIONS');
 await page.goto('/explore');const card=page.locator('#linkedin');await expect(card).not.toHaveAttribute('open','');await expect(card.getByLabel('LinkedIn profile URL')).not.toBeVisible();const promptBefore=await page.locator('.explore-prompt').boundingBox();await card.locator('summary').click();if(page.viewportSize().width>1050){const promptAfter=await page.locator('.explore-prompt').boundingBox();expect(promptAfter.y).toBe(promptBefore.y);}await expect(card.getByLabel('LinkedIn profile URL')).toHaveValue('https://www.linkedin.com/in/new-alex');
 await page.goto('/refer');await expect(page).toHaveURL(/explore#linkedin$/);
});
test('missing extension never reports a successful LinkedIn connection',async({page})=>{
 await setup(page,{extension:false});await page.goto('/explore');const card=page.locator('#linkedin');await card.locator('summary').click();await card.getByRole('button',{name:'Import connections',exact:true}).click();await expect(card.getByRole('alert')).toContainText(/extension|respond|connection/i);await expect(card.getByRole('button',{name:'Sync connections'})).toHaveCount(0);
});

test('catalog loading and refresh never render a ribbon, while failures still offer Retry',async({page})=>{
 await setup(page);let release;let delayed=true;
 await page.route('**/v1/personalized-jobs?**',async route=>{if(delayed)await new Promise(resolve=>{release=resolve;});return route.fulfill({status:503,json:{error:'Catalog temporarily unavailable'}});});
 await page.goto('/jobs');await expect(page.getByText('Loading jobs',{exact:true})).toBeVisible();
 await expect(page.locator('.jobs-catalog-state')).toHaveCount(0);await expect(page.getByText('Loading the shared jobs catalog...',{exact:true})).toHaveCount(0);
 await expect.poll(()=>typeof release).toBe('function');delayed=false;release();await expect(page.getByRole('alert')).toContainText('Jobs are temporarily unavailable');await expect(page.getByRole('button',{name:'Retry',exact:true})).toBeVisible();await expect(page.locator('.jobs-catalog-state')).toHaveCount(0);
});
