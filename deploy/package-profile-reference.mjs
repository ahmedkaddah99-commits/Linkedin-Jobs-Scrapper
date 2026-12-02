import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';

const root = process.cwd(), output = path.resolve(process.argv[2] || '../runr-jobright-capability-mapping-2026-12-01/profile-reconstruction-2026-12-02');
const run = (cmd, args, options = {}) => execFileSync(cmd, args, { cwd: root, ...options });
const hash = data => crypto.createHash('sha256').update(data).digest('hex');
if (run('git', ['status', '--porcelain', '--untracked-files=no'], { encoding: 'utf8' }).trim()) throw new Error('Commit tracked changes before packaging');
const commit = run('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
const branch = run('git', ['branch', '--show-current'], { encoding: 'utf8' }).trim();
const apiFiles = ['backend/api/server.py', 'backend/profiles/profile_reference.py', 'backend/api/routes/assisted_apply_packages.py'];
const probe = `import hashlib,json,subprocess
from pathlib import Path
root=Path(subprocess.check_output(['systemctl','show','runr-api-candidate.service','-p','WorkingDirectory','--value'],text=True).strip())
receipt=Path('/srv/runr/ops')/root.name/'release.json'
paths=json.loads(${JSON.stringify(JSON.stringify(apiFiles))})
print(json.dumps({'root':str(root),'previous':json.loads(receipt.read_text()),'hashes':{p:hashlib.sha256((root/p).read_bytes()).hexdigest() if (root/p).exists() else None for p in paths},'normalized':{p:hashlib.sha256((root/p).read_bytes().replace(b'\\r\\n',b'\\n')).hexdigest() if (root/p).exists() else None for p in paths}}))
`;
const baseline = JSON.parse(run('ssh', ['runr-vps', 'sudo /opt/runr/.venv/bin/python -'], { input: probe, encoding: 'utf8' }));
const expectedBaseline = process.env.RUNR_PROFILE_BASELINE_COMMIT || '2d208226ef2939c573df4bd69a88ef9bfc6b99de';
if (baseline.previous.state !== 'verified' || baseline.previous.runtime !== baseline.root || baseline.previous.commit !== expectedBaseline) throw new Error('Active release changed; rebase and verify the profile release');
for (const name of apiFiles) {
  const ref = `${baseline.previous.commit}:${name}`;
  const exists = spawnSync('git', ['cat-file', '-e', ref], { cwd: root, stdio: 'ignore' }).status === 0;
  const expected = exists ? hash(run('git', ['show', ref]).toString('utf8').replaceAll('\r\n', '\n')) : null;
  if (expected !== baseline.normalized[name]) throw new Error(`Live dependency differs from the verified source: ${name}`);
}
const live = await (await fetch('https://app.userunr.com/runr-release.json')).json();
if (live.commit !== baseline.previous.commit) throw new Error('Frontend and API baseline differ');
const html = await (await fetch('https://app.userunr.com/')).text();
const entry = html.match(/<script[^>]*src="([^"]+\.js)"/)[1];
const js = await (await fetch(new URL(entry, 'https://app.userunr.com'))).text();
const publicKey = js.match(/pk_(?:live|test)_[A-Za-z0-9_=\-]+/)?.[0];
if (!publicKey) throw new Error('Cannot preserve live public authentication configuration');
const env = { ...process.env, VITE_CLERK_PUBLISHABLE_KEY: publicKey, VITE_API_BASE_URL: 'https://app.userunr.com/v1', VITE_E2E_AUTH: '0', VITE_E2E_ADMIN: '0', VITE_PERSONALIZED_JOBS_EXPERIENCE: '1', VITE_PERSONALIZED_JOBS_DATA_MODE: 'real', VITE_REPLACE_LEGACY_JOBS_NAV: '1', RUNR_RELEASE_COMMIT: commit, RUNR_RELEASE_BRANCH: branch };
const npmCli = path.join(path.dirname(process.execPath), 'node_modules/npm/bin/npm-cli.js');
run(process.execPath, [npmCli, '--prefix', 'frontend', 'run', 'test:production-build'], { env, stdio: 'inherit' });
const stage = fs.mkdtempSync(path.join(os.tmpdir(), 'runr-profile-reference-'));
const files = {};
for (const name of [...apiFiles, 'deploy/deploy-jobright-parity.py', 'deploy/verify-jobright-parity.py', 'deploy/systemd/runr-job-alerts.service', 'deploy/systemd/runr-job-alerts.timer']) {
  const data = run('git', ['show', `${commit}:${name}`]); const target = path.join(stage, name);
  fs.mkdirSync(path.dirname(target), { recursive: true }); fs.writeFileSync(target, data); files[name] = hash(data);
}
fs.cpSync(path.join(root, 'frontend/dist'), path.join(stage, 'frontend/dist'), { recursive: true });
function hashTree(folder) { for (const entry of fs.readdirSync(folder, { withFileTypes: true })) { const target = path.join(folder, entry.name); if (entry.isDirectory()) hashTree(target); else files[path.relative(stage, target).replaceAll('\\', '/')] = hash(fs.readFileSync(target)); } }
hashTree(path.join(stage, 'frontend/dist'));
fs.writeFileSync(path.join(stage, 'manifest.json'), JSON.stringify({ schema: 'runr.profile-reference.v1', commit, baseline_root: baseline.root, baseline_hashes: baseline.hashes, api_files: apiFiles, files, created_at: new Date().toISOString() }, null, 2));
fs.mkdirSync(output, { recursive: true });
const archive = path.join(output, `runr-profile-reference-${commit.slice(0, 12)}.tar.gz`);
run('tar', ['-czf', archive, '-C', stage, '.']);
const receipt = { archive, sha256: hash(fs.readFileSync(archive)), commit, stage };
fs.writeFileSync(path.join(output, 'deployment-package.json'), JSON.stringify(receipt, null, 2));
console.log(JSON.stringify(receipt));
