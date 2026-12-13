// Isolated UI proof. Never use a real session or contact external services.
const path = require("node:path");
const assert = require("node:assert/strict");
const root = path.resolve(__dirname, "../frontend");
const modules = process.env.RUNR_TEST_MODULES || path.join(root, "node_modules");
const { chromium } = require(path.join(modules, "playwright"));
const esbuild = require(path.join(modules, "esbuild"));
(async () => {
  const bundle = await esbuild.build({
    stdin: { contents: `import { createRoot } from "react-dom/client";
      import { MemoryRouter, useLocation } from "react-router-dom";
      import JobsWorkspace from "./src/components/personalized/JobsWorkspace";
      function Shell() { const id = useLocation().pathname.split("/")[2]; return <JobsWorkspace initialJobId={id}/>; }
      createRoot(document.querySelector("main")).render(<MemoryRouter initialEntries={["/jobs"]}><Shell/></MemoryRouter>)`,
      loader: "jsx", resolveDir: root },
    bundle: true, nodePaths: [modules], jsx: "automatic", write: false,
    banner: {js:"const emptyGlob=()=>({});"}, define: { "import.meta.glob": "emptyGlob", "import.meta.env": "{}" }, loader: { ".css": "empty", ".svg": "dataurl" },
    plugins: [{ name: "session", setup(build) {
      build.onResolve({filter: /SessionContext|AccountSetupPanel/}, args => ({path: args.path, namespace: "fixture"}));
      build.onLoad({filter: /.*/, namespace: "fixture"}, () => ({contents: `
        export default function Panel(){return null}
        const request=async url=>{
          const job={canonical_job_id:"fixture",title:"Business Development Analyst",company:"Employer",location:"Berlin"};
          if(url.startsWith("/personalized-jobs?")) {
            if(new URL(url,location.href).searchParams.get("browse_all")!=="true")throw Error("browse flag missing");
            return {jobs:[job],total:1};
          }
          if(url==="/personalized-jobs/fixture")return {...job,description_intelligence:{state:"pending"},
            original_posting:{description_text:"Read the original duties here. <img src=x onerror=alert(1)>"}};
          return {};
        };
        export const useSession=()=>({user:{user_id:"fixture"},isConnected:true,request});`}));
    }}]
  });
  const browser = await chromium.launch();
  try {
    for (const width of [1280,390]) {
      const page = await browser.newPage({viewport:{width,height:820}});
      page.setDefaultTimeout(7500);
      page.on("pageerror", e => console.error(e.message));
      await page.route("**/*",route => route.request().isNavigationRequest()
        ? route.fulfill({ contentType:"text/html",body:"<main></main>" }) : route.abort());
      await page.goto("http://127.0.0.1/jobs");
      await page.addScriptTag({content:bundle.outputFiles[0].text});
      await page.getByText("Some jobs have no AI summary", {exact:false}).waitFor();
      await page.getByRole("button",{name:"Browse all jobs"}).click();
      await page.getByText("Business Development Analyst",{exact:true}).first().click();
      const original=page.locator("#job-overview");
      await original.waitFor();
      assert((await original.innerText()).includes("Read the original duties here."));
      assert.equal(await original.locator("img").count(),0);
      console.log(width,"browse, detail and escaped employer text passed");
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1});
