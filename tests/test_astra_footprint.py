import json
import subprocess

import pytest

from scripts import maintain_storage_policy as policy


def test_daily_release_measurement_does_not_hold_operational_checks(tmp_path, monkeypatch):
    stamp = [100000]
    monkeypatch.setattr(policy.time, 'time', lambda: stamp[0])
    releases = []
    def measure(command, **kwargs):
        if command[-1] == '/srv/runr/releases':
            releases.append(stamp[0])
            if len(releases) == 2:
                raise subprocess.TimeoutExpired(command, 900)
        return f'{stamp[0]}  {command[-1]}'

    monkeypatch.setattr(policy.subprocess, 'check_output', measure)
    receipt = tmp_path / 'footprint.json'
    receipt.write_text('broken')
    policy.footprint(tmp_path)
    stamp[0] += 3600
    policy.footprint(tmp_path)
    data = json.loads(receipt.read_text())
    assert releases == [100000]
    assert data['releases_at'] == data['bytes']['releases'] == 100000
    assert data['bytes']['objects'] == data['at'] == 103600
    stamp[0] += 86400
    with pytest.raises(subprocess.TimeoutExpired):
        policy.footprint(tmp_path)
    data = json.loads(receipt.read_text())
    assert 'releases' not in data['bytes']
    assert data['at'] == data['bytes']['collections'] == stamp[0]
    policy.footprint(tmp_path)
    assert json.loads(receipt.read_text())['releases_at'] == stamp[0]
