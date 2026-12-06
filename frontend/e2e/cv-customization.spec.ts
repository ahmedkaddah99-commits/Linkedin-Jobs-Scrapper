import { test, expect } from 'playwright/test';

const job={canonical_job_id:'cv-job',title:'Analyst, Strategy and Transformation',company:'FTI Consulting',current_version_id:'v1',description_intelligence:{state:'available',prompt_version:'runr_description_nemo_v3'},runr_summary:{overview:'Develop business strategies.',required_qualifications:['Strategy consulting, SQL and financial analysis.']}};
const baseline={name:'Journey Candidate',email:'candidate@example.com',headline:'Technology Transformation and Strategy Consultant',summary:'Business transformation specialist with experience in IT strategy, AI adoption and process optimization.',skills:['SQL','Project Management'],experience:[{title:'Technology Transformation and Strategy Consultant',company:'Example Technology',period:'2020 - 2024',bullets:['Responsible for various reports','Built an automated reporting tool for the operations team.']},{title:'Business Analyst',company:'Example Group',period:'2018 - 2020',bullets:['Designed process improvements across operational teams.']}],projects:[],education:[],languages:['English'],custom:[],order:['summary','experience','skills','languages']};
const issue={id:'weak-contribution',anchor:{section:'experience',entry:0,bullet:0,field:null},text:baseline.experience[0].bullets[0],title:'Lead with your contribution',reason:'State your action instead of listing a general duty.',severity:'urgent',category:'Impact'};
const requirements={title:job.title,company:job.company,years:1,industries:['Consulting'],roleTerms:['Analyst'],priorities:['SQL'],keywords:[{label:'SQL',category:'Functional Skills',source:'SQL skills'},{label:'Financial analysis',category:'Functional Skills',source:'Financial analysis'},{label:'Excel',category:'Tools',source:'Excel'},{label:'Communication',category:'Soft Skills',source:'Communication'}]};

async function fixtures(page){
  let profile=structuredClone(baseline),revision=2;
  const versions:any[]=[],generated:any[]=[],exports:any[]=[];
  await page.route('**/v1/**',route=>{const p=new URL(route.request().url()).pathname;return route.fulfill({json:p.endsWith('/personalized-jobs/cv-job')?job:{}});});
  await page.route('**/v1/documents?*',route=>route.fulfill({json:{documents:[{asset_id:'mine',filename:'Primary CV.docx',asset_kind:'workspace_cv',status:'ready'}]}}));
  await page.route('**/v1/resume-preference',route=>route.fulfill({json:{asset_id:'mine'}}));
  await page.route('**/v1/documents/assets/mine/editor',route=>{
    if(route.request().method()==='PUT'){const b=route.request().postDataJSON();expect(b.base_revision).toBe(revision);profile={...profile,...b.profile};revision++;}
    return route.fulfill({json:{document:{asset_id:'mine',display_name:'Primary CV'},editor:{revision,profile}}});
  });
  await page.route('**/v1/cv-customization/*',route=>{
    const action=new URL(route.request().url()).pathname.split('/').at(-1),body=route.request().postDataJSON();
    if(action==='analyze')return route.fulfill({json:{requirements}});
    if(action==='versions')return route.fulfill({json:{versions}});
    if(action==='quality' || action==='quality-ai'){const unresolved=body.cv.experience[0].bullets[0]===issue.text;return route.fulfill({json:{quality:{grade:unresolved?'B':'A',counts:{urgent:unresolved?1:0,critical:0,optional:0},issues:unresolved?[issue]:[],analyzed_at:new Date().toISOString()}}});}
    if(action==='repair')return route.fulfill({json:{suggestion:{before:issue.text,after:'Delivered SQL reports for the operations team.',explanation:'Lead with the action.'}}});
    if(action==='generate'){generated.push(body);return route.fulfill({json:{draft:{...(body.working_cv || profile),summary:body.options.instruction?'SQL analyst delivering strategy insights.':'SQL analyst supporting strategy and transformation.',skills:['SQL','Financial analysis','Excel','Communication']},requirements}});}
    if(action==='save'){versions.push({asset_id:'saved-version',cv:body.cv,style:body.style,source_revision:revision,saved_at:new Date().toISOString()});return route.fulfill({json:{asset_id:'saved-version',saved_at:versions.at(-1).saved_at}});}
    if(action==='export'){exports.push(body);return route.fulfill({json:{data_base64:Buffer.from(body.format==='pdf'?'%PDF-1.7\nJourney Candidate':'PK\u0003\u0004Fixture').toString('base64'),mime_type:body.format==='pdf'?'application/pdf':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',filename:`Journey-Candidate.${body.format}`}});}
    return route.fulfill({json:{}});
  });
  return {versions,generated,exports};
}
async function shot(page,name){await page.screenshot({path:`test-results/reconstruction-${name}-${test.info().project.name}.png`});}

test('score help stays above the drawer, inside the viewport, and Escape preserves the resume',async({page})=>{
  await fixtures(page);await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  const help=drawer.getByRole('button',{name:'CV alignment help'});
  await help.hover();
  const tip=page.getByRole('tooltip');
  await expect(tip).toBeVisible();
  expect(await tip.evaluate(node=>node.matches(':popover-open'))).toBe(true);
  const bounds=await tip.boundingBox(),viewport=page.viewportSize()!;
  expect(bounds!.x).toBeGreaterThanOrEqual(8);
  expect(bounds!.x+bounds!.width).toBeLessThanOrEqual(viewport.width-7);
  expect(bounds!.y+bounds!.height).toBeLessThanOrEqual(viewport.height-7);
  expect(await tip.evaluate(node=>{const r=node.getBoundingClientRect();return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===node;})).toBe(true);
  const geometry=await help.evaluate(node=>{const r=node.getBoundingClientRect(),s=node.querySelector('svg')!.getBoundingClientRect();return {x:r.x+r.width/2-s.x-s.width/2,y:r.y+r.height/2-s.y-s.height/2};});
  expect(Math.abs(geometry.x)).toBeLessThan(.6);expect(Math.abs(geometry.y)).toBeLessThan(.6);
  await page.keyboard.press('Escape');await expect(tip).toHaveCount(0);await expect(drawer).toBeVisible();
  await help.focus();await expect(tip).toBeVisible();
  await drawer.getByRole('heading',{name:/Your Resume is a/}).click();await expect(tip).toHaveCount(0);
});

test('all generated additions are highlighted and unchanged skills are not',async({page})=>{
  await fixtures(page);await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  const preview=drawer.getByTitle('Final CV export preview');
  for(const name of ['Professional summary','skills 2','skills 3','skills 4'])await expect(preview.getByRole('button',{name:`Edit ${name}`,exact:true})).toHaveClass(/is-changed/);
  for(const name of ['skills 1','Full name','experience 1 title'])await expect(preview.getByRole('button',{name:`Edit ${name}`,exact:true})).not.toHaveClass(/is-changed/);
  await drawer.getByText('Review changes',{exact:true}).click();
  const addition=drawer.locator('.cv-individual-changes article').filter({has:page.locator('ins',{hasText:/^Excel$/})});
  await expect(addition.locator('del')).toHaveText('Not provided');
  await addition.getByRole('button',{name:'Reject this change'}).click();
  await expect(preview.locator('[data-preview-anchor^="skills."]').filter({hasText:/^Excel$/})).toHaveCount(0);
  await expect(preview.getByRole('button',{name:'Edit skills 1',exact:true})).toHaveText('SQL');
});
test.beforeEach(async({page})=>{if(test.info().project.name.startsWith('desktop'))await page.setViewportSize({width:1920,height:956});});

test('reference tailoring journey: compact selection, rewrite, edit, export and account restore',async({page})=>{
  const state=await fixtures(page);
  await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await expect(drawer.getByRole('combobox',{name:'Select resume'})).toHaveValue('mine');
  await expect(drawer.getByRole('heading',{name:/Your Resume is a/})).toBeVisible();
  await expect(drawer.getByText('Try working sample')).toHaveCount(0);
  await expect(drawer.getByText('CV quality & fixes')).toHaveCount(0);
  await expect(drawer.locator('.cv-source-bar,.cv-version-bar')).toHaveCount(0);
  for(const control of await drawer.locator('.cv-close,.cv-status,.cv-help>button').all()) {
    const box=await control.boundingBox(),icon=await control.locator('svg').boundingBox();
    expect(box).toBeTruthy();expect(icon).toBeTruthy();
    expect(Math.abs(box!.x+box!.width/2-icon!.x-icon!.width/2)).toBeLessThan(0.6);
    expect(Math.abs(box!.y+box!.height/2-icon!.y-icon!.height/2)).toBeLessThan(0.6);
  }
  if(test.info().project.name.startsWith('desktop')) {
    const bounds = await drawer.boundingBox();
    expect(bounds?.width).toBe(1206);
    expect(bounds?.x).toBe(714);
    await expect(drawer.locator('.cv-drawer-header h2')).toHaveCSS('font-size','18px');
    await expect(drawer.locator('.cv-drawer-header')).toHaveCSS('min-height','64px');
    await expect(drawer.locator('.cv-drawer-footer')).toHaveCSS('min-height','80px');
  }
  await shot(page,'comparison');
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await expect(drawer.getByRole('checkbox',{name:'Skills',exact:true})).toBeDisabled();
  await expect(drawer.getByRole('radio',{name:/Full Edit/})).toBeChecked();
  await drawer.getByRole('button',{name:'Select all',exact:true}).click();
  await expect(drawer.getByRole('checkbox',{name:'Financial analysis',exact:true})).toBeChecked();
  await expect(drawer.getByRole('checkbox',{name:'Excel',exact:true})).toBeEnabled();
  await drawer.getByRole('textbox',{name:'Add Tools keywords'}).fill('Power BI');
  await drawer.getByRole('button',{name:'Add Tools keyword',exact:true}).click();
  await shot(page,'alignment');
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  await expect(drawer.getByRole('button',{name:'AI Rewrite',exact:true})).toBeVisible();
  expect(state.generated[0].options.keywords).toContain('Power BI');
  await expect(drawer.getByTitle('Final CV export preview')).toBeVisible();
  await shot(page,'review');
  await drawer.getByRole('button',{name:'Shorten my summary to remove filler words ↑'}).click();
  await expect(drawer.getByText('Your resume has been updated.')).toBeVisible();
  expect(state.generated.at(-1).options.instruction).toContain('Shorten my summary');
  expect(state.generated.at(-1).options.sections).toEqual(['summary']);
  await drawer.getByRole('button',{name:'Editor',exact:true}).click();
  await drawer.locator('.cv-side-editor').getByRole('textbox',{name:'Professional summary',exact:true}).fill('Edited summary for this role.');
  await drawer.getByRole('switch').check();
  await expect(drawer.locator('.cv-document-preview').getByRole('textbox',{name:'Professional summary',exact:true})).toHaveText('Edited summary for this role.');
  await drawer.getByRole('textbox',{name:'Full name',exact:true}).fill('Edited Candidate');
  await drawer.locator('.cv-document-preview').getByRole('textbox',{name:'Headline',exact:true}).click();
  await shot(page,'editor');
  await drawer.getByRole('button',{name:'Style',exact:true}).click();
  await drawer.getByLabel('Typography').selectOption('serif');
  const download=page.waitForEvent('download');
  await drawer.getByRole('button',{name:'↓ Download Resume',exact:true}).click();
  expect((await download).suggestedFilename()).toBe('Journey-Candidate.pdf');
  expect(state.versions.at(-1).cv.name).toBe('Edited Candidate');
  expect(state.exports.at(-1).style.font).toBe('serif');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
  await page.evaluate(()=>localStorage.clear());await page.reload();
  await drawer.getByRole('button',{name:/Custom Mode/}).click();
  await drawer.getByRole('combobox',{name:'Saved tailored versions'}).selectOption('saved-version');
  await expect(drawer.getByTitle('Final CV export preview')).toBeVisible();
  await drawer.getByRole('switch').check();
  await expect(drawer.getByRole('textbox',{name:'Full name',exact:true})).toHaveText('Edited Candidate');
  await shot(page,'restored');
});

test('default CV prefers an upload and valid unchanged results continue to review',async({page})=>{
  await fixtures(page);
  await page.route('**/v1/documents?*',route=>route.fulfill({json:{documents:[
    {asset_id:'tailored_newest',asset_kind:'workspace_cv',display_name:'Previous tailored CV',status:'ready',is_generated:true},
    {asset_id:'mine',asset_kind:'workspace_cv',filename:'Uploaded baseline.docx',status:'ready',is_generated:false}
  ]}}));
  await page.route('**/v1/resume-preference',route=>route.fulfill({json:{asset_id:''}}));
  await page.route('**/v1/cv-customization/generate',route=>route.fulfill({json:{draft:baseline,changes:[],outcome:'unchanged',notice:'The AI returned no further changes. You can edit or download this version.',requirements}}));
  await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await expect(drawer.getByRole('combobox',{name:'Select resume'})).toHaveValue('mine');
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  await expect(drawer.locator('.cv-generation-notice')).toContainText('no further changes');
  await expect(drawer.getByRole('alert')).toHaveCount(0);
  await expect(drawer.getByRole('button',{name:'↓ Download Resume'})).toBeEnabled();
  await expect(drawer.getByRole('heading',{name:'See What’s Changed'})).toHaveCount(0);
  await page.reload();
  await expect(drawer.locator('.cv-generation-notice')).toContainText('no further changes');
});

test('failed AI edit preserves the draft and retries the same scoped instruction',async({page})=>{
  const state=await fixtures(page);await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  await expect(drawer.getByRole('button',{name:'AI Rewrite',exact:true})).toBeVisible();
  let failed=false;
  await page.route('**/v1/cv-customization/generate',async route=>{
    if(!failed){failed=true;return route.fulfill({status:503,json:{error:{message:'Please retry this edit.'}}});}
    return route.fallback();
  });
  await drawer.getByRole('button',{name:'Shorten my summary to remove filler words ↑'}).click();
  await expect(drawer.getByRole('alert')).toContainText('Please retry');
  await expect(drawer.getByRole('button',{name:'Edit Professional summary',exact:true})).toHaveText('SQL analyst supporting strategy and transformation.');
  await drawer.getByRole('button',{name:'Retry',exact:true}).click();
  await expect(drawer.getByText('Your resume has been updated.')).toBeVisible();
  expect(state.generated.at(-1).options.sections).toEqual(['summary']);
  expect(state.generated.at(-1).options.instruction).toBe('Shorten my summary to remove filler words');
});

test('resume editor: section FIX drawer, proposed revision, submit, undo and save',async({page})=>{
  await fixtures(page);await page.goto('/documents/assets/mine/edit?review=1&job=cv-job');
  await expect(page.getByRole('button',{name:'FIX',exact:true})).toBeVisible();
  await shot(page,'resume');
  await page.getByRole('button',{name:'View Full Report ›',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Resume Analysis Report'})).toBeVisible();
  await shot(page,'report');
  await page.getByRole('button',{name:'Begin Improvements Now'}).click();
  await page.getByRole('button',{name:'FIX',exact:true}).click();
  const fix=page.getByRole('dialog',{name:'Review CV repair'});
  await expect(fix.getByRole('textbox',{name:'Proposed wording'})).toHaveValue('Delivered SQL reports for the operations team.');
  await shot(page,'fix');
  await fix.getByRole('button',{name:'Submit New Version'}).click();
  await expect(fix).toHaveCount(0);
  await expect(page.getByRole('textbox',{name:'experience 1 bullet 1',exact:true})).toHaveText('Delivered SQL reports for the operations team.');
  await page.getByRole('button',{name:'Undo',exact:true}).click();
  await expect(page.getByRole('textbox',{name:'experience 1 bullet 1',exact:true})).toHaveText(issue.text);
  await page.getByRole('textbox',{name:'experience 1 bullet 1',exact:true}).fill('Delivered SQL reports for the operations team.');
  await page.getByRole('textbox',{name:'Full name',exact:true}).click();
  await page.getByRole('button',{name:'Save changes'}).click();
  await expect(page.getByRole('button',{name:'Saved',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Continue to job',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Generate Your Custom Resume'})).toBeVisible();
  await expect(page.getByRole('combobox',{name:'Select resume'})).toHaveValue('mine');
});

test('section and line editor synchronizes selection, undo, reorder, heading names and saved versions',async({page})=>{
  const state=await fixtures(page);
  if(test.info().project.name.startsWith('desktop'))await page.setViewportSize({width:1912,height:956});
  await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  await drawer.getByRole('button',{name:'Editor',exact:true}).click();
  const editor=drawer.locator('.cv-card-editor'),paper=drawer.locator('.cv-document-preview');
  await expect(editor.getByRole('combobox')).toHaveCount(0);
  await expect(editor.getByRole('textbox',{name:'Professional summary',exact:true})).toBeVisible();
  await editor.getByRole('button',{name:'Rename Professional summary section',exact:true}).click();
  const heading=editor.getByRole('textbox',{name:'Rename Professional summary section',exact:true});
  await heading.fill('Profile');await heading.press('Enter');
  await expect(paper.getByRole('button',{name:'Profile',exact:true})).toBeVisible();
  await paper.getByRole('button',{name:'Edit experience 1 bullet 2',exact:true}).click();
  const bullet=editor.getByRole('textbox',{name:'experience 1 bullet 2',exact:true});
  await expect(bullet).toBeFocused();
  await expect(paper.locator('[data-preview-anchor="experience.0.bullets.1"]')).toHaveClass(/is-active/);
  await bullet.fill('Built SQL reporting for the operations team.');
  await expect(paper.getByText('Built SQL reporting for the operations team.',{exact:true})).toBeVisible();
  await drawer.getByRole('button',{name:'Undo edit',exact:true}).click();
  await expect(bullet).toHaveText(baseline.experience[0].bullets[1]);
  await bullet.fill('Built SQL reporting for the operations team.');
  await bullet.press('Control+a');
  await expect(drawer.getByRole('button',{name:'Bold selected text'})).toBeVisible();
  await shot(page,'selected-line-bold');
  await drawer.getByRole('button',{name:'Bold selected text'}).click();
  await expect(bullet.locator('strong,b')).toHaveText('Built SQL reporting for the operations team.');
  await editor.getByRole('button',{name:'Reorder experience 1 bullet 2',exact:true}).click();
  await editor.getByRole('button',{name:'Move up',exact:true}).click();
  await expect(editor.getByRole('textbox',{name:'experience 1 bullet 1',exact:true})).toHaveText('Built SQL reporting for the operations team.');
  await editor.getByRole('textbox',{name:'Professional experience 1 Location',exact:true}).fill('Munich');
  await editor.getByRole('textbox',{name:'Professional experience 1 start date',exact:true}).fill('Jan 2020');
  await editor.getByRole('textbox',{name:'Professional experience 1 end date',exact:true}).fill('Dec 2024');
  await shot(page,'section-line-editor');
  await drawer.getByRole('switch').check();
  const inlineBullet=paper.getByRole('textbox',{name:'experience 1 bullet 1',exact:true});
  await inlineBullet.fill('Created SQL reporting for the operations team.');
  await inlineBullet.press('Control+a');
  if(await page.evaluate(()=>document.queryCommandState('bold')))await inlineBullet.press('Control+b');
  await inlineBullet.press('Control+b');
  await expect.poll(()=>page.evaluate(()=>document.queryCommandState('bold'))).toBe(true);
  await expect(editor.getByRole('textbox',{name:'experience 1 bullet 1',exact:true})).toHaveText('Created SQL reporting for the operations team.');
  await shot(page,'inline-line-editor');
  await drawer.getByRole('switch').uncheck();
  const download=page.waitForEvent('download');await drawer.getByRole('button',{name:'↓ Download Resume',exact:true}).click();await download;
  const saved=state.versions.at(-1).cv;
  expect(saved.section_titles.summary).toBe('Profile');expect(saved.experience[0].location).toBe('Munich');expect(saved.experience[0].period).toBe('Jan 2020 - Dec 2024');
  expect(saved.text_formats['experience.0.bullets.0'].text).toBe('Created SQL reporting for the operations team.');
  await editor.getByRole('button',{name:'Delete Professional experience section',exact:true}).click();
  await editor.getByRole('button',{name:'Cancel',exact:true}).click();
  await expect(paper.getByRole('button',{name:'Professional experience',exact:true})).toBeVisible();
  await drawer.getByRole('button',{name:'AI Rewrite',exact:true}).click();
  await expect(paper.locator('[data-preview-anchor="summary"]')).toHaveClass(/is-changed/);
  await shot(page,'changed-text-preview');
  await page.keyboard.press('Escape');await page.reload();
  await drawer.getByRole('button',{name:'Editor',exact:true}).click();
  await expect(paper.getByRole('button',{name:'Profile',exact:true})).toBeVisible();
  await expect(paper.getByRole('button',{name:'Edit experience 1 bullet 1',exact:true})).toHaveText('Created SQL reporting for the operations team.');
  await expect(paper.getByRole('button',{name:'Edit experience 1 bullet 1',exact:true}).locator('strong')).toHaveText('Created SQL reporting for the operations team.');
});

test('native section dragging carries the whole card and drops through nested fields',async({page})=>{
  test.skip(test.info().project.name.startsWith('mobile'),'Desktop native mouse drag; mobile ordering is covered by the line editor journey.');
  await fixtures(page);await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  await drawer.getByRole('button',{name:'Editor',exact:true}).click();
  const editor=drawer.locator('.cv-card-editor');
  await editor.getByRole('button',{name:'Expand Professional experience',exact:true}).click();
  await editor.getByRole('button',{name:'Expand experience 1',exact:true}).click();
  await page.evaluate(()=>{
    const original=DataTransfer.prototype.setDragImage;
    (window as any).__dragImages=[];
    DataTransfer.prototype.setDragImage=function(element,x,y){
      const box=element.getBoundingClientRect();
      (window as any).__dragImages.push({tag:element.tagName,section:element.getAttribute('data-editor-section'),width:box.width,height:box.height,text:element.textContent});
      return original.call(this,element,x,y);
    };
  });
  await editor.getByRole('button',{name:'Reorder Professional summary section',exact:true}).dragTo(editor.getByRole('textbox',{name:'Professional experience 1 Organization',exact:true}));
  await expect(editor.locator('[data-editor-section]').first()).toHaveAttribute('data-editor-section','experience');
  await expect(drawer.locator('.cv-preview-section').first().getByRole('button',{name:'Professional experience',exact:true})).toBeVisible();
  const images=await page.evaluate(()=>(window as any).__dragImages);
  expect(images[0].tag).toBe('SECTION');expect(images[0].section).toBe('summary');
  expect(images[0].width).toBeGreaterThan(300);expect(images[0].height).toBeGreaterThan(50);
  expect(images[0].text).toContain('SQL analyst supporting strategy and transformation.');
  await expect(editor.locator('[data-drag-source],[data-drop-side]')).toHaveCount(0);
  const date=editor.getByRole('textbox',{name:'Professional experience 1 start date',exact:true});
  const originalDate=await date.inputValue();
  await editor.getByRole('button',{name:'Reorder experience 1 bullet 1',exact:true}).dragTo(date);
  await expect(date).toHaveValue(originalDate);
  await expect(editor.locator('[data-drag-source],[data-drop-side]')).toHaveCount(0);
  await shot(page,'whole-section-drag');
});

test('uploaded resume continues through extraction review into the same selected job',async({page})=>{
  await fixtures(page);let uploaded=false;
  await page.route('**/v1/documents?*',route=>route.fulfill({json:{documents:uploaded?[{asset_id:'mine',asset_kind:'workspace_cv',filename:'Uploaded CV.docx'}]:[]}}));
  await page.route('**/v1/documents/upload?*',route=>{uploaded=true;return route.fulfill({json:{asset:{asset_id:'mine'},status:'queued',status_url:'/cv-upload/upload-job'}});});
  await page.route('**/v1/cv-upload/upload-job',route=>route.fulfill({json:{status:'ready',asset_id:'mine'}}));
  await page.goto('/documents?job=cv-job');
  const chooser=page.waitForEvent('filechooser');await page.getByRole('button',{name:/Upload resume/}).click();
  await(await chooser).setFiles({name:'Uploaded CV.docx',mimeType:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',buffer:Buffer.from('Fixture upload; server parsing is mocked.')});
  await expect(page).toHaveURL(/documents\/assets\/mine\/edit\?review=1&job=cv-job/);
  await expect(page.getByRole('region',{name:'CV quality report'})).toBeVisible();
  await page.getByRole('button',{name:'Continue to job',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'Generate Your Custom Resume'}).getByRole('combobox',{name:'Select resume'})).toHaveValue('mine');
});

test('saved tailoring preserves its requirement snapshot without another AI analysis',async({page})=>{
  await fixtures(page);await page.goto('/jobs/cv-job?prepare=1');
  const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await drawer.getByRole('button',{name:'Improve My Resume for This Job'}).click();
  await drawer.getByRole('button',{name:'Generate My New Resume'}).click();
  const score=await drawer.locator('.cv-review-result p strong').innerText();
  let analyses=0;await page.route('**/v1/cv-customization/analyze',route=>{analyses++;return route.fulfill({status:503,json:{error:{message:'Analysis unavailable'}}});});
  await page.reload();await expect(drawer.locator('.cv-review-result p strong')).toHaveText(score);
  await expect(drawer.getByRole('alert')).toHaveCount(0);expect(analyses).toBe(0);
});

test('failed analysis does not display a fallback score',async({page})=>{
  await fixtures(page);await page.route('**/v1/cv-customization/analyze',route=>route.fulfill({status:503,json:{error:{message:'Analysis unavailable'}}}));
  await page.goto('/jobs/cv-job?prepare=1');const drawer=page.getByRole('dialog',{name:'Generate Your Custom Resume'});
  await expect(drawer.getByRole('heading',{name:'Assessment unavailable'})).toBeVisible();
  await expect(drawer.locator('.cv-match-gauge')).toHaveCount(0);
  await expect(drawer.getByRole('button',{name:'Improve My Resume for This Job'})).toHaveCount(0);
});
