// Preserve the verified production overlay and package only this release's runtime changes.
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';

const root = process.cwd(), output = path.resolve(process.argv[2] || '..');
const run = (cmd, args, options = {}) => execFileSync(cmd, args, { cwd: root, ...options });
const hash = data => crypto.createHash('sha256').update(data).digest('hex');
if (run('git', ['status', '--porcelain', '--untracked-files=no'], { encoding: 'utf8' }).trim()) throw new Error('Commit tracked changes before packaging');
const commit = run('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
const branch = run('git', ['branch', '--show-current'], { encoding: 'utf8' }).trim();
const apiFiles = ['backend/api/server.py', 'backend/api/routes/job_cv_customization.py', 'backend/profiles/job_cv_customization.py', 'backend/profiles/cv_preparation.py', 'backend/profiles/cv_editor.py', 'backend/storage/s3.py', 'backend/config/plans.py', 'backend/config/env_schema.py', 'backend/api/routes/admin.py', 'backend/api/routes/assisted_apply_packages.py', 'backend/api/routes/job_discovery.py', 'backend/application/personalized_jobs_service.py', 'backend/application/personalized_jobs_intelligence.py',
  'backend/api/routes/tracker.py', 'backend/profiles/job_preparation.py', 'backend/profiles/applied_history.py', 'backend/application/promotions.py',
  'frontend/scripts/render-preparation-pdf.mjs', 'frontend/src/lib/cvExport.js', 'frontend/src/lib/cvTextFormatting.js', 'frontend/src/lib/letterExport.js'];
const probe = `import hashlib,json,subprocess
from pathlib import Path
root=Path(subprocess.check_output(['systemctl','show','runr-api-candidate.service','-p','WorkingDirectory','--value'],text=True).strip())
receipt=Path('/srv/runr/ops')/root.name/'release.json'
paths=json.loads(${JSON.stringify(JSON.stringify(apiFiles))})
print(json.dumps({'root':str(root),'previous':json.loads(receipt.read_text()),'hashes':{p:hashlib.sha256((root/p).read_bytes()).hexdigest() if (root/p).exists() else None for p in paths},'normalized':{p:hashlib.sha256((root/p).read_bytes().replace(b'\\r\\n',b'\\n')).hexdigest() if (root/p).exists() else None for p in paths}}))
`;
// Reviewed live-only metadata/availability fixes from the active release are
// retained in this revision. Accept only this exact baseline hash and commit.
const reviewedBaseline = { commit: 'cc92863f0dd2ed7812df6aca0e5958dbcde4a30f', path: 'backend/application/personalized_jobs_service.py', sha256: '5646dab6003ea7da07d5bcfc8bb784836e6c90b2d47c00a302e9dea81e52ea08' };
const baseline = JSON.parse(run('ssh', ['runr-vps', 'sudo /opt/runr/.venv/bin/python -'], { input: probe, encoding: 'utf8' }));
if (baseline.previous.state !== 'verified' || baseline.previous.runtime !== baseline.root || !/^[a-f0-9]{40}$/.test(baseline.previous.commit)) throw new Error('Unverified live baseline');
for (const name of apiFiles) {
  const ref = `${baseline.previous.commit}:${name}`;
  const exists = spawnSync('git', ['cat-file', '-e', ref], { cwd: root }).status === 0;
  const expected = exists ? hash(run('git', ['show', ref]).toString('utf8').replaceAll('\r\n', '\n')) : null;
  const reviewed = baseline.previous.commit === reviewedBaseline.commit && name === reviewedBaseline.path && baseline.normalized[name] === reviewedBaseline.sha256;
  if (expected !== baseline.normalized[name] && !reviewed) throw new Error(`Live dependency differs from the verified source: ${name}`);
}
const html = await (await fetch('https://app.userunr.com/')).text();
const entry = html.match(/<script[^>]*src="([^"]+\.js)"/)[1];
const js = await (await fetch(new URL(entry, 'https://app.userunr.com'))).text();
const publicKey = js.match(/pk_(?:live|test)_[A-Za-z0-9_=\-]+/)?.[0];
if (!publicKey) throw new Error('Cannot preserve live public authentication configuration');
const env = { ...process.env, VITE_CLERK_PUBLISHABLE_KEY: publicKey, VITE_API_BASE_URL: 'https://app.userunr.com/v1',
  VITE_E2E_AUTH: '0', VITE_E2E_ADMIN: '0', VITE_PERSONALIZED_JOBS_EXPERIENCE: '1', VITE_PERSONALIZED_JOBS_DATA_MODE: 'real',
  VITE_REPLACE_LEGACY_JOBS_NAV: '1', RUNR_RELEASE_COMMIT: commit, RUNR_RELEASE_BRANCH: branch };
const npmCli = path.join(path.dirname(process.execPath), 'node_modules/npm/bin/npm-cli.js');
run(process.execPath, [npmCli, '--prefix', 'frontend', 'run', 'test:production-build'], { env, stdio: 'inherit' });
const stage = fs.mkdtempSync(path.join(os.tmpdir(), 'runr-cv-preparation-'));
const files = {};
for (const name of [...apiFiles, 'deploy/deploy-jobright-parity.py', 'deploy/verify-jobright-parity.py',
  'deploy/systemd/runr-job-alerts.service', 'deploy/systemd/runr-job-alerts.timer']) {
  const data = run('git', ['show', `${commit}:${name}`]);
  const target = path.join(stage, name); fs.mkdirSync(path.dirname(target), { recursive: true }); fs.writeFileSync(target, data); files[name] = hash(data);
}
fs.cpSync(path.join(root, 'frontend/dist'), path.join(stage, 'frontend/dist'), { recursive: true });
function hashTree(folder) { for (const entry of fs.readdirSync(folder, { withFileTypes: true })) {
  const target = path.join(folder, entry.name);
  if (entry.isDirectory()) hashTree(target); else files[path.relative(stage, target).replaceAll('\\', '/')] = hash(fs.readFileSync(target));
} }
hashTree(path.join(stage, 'frontend/dist'));
fs.writeFileSync(path.join(stage, 'manifest.json'), JSON.stringify({ schema: 'runr.cv-preparation.v1', commit,
  baseline_root: baseline.root, baseline_hashes: baseline.hashes, api_files: apiFiles, files, created_at: new Date().toISOString() }, null, 2));
fs.mkdirSync(output, { recursive: true });
const archive = path.join(output, `runr-cv-preparation-${commit.slice(0, 12)}.tar.gz`);
run('tar', ['-czf', archive, '-C', stage, '.']);
const receipt = { archive, sha256: hash(fs.readFileSync(archive)), commit, stage };
fs.writeFileSync(path.join(output, 'deployment-package.json'), JSON.stringify(receipt, null, 2));
console.log(JSON.stringify(receipt));
