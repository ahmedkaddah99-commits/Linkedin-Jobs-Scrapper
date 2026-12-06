import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';

const root = process.cwd();
const run = (exe, args, options = {}) => execFileSync(exe, args, { cwd: root, ...options });
const sha = data => crypto.createHash('sha256').update(data).digest('hex');
if (run('git', ['status', '--porcelain', '--untracked-files=no'], { encoding: 'utf8' }).trim()) throw Error('Commit the reviewed changes before packaging');
const commit = run('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
const probe = `import json,subprocess,hashlib,re
from pathlib import Path
units={'runr-api-candidate.service':['backend/api/routes/documents.py','backend/api/server.py','backend/storage/s3.py'],'runr-worker-candidate.service':['backend/storage/s3.py']}
result={}
for unit,files in units.items():
 root=Path(subprocess.check_output(['systemctl','show',unit,'-p','WorkingDirectory','--value'],text=True).strip())
 result[unit]={'root':str(root),'files':{name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in files}}
config=Path('/etc/nginx/sites-available/runr-public').read_text()
print(json.dumps({'baselines':result,'frontend':re.search(r'^\\s*root\\s+([^;]+);',config,re.M).group(1)}))
`;
const baseline = JSON.parse(run('ssh', ['-o', 'BatchMode=yes', 'runr-vps', 'sudo /opt/runr/.venv/bin/python -'], { input: probe, encoding: 'utf8' }));
// The API is already on the portable-header fix; the worker is intentionally
// upgraded only to that same storage module. No full worker branch is replaced.
const runtimeS3 = baseline.baselines['runr-api-candidate.service'].files['backend/storage/s3.py'];
if (runtimeS3 !== sha(run('git', ['show', `${commit}:backend/storage/s3.py`]))) throw Error('API storage differs from reviewed source');
const html = await (await fetch('https://app.userunr.com/')).text();
const entry = html.match(/<script[^>]*src="([^"]+\.js)"/)[1];
const js = await (await fetch(new URL(entry, 'https://app.userunr.com'))).text();
const publicKey = js.match(/pk_(?:live|test)_[A-Za-z0-9_=\-]+/)?.[0];
if (!publicKey) throw Error('Missing live public authentication configuration');
const env = { ...process.env, VITE_CLERK_PUBLISHABLE_KEY: publicKey, VITE_API_BASE_URL: 'https://app.userunr.com/v1',
  VITE_E2E_AUTH: '0', VITE_E2E_ADMIN: '0', VITE_PERSONALIZED_JOBS_EXPERIENCE: '1', VITE_PERSONALIZED_JOBS_DATA_MODE: 'real',
  VITE_REPLACE_LEGACY_JOBS_NAV: '1', RUNR_RELEASE_COMMIT: commit, RUNR_RELEASE_BRANCH: 'fix/cv-upload-parity-20261206' };
const npmCli = path.join(path.dirname(process.execPath), 'node_modules/npm/bin/npm-cli.js');
run(process.execPath, [npmCli, '--prefix', 'frontend', 'run', 'test:production-build'], { env, stdio: 'inherit' });
const stage = fs.mkdtempSync(path.join(os.tmpdir(), 'resume-upload-package-'));
for (const name of ['backend/api/routes/documents.py', 'backend/api/server.py', 'backend/storage/s3.py', 'deploy/deploy-resume-upload.py']) {
  const target = path.join(stage, name); fs.mkdirSync(path.dirname(target), { recursive: true }); fs.writeFileSync(target, run('git', ['show', `${commit}:${name}`]));
}
fs.cpSync('frontend/dist', path.join(stage, 'frontend/dist'), { recursive: true });
const files = {};
function tree(dir) { for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
  const target = path.join(dir, entry.name);
  if (entry.isDirectory()) tree(target); else files[path.relative(stage, target).replaceAll('\\', '/')] = sha(fs.readFileSync(target));
} }
tree(stage);
fs.writeFileSync(path.join(stage, 'manifest.json'), JSON.stringify({ commit, baselines: baseline.baselines, frontend_baseline: baseline.frontend, files }, null, 2));
const output = path.resolve(process.argv[2] || '..'); fs.mkdirSync(output, { recursive: true });
const archive = path.join(output, `resume-upload-${commit.slice(0, 12)}.tar.gz`);
run('tar', ['-czf', archive, '-C', stage, '.']);
const receipt = { commit, archive, sha256: sha(fs.readFileSync(archive)), stage };
fs.writeFileSync(path.join(output, 'package.json'), JSON.stringify(receipt, null, 2));
console.log(JSON.stringify(receipt));
