#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/vps-observability"
ops=/opt/runr-ops
py=/opt/runr/.venv/bin/python
prior=e4d63da24c1c0901ec230f852b04dd9a7ad9b54951d0d20a40a571fd3240cee5
test "$("$py" --version)" = 'Python 3.12.7'
test "$(stat -c '%a:%U' "$ops")" = 755:root
check() { echo "$1  $2" | sha256sum -c -; }
units=(priority-employer acquisition-employer acquisition-linkedin)
conf() { echo "/etc/systemd/system/runr-$1.service.d/zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz-astra-capacity.conf"; }
if [[ "$1" == rollback ]]; then
    check "$prior" "$ops/e2e.py.before-astra-capacity"
    cmp e2e.py "$ops/e2e.py"
    for unit in "${units[@]}"; do rm -f -- "$(conf "$unit")"; done
    install -m755 "$ops/e2e.py.before-astra-capacity" "$ops/e2e.py"
    systemctl daemon-reload
    systemctl start runr-e2e-observer.service
    exit
fi
test "$1" = install
check "$prior" "$ops/e2e.py"
"$py" -I -B astra_capacity.py
for unit in "${units[@]}"; do test ! -e "$(conf "$unit")"; done
install -m755 "$ops/e2e.py" "$ops/e2e.py.before-astra-capacity"
install -m755 astra_capacity.py "$ops/astra_capacity.py"
install -m755 e2e.py "$ops/e2e.py"
for unit in "${units[@]}"; do
    printf '[Service]\nExecCondition=!%s -I -B %s/astra_capacity.py\n' "$py" "$ops" > "$(conf "$unit")"
done
systemctl daemon-reload
systemctl start runr-e2e-observer.service
grep '^runr_e2e_collection_margin_bytes' /var/lib/runr/observability/e2e.prom
sha256sum "$ops/e2e.py" "$ops/astra_capacity.py"
