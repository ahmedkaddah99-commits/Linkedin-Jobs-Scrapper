// Render the shipped TrackerPage with an isolated session connected to the HTTP test server.
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '../frontend');
const modules = process.env.RUNR_TEST_MODULES || path.join(root,'node_modules');
const {chromium} = require(path.join(modules, 'playwright'));
const esbuild = require(path.join(modules, 'esbuild'));
(async function () {
  const bundle = await esbuild.build({
    stdin:{contents:`import {createRoot} from 'react-dom/client';
      import {MemoryRouter} from 'react-router-dom';
      import TrackerPage from './src/pages/TrackerPage';
      createRoot(document.querySelector('main')).render(<MemoryRouter><TrackerPage/></MemoryRouter>)`,
      loader:'jsx',resolveDir:root},
    bundle:true, nodePaths:[modules], jsx:'automatic',write:false,loader:{'.css':'empty'},
    plugins:[{name:'fixture-session',setup(build){
      build.onResolve({filter:/SessionContext|AccountSetupPanel/}, args=>({path:args.path,namespace:'fixture'}));
      build.onLoad({filter:/.*/,namespace:'fixture'},()=>({contents:`
        export default function Panel(){return null}
        export const useSession=()=>({user:{user_id:'fixture'},isConnected:true,request:async url=>{
          const response=await fetch(url);
          if(!response.ok)throw Error('HTTP '+response.status);
          return response.json();
        }})`}));
    }}]
  });
  const browser=await chromium.launch();
  try {
    const page=await browser.newPage();
    const origin='http://127.0.0.1:'+process.env.RUNR_TEST_PORT;
    await page.route(origin+'/', route=>route.fulfill({contentType:'text/html',body:'<main></main>'}));
    await page.setExtraHTTPHeaders({Authorization:'Bearer '+process.env.RUNR_TEST_TOKEN});
    await page.goto(origin+'/');
    await page.addScriptTag({content:bundle.outputFiles[0].text});
    await page.getByText('Operations Analyst',{exact:true}).first().click({timeout:10000});
    const dialog=page.locator('dialog[open]');
    await dialog.waitFor({timeout:5000});
    const text=await dialog.innerText();
    for(const entry of ['Closed at source','operations role','private','Offer'])
      assert(text.includes(entry),entry);
    assert.equal(await dialog.locator('a').count(),0);
    assert(!text.includes('Later edit'));
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
