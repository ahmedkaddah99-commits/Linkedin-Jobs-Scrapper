// Build from a committed isolated checkout. No credentials or test authentication enter the package.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';

const root=process.cwd(), output=path.resolve(process.argv[2] || '..');
const execute=(command,args,options={})=>execFileSync(command,args,{cwd:root,...options});
if(execute('git',['status','--porcelain','--untracked-files=no'],{encoding:'utf8'}).trim())throw new Error('Commit tracked changes before building production');
const commit=execute('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim();
const apiFiles=['backend/api/routes/__init__.py','backend/api/routes/job_cv_customization.py',
  'backend/api/routes/job_alerts.py','backend/api/routes/job_collections.py','backend/api/routes/job_discovery.py','backend/api/routes/resume_preference.py',
  'backend/application/job_alerts.py','backend/application/job_discovery.py','backend/profiles/job_preparation.py',
  'backend/repositories/document_preferences.py','scripts/deliver_job_alerts.py'];
const dependencyFiles=['backend/profiles/job_cv_customization.py','backend/api/routes/documents.py','backend/domain/job_function_taxonomy.json','backend/domain/job_filter_choices.json','backend/domain/job_filter_countries.json','backend/bootstrap.py'];
const baselineProbe=`import hashlib,json,subprocess
from pathlib import Path
root=Path(subprocess.check_output(['systemctl','show','runr-api-candidate.service','-p','WorkingDirectory','--value'],text=True).strip())
paths=json.loads(${JSON.stringify(JSON.stringify([...apiFiles,...dependencyFiles]))})
receipt=Path('/srv/runr/ops')/root.name/'release.json'
previous=json.loads(receipt.read_text()) if root.name.startswith('jobright-parity-') and receipt.exists() else None
print(json.dumps({'root':str(root),'previous':previous,'hashes':{p:hashlib.sha256((root/p).read_bytes()).hexdigest() if (root/p).exists() else None for p in paths},'normalized_hashes':{p:hashlib.sha256((root/p).read_bytes().replace(b'\\r\\n',b'\\n')).hexdigest() if (root/p).exists() else None for p in paths}}))
`;
const baseline=JSON.parse(execute('ssh',['runr-vps','sudo /opt/runr/.venv/bin/python -'],{input:baselineProbe,encoding:'utf8'}));
const sha=data=>crypto.createHash('sha256').update(data).digest('hex');
if(baseline.previous && (baseline.previous.state!=='verified' || baseline.previous.runtime!==baseline.root || !/^[a-f0-9]{40}$/.test(baseline.previous.commit)))throw new Error('Unverified previous parity release');
if(!baseline.previous)for(const name of apiFiles.slice(2))if(baseline.hashes[name]!==null)throw new Error(`New module already exists in production: ${name}`);
for(const name of [...(baseline.previous ? apiFiles : apiFiles.slice(0,2)),...dependencyFiles]){
  const revision=baseline.previous && apiFiles.includes(name) ? baseline.previous.commit : '2534814ba45322473ec5f09b1978c4c025bb69e0';
  const expected=sha(execute('git',['show',`${revision}:${name}`]).toString('utf8').replaceAll('\r\n','\n'));
  if(expected!==baseline.normalized_hashes[name])throw new Error(`Production dependency differs from reviewed baseline: ${name}`);
}
const html=await(await fetch('https://app.userunr.com/')).text();
const entry=html.match(/<script[^>]*src="([^"]+\.js)"/)[1];
const script=await(await fetch(new URL(entry,'https://app.userunr.com'))).text();
const key=script.match(/pk_(?:live|test)_[A-Za-z0-9_=\-]+/)?.[0];
if(!key)throw new Error('Cannot preserve live public authentication configuration');
const env={...process.env,VITE_CLERK_PUBLISHABLE_KEY:key,VITE_API_BASE_URL:'https://app.userunr.com/v1',
  VITE_E2E_AUTH:'0',VITE_E2E_ADMIN:'0',VITE_PERSONALIZED_JOBS_EXPERIENCE:'1',VITE_PERSONALIZED_JOBS_DATA_MODE:'real',
  VITE_REPLACE_LEGACY_JOBS_NAV:'1',RUNR_RELEASE_COMMIT:commit,RUNR_RELEASE_BRANCH:'feature/jobright-parity-20261201'};
const npmCli=path.join(path.dirname(process.execPath),'node_modules/npm/bin/npm-cli.js');
execute(process.execPath,[npmCli,'--prefix','frontend','run','test:production-build'],{env,stdio:'inherit'});
const stage=fs.mkdtempSync(path.join(os.tmpdir(),'runr-parity-'));
const otherFiles=['deploy/deploy-jobright-parity.py','deploy/verify-jobright-parity.py','deploy/systemd/runr-job-alerts.service','deploy/systemd/runr-job-alerts.timer'];
const files={};
for(const name of [...apiFiles,...otherFiles]){
  const target=path.join(stage,name),data=execute('git',['show',`${commit}:${name}`]);
  fs.mkdirSync(path.dirname(target),{recursive:true});fs.writeFileSync(target,data);files[name]=sha(data);
}
fs.cpSync(path.join(root,'frontend/dist'),path.join(stage,'frontend/dist'),{recursive:true});
function hashTree(folder){for(const entry of fs.readdirSync(folder,{withFileTypes:true})){
  const target=path.join(folder,entry.name);
  if(entry.isDirectory())hashTree(target);else files[path.relative(stage,target).replaceAll('\\','/')]=sha(fs.readFileSync(target));
}}
hashTree(path.join(stage,'frontend/dist'));
const manifest={schema:'runr.jobright-parity.v1',commit,baseline_root:baseline.root,baseline_hashes:baseline.hashes,api_files:apiFiles,files,created_at:new Date().toISOString()};
fs.writeFileSync(path.join(stage,'manifest.json'),JSON.stringify(manifest,null,2));
fs.mkdirSync(output,{recursive:true});
const archive=path.join(output,`runr-jobright-parity-${commit.slice(0,12)}.tar.gz`);
execute('tar',['-czf',archive,'-C',stage,'.']);
const result={archive,sha256:sha(fs.readFileSync(archive)),commit,stage};
fs.writeFileSync(path.join(output,'deployment-package.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify(result));
