import {test,expect} from 'playwright/test';

const job={canonical_job_id:'letter-job',title:'Business Analyst',company:'Example Company',location:'Berlin',apply_url:'https://example.invalid/apply',source_url:'https://example.invalid/role',description_intelligence:{state:'available',prompt_version:'runr_description_nemo_v3'},runr_summary:{overview:'Improve business operations.'}};
async function fixtures(page) {
  let rows=[{review_id:'external_one',title:'Business Analyst',company:'Example Company',location:'Berlin',tracker_status:'applied',application_date:'2026-12-03',job_workspace_url:'/jobs/letter-job'}, {review_id:'external_two',title:'Product Manager',company:'Second Company',location:'Munich',tracker_status:'interview_invited',application_date:'2026-12-01'}];
  const generated:any[]=[], exports:any[]=[], writes:any[]=[];
  await page.route('**/v1/**',async route => {
    const url=new URL(route.request().url()),path=url.pathname,body=route.request().postDataJSON();
    if(path.endsWith('/personalized-jobs/letter-job'))return route.fulfill({json:job});
    if(path.endsWith('/personalized-jobs/letter-job/applied')){writes.push(body);return route.fulfill({json:{state:'applied'}});}
    if(path.endsWith('/documents'))return route.fulfill({json:{documents:[{asset_id:'owned',asset_kind:'workspace_cv',display_name:'Primary Resume'}]}});
    if(path.endsWith('/resume-preference'))return route.fulfill({json:{asset_id:'owned'}});
    if(path.endsWith('/documents/assets/owned/editor'))return route.fulfill({json:{editor:{revision:7,profile:{name:'Example Candidate'}}}});
    if(path.endsWith('/cv-customization/letter')){generated.push(body);return route.fulfill({json:{text:body.current_text ? 'Dear Hiring Team,\n\nRewritten letter with supported experience.\n\nExample Candidate' : 'Dear Hiring Team,\n\nA letter based on my actual experience.\n\nExample Candidate'}});}
    if(path.endsWith('/cv-customization/letter-export')){exports.push(body);return route.fulfill({json:{data_base64:Buffer.from('fixture export').toString('base64'),mime_type:'application/octet-stream',filename:`Runr-Cover-Letter.${body.format}`}});}
    if(path.endsWith('/tracker/applied/bulk')){const ids=body.review_ids;rows=rows.filter(item=>!ids.includes(item.review_id));return route.fulfill({json:{deleted:ids.map(review_id=>({review_id}))}});}
    if(path.endsWith('/tracker'))return route.fulfill({json:{items:rows}});
    if(/\/tracker\/external_/.test(path) && route.request().method()==='PUT'){const item=rows.find(item=>path.endsWith(item.review_id));Object.assign(item,body);writes.push(body);return route.fulfill({json:body});}
    if(path.endsWith('/details'))return route.fulfill({json:{documents:[]}});
    return route.fulfill({json:{}});
  });
  return {generated,exports,writes};
}
test('Applied replaces the old board and supports multiple rows, filters, export and bulk actions',async({page})=>{
  const state=await fixtures(page);
  await page.goto('/tracker');
  const table=page.getByRole('table',{name:'Applied jobs'});
  await expect(table.getByRole('row')).toHaveCount(3);
  await expect(page.getByRole('button',{name:'Board',exact:true})).toHaveCount(0);
  await page.getByRole('combobox',{name:'Application status for Business Analyst',exact:true}).selectOption('offer');
  await expect(page.getByRole('combobox',{name:'Application status for Business Analyst',exact:true})).toHaveValue('offer');
  expect(state.writes).toContainEqual({tracker_status:'offer'});
  await page.getByRole('combobox',{name:'Filter application status'}).selectOption('offer');
  await expect(table.getByRole('row')).toHaveCount(2);
  await page.getByRole('combobox',{name:'Filter application status'}).selectOption('all');
  const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Export',exact:true}).click();expect((await downloaded).suggestedFilename()).toBe('Runr-applied-jobs.csv');
  await page.screenshot({path:`test-results/applied-table-${test.info().project.name}.png`,fullPage:true});
  await page.getByRole('button',{name:'Manage list',exact:true}).click();
  await page.getByRole('checkbox',{name:'Select all applications matching the current filters'}).check();
  await expect(page.getByText('2 Selected',{exact:true})).toBeVisible();
  await page.getByRole('combobox',{name:'Change selected application statuses'}).selectOption('rejected');
  await expect(page.getByRole('checkbox',{name:'Select all applications matching the current filters'})).not.toBeChecked();
  await page.getByRole('checkbox',{name:'Select all applications matching the current filters'}).check();
  await page.getByRole('button',{name:'Delete',exact:true}).click();
  await page.getByRole('button',{name:'Cancel',exact:true}).click();
  await expect(table.getByRole('row')).toHaveCount(3);
  await page.getByRole('button',{name:'Delete',exact:true}).click();
  await page.getByRole('button',{name:'Delete applications',exact:true}).click();
  await expect(table.getByRole('row')).toHaveCount(1);
  await page.getByRole('button',{name:'Done',exact:true}).click();
  await expect(page.getByText('Your applied jobs will appear here.')).toBeVisible();
});
test('cover letter generates immediately, rewrites, edits, exports and reopens without another generation',async({page})=>{
  const state=await fixtures(page);
  await page.goto('/jobs/letter-job');
  await page.getByRole('button',{name:/Build cover letter/}).click();
  const drawer=page.getByRole('dialog',{name:'View Your Cover Letter'});
  await expect(drawer).toBeVisible();
  expect(state.generated).toHaveLength(1);expect(state.generated[0]).toMatchObject({asset_id:'owned',revision:7,job_id:'letter-job',question:'',current_text:''});
  await drawer.getByRole('button',{name:'Improve the opening paragraph',exact:true}).click();
  await expect(drawer.getByRole('status')).toContainText('rewritten');
  expect(state.generated[1].current_text).toContain('actual experience');
  await drawer.getByRole('button',{name:'Editor',exact:true}).click();
  const editor=drawer.getByRole('textbox',{name:'Cover letter text',exact:true});
  await editor.fill('Dear Hiring Team,\n\nMy reviewed letter.\n\nExample Candidate');
  await expect(drawer.locator('iframe')).toHaveAttribute('srcdoc',/My reviewed letter/);
  for(const [label,format] of [['Download by PDF','pdf'],['Download by Word (.docx)','docx']]) {
    await drawer.getByRole('button',{name:/Download$/,exact:false}).click();
    const downloaded=page.waitForEvent('download');await drawer.getByRole('menuitem',{name:label,exact:true}).click();expect((await downloaded).suggestedFilename().endsWith(`.${format}`)).toBe(true);
  }
  expect(state.exports.map(item=>item.text)).toEqual(['Dear Hiring Team,\n\nMy reviewed letter.\n\nExample Candidate','Dear Hiring Team,\n\nMy reviewed letter.\n\nExample Candidate']);
  await page.screenshot({path:`test-results/letter-editor-${test.info().project.name}.png`,fullPage:true});
  await drawer.getByRole('button',{name:'Close cover letter'}).click();
  await page.getByRole('button',{name:/View cover letter/}).click();
  await expect(drawer.getByRole('textbox',{name:'Cover letter text',exact:true})).toHaveValue(/My reviewed letter/);
  expect(state.generated).toHaveLength(2);
});
test('setup numbers are centered and Apply records only after explicit confirmation',async({page})=>{
  const state=await fixtures(page);
  await page.goto('/tracker');
  if(test.info().project.name.startsWith('desktop')) {
    await expect(page.locator('.jobs-setup-checklist summary>span')).toHaveCount(3);
    await page.evaluate(() => document.fonts.ready);
    const deltas=await page.locator('.jobs-setup-checklist summary>span').evaluateAll(elements=>elements.map(element=>{const box=element.getBoundingClientRect();const range=document.createRange();range.selectNodeContents(element);const text=range.getBoundingClientRect();return {x:Math.abs(box.x+box.width/2-text.x-text.width/2),y:Math.abs(box.y+box.height/2-text.y-text.height/2)};}));
    expect(deltas).toHaveLength(3);for(const delta of deltas){expect(delta.x).toBeLessThan(1);expect(delta.y).toBeLessThan(2);}
  }
  await page.goto('/jobs/letter-job');
  const popupPromise=page.waitForEvent('popup');
  await page.getByRole('link',{name:'Apply',exact:true}).click();
  const popup=await popupPromise;await popup.close();
  const confirmation=page.getByRole('dialog',{name:'Did you apply?'});
  await expect(confirmation).toBeVisible();expect(state.writes).toHaveLength(0);
  await confirmation.getByRole('button',{name:'Yes, I applied!'}).click();
  await expect(page.getByRole('button',{name:'Already applied',exact:true})).toBeDisabled();
  expect(state.writes).toHaveLength(1);
});

test('saved-letter rewrite actions wait for the owned resume revision',async({page})=>{
  await fixtures(page);
  let pendingEditor;
  await page.route('**/v1/documents/assets/owned/editor',route=>{pendingEditor=route;});
  await page.addInitScript(()=>localStorage.setItem('runr.cover-letter.v1:e2e-user:letter-job',JSON.stringify({assetId:'owned',text:'Saved reviewed letter.'})));
  await page.goto('/jobs/letter-job');
  await page.getByRole('button',{name:/View cover letter/}).click();
  await page.getByRole('button',{name:'AI Rewrite',exact:true}).click();
  const suggestion=page.getByRole('button',{name:'Improve the opening paragraph',exact:true});
  await expect(suggestion).toBeDisabled();
  await expect.poll(()=>Boolean(pendingEditor)).toBe(true);
  await pendingEditor.fulfill({json:{editor:{revision:7,profile:{name:'Example Candidate'}}}});
  await expect(suggestion).toBeEnabled();
});
