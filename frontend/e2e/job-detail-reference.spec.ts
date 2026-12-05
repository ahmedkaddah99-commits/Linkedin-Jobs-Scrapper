import { test, expect } from 'playwright/test';
const job={canonical_job_id:'detail-reference',title:'Consultant - Americas',company:'Simon-Kucher',company_id:'simon',location:'San Francisco, CA; New York, NY',employment_type:'full_time',work_arrangement:'onsite',required_experience_years:0,experience_years_verified:true,company_profile:{fields:{description:{state:'known',value:'Global management consulting firm.'}}},description_intelligence:{state:'available',prompt_version:'runr_description_nemo_v3'},runr_summary:{overview:'Support client engagements through data analysis and strategy development.',responsibilities:['Analyze pricing and sales strategies.'],required_qualifications:['Strong analytical and problem solving skills.']},canonical_url:'https://example.com/job',application_url:'https://example.com/apply'};
test('detail layout, tabs, sharing, shimmer and tools retain working actions',async({page})=>{
 if(test.info().project.name.startsWith('desktop'))await page.setViewportSize({width:1920,height:956});
 await page.emulateMedia({reducedMotion:'no-preference'});
 await page.route('**/v1/**',r=>r.fulfill({json:new URL(r.request().url()).pathname.endsWith('/detail-reference')?job:{}}));
 await page.context().grantPermissions(['clipboard-read','clipboard-write']);
 await page.goto('/jobs/detail-reference');
 await expect(page.getByRole('heading',{name:job.title,exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'Job search filters'})).toHaveCount(0);
 const tools=page.getByRole('complementary',{name:'AI Tools'}),resume=tools.getByRole('button',{name:/Customize Your Resume/});
 await expect(tools.locator(".cv-tool-copy")).toHaveText(["Customize Your ResumeMaximize your interview chances","Build Cover LetterMake your application stand out","Analyze How Well You FitUnderstand your strength & weakness"]);
 await expect(resume).toHaveCSS('animation-duration','2s');await expect(resume).toHaveCSS('animation-timing-function','linear');
 if(test.info().project.name.startsWith('desktop')) {await expect(resume).toHaveCSS('height','84px');const article=await page.locator('.jobs-reading').boundingBox(),panel=await page.locator('.jobs-detail-panel').boundingBox();expect(article!.width).toBeGreaterThan(panel!.width-40);}
 await page.screenshot({path:`test-results/job-detail-overview-${test.info().project.name}.png`,fullPage:true});
 await page.getByRole('navigation',{name:'Job details'}).getByRole('button',{name:'Company',exact:true}).click();
 await expect(page.locator('.jobs-reading__company')).toBeInViewport();
 await page.getByRole('navigation',{name:'Job details'}).getByRole('button',{name:'Overview',exact:true}).click();
 await expect(page.getByRole('heading',{name:job.title,exact:true})).toBeInViewport();
 const skill=page.locator('.cv-job-qualifications .cv-chips button').first();if(await skill.count()){await skill.click();await expect(skill).toHaveAttribute('aria-pressed','true');await skill.click();await expect(skill).toHaveAttribute('aria-pressed','false');}
 const reader=page.locator('.jobs-detail-scroll');expect(await reader.evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
 await page.getByRole('button',{name:'Share',exact:true}).click();await expect(page.getByRole('status')).toContainText('Link copied to clipboard.');
 await page.getByRole('button',{name:'Report Issue',exact:true}).click();await expect(page.getByRole('dialog',{name:'Tell us a little more'})).toBeVisible();await page.getByRole('button',{name:'Cancel',exact:true}).click();
 await page.getByRole('button',{name:'Report Issue',exact:true}).click();await page.getByRole('radio',{name:'The posting date is incorrect',exact:true}).check();const report=page.waitForRequest(r=>r.url().endsWith('/report'));await page.getByRole('button',{name:'Submit',exact:true}).click();expect((await report).postDataJSON().reason_code).toBe('incorrect_posting_date');
 await resume.click();await expect(page.getByRole('dialog',{name:'Generate Your Custom Resume'})).toBeVisible();await expect(resume).not.toHaveClass(/cv-tool-glow/);
 await page.screenshot({path:`test-results/job-detail-${test.info().project.name}.png`,fullPage:true});
});
