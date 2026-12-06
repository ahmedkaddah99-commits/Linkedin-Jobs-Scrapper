#!/usr/bin/env bash
# Frontend-only immutable release; archive frontend, docs/legal and backend/domain (UI imports).
# Does not restart customer workers or acquisition.
set -euo pipefail
commit="${1:?full commit required}"
archive="${2:?git archive path required}"
expected_baseline="${3:?expected frontend commit required}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || exit 1
[[ "$EUID" == 0 ]] || { echo 'Run through sudo' >&2; exit 1; }
python_bin=/opt/runr/.venv/bin/python
[[ "$("$python_bin" --version)" == 'Python 3.12.7' ]] || exit 1
release="/srv/runr/releases/cv-review-${commit:0:8}"
evidence="/srv/runr/ops/cv-review-${commit:0:8}"
config=/etc/nginx/sites-available/runr-public
mkdir -p /srv/runr/ops
exec 9>/srv/runr/ops/frontend-deployment.lock
flock -n 9 || { echo 'Another frontend release is in progress' >&2; exit 1; }
[[ ! -e "$release" ]] || { echo 'Release already exists' >&2; exit 1; }
current_dist=$(awk '/^[[:space:]]*root / {gsub(/;/,"",$2); print $2; exit}' "$config")
[[ "$current_dist" == /srv/runr/releases/*/frontend/dist ]] || { echo 'Unexpected current frontend root' >&2; exit 1; }
mkdir -p "$release" "$evidence"
cp "$config" "$evidence/nginx-before.conf"
"$python_bin" - "$current_dist/runr-release.json" "$expected_baseline" <<'PY'
import json,pathlib,sys
assert json.loads(pathlib.Path(sys.argv[1]).read_text())['commit']==sys.argv[2], 'Frontend baseline changed'
PY
tar -xzf "$archive" -C "$release"
[[ -f "$release/backend/domain/job_filter_choices.json" && -f "$release/docs/legal/RUNR_USER_AGREEMENT.md" ]] || { echo "Missing frontend legal imports" >&2; exit 1; }
publishable_key=$("$python_bin" - "$current_dist" <<'PY'
import pathlib,re,sys
for path in pathlib.Path(sys.argv[1], 'assets').glob('*.js'):
    match=re.search(r'pk_(?:live|test)_[A-Za-z0-9_=\-]+', path.read_text())
    if match:
        print(match.group()); break
else:
    raise SystemExit('Cannot preserve production Clerk publishable key')
PY
)
chown -R runr:runr "$release"
install -d -o runr -g runr /var/lib/runr/npm-cache
sudo -u runr npm --prefix "$release/frontend" ci --cache /var/lib/runr/npm-cache > "$evidence/npm-ci.log" 2>&1
(cd "$release/frontend" && sudo -u runr env VITE_CLERK_PUBLISHABLE_KEY="$publishable_key" \
    VITE_API_BASE_URL=https://app.userunr.com/v1 VITE_PERSONALIZED_JOBS_EXPERIENCE=1 \
    VITE_PERSONALIZED_JOBS_DATA_MODE=real VITE_REPLACE_LEGACY_JOBS_NAV=1 VITE_E2E_AUTH=0 VITE_E2E_ADMIN=0 \
    RUNR_RELEASE_COMMIT="$commit" RUNR_RELEASE_BRANCH=fix/cv-scoring-review-20261206 \
    npm run test:production-build) > "$evidence/frontend-build.log" 2>&1
"$python_bin" - "$release/frontend/dist" "$commit" <<'PY'
import json,pathlib,sys
root=pathlib.Path(sys.argv[1])
assert json.loads((root/'runr-release.json').read_text())['commit']==sys.argv[2]
assets='\n'.join(p.read_text() for p in (root/'assets').glob('*.js'))
assert 'Generate Your Custom Resume' in assets and 'cv-tooltip-arrow' in assets
css=''.join(p.read_text() for p in (root/'assets').glob('*.css'))
assert 'data-placement' in css and '[popover]' in css
assert 'e2e-token' not in assets, 'Test authentication must not ship'
PY
# Abort if another operator changed nginx while this build ran.
cmp --silent "$config" "$evidence/nginx-before.conf" || { echo 'Production configuration changed during build; refusing to overwrite' >&2; exit 1; }
restore() { cp "$evidence/nginx-before.conf" "$config"; nginx -t && systemctl reload nginx; }
trap restore ERR
"$python_bin" - "$config" "$current_dist" "$release/frontend/dist" <<'PY'
import pathlib,sys
path=pathlib.Path(sys.argv[1]); text=path.read_text()
assert sys.argv[2] in text
path.write_text(text.replace(sys.argv[2],sys.argv[3]))
PY
nginx -t
systemctl reload nginx
"$python_bin" - "$evidence/frontend-release.json" "$commit" <<'PY'
import json,pathlib,sys,time,urllib.request
for attempt in range(15):
    try:
        with urllib.request.urlopen('https://app.userunr.com/runr-release.json', timeout=10) as response:
            payload=response.read()
        if json.loads(payload)['commit']==sys.argv[2]:
            pathlib.Path(sys.argv[1]).write_bytes(payload)
            break
    except (OSError, ValueError, KeyError):
        pass
    time.sleep(2)
else:
    raise SystemExit('Public release did not converge after nginx reload')
PY
curl --fail --silent https://app.userunr.com/jobs > "$evidence/jobs.html"
trap - ERR
echo "Frontend release verified: $commit"
