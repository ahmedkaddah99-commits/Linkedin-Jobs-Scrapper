import json
import sqlite3
import sys
import types
from contextlib import closing
from unittest.mock import patch

import pytest

from scripts import pull_vps_backups as receiver

with patch.dict(sys.modules, {"fcntl": types.ModuleType("fcntl")}):
    from deploy import storage_backup as server


def test_interrupted_publication_and_missed_day(tmp_path):
    db = tmp_path / 'db'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('CREATE TABLE t(id)')
    atomic = server.atomic
    def crash(path, data):
        if path.name == 'latest.json':
            raise SystemExit
        atomic(path, data)
    with patch.object(server,'atomic',side_effect=crash), pytest.raises(SystemExit):
        server.create(tmp_path, db)
    folder, = tmp_path.glob('20*')
    receipt = json.loads((folder/'receipt.json').read_text())
    with patch.object(server.time,'time',return_value=receipt['created_at']+2*86400):
        assert server.create(tmp_path,db)==receipt
        assert json.loads((tmp_path/'latest.json').read_text())==receipt
        assert server.create(tmp_path,db)==receipt


def test_partial_evidence_replay_and_bit_rot(tmp_path):
    db = tmp_path/'db'
    with closing(sqlite3.connect(db)) as conn:
        conn.execute('CREATE TABLE t(id)')
    receipt = server.create(tmp_path,db)
    name = receipt['generation']
    source = tmp_path/name/'database.sqlite3.gz'
    args = types.SimpleNamespace(destination=tmp_path,host='local')
    folder = tmp_path/'app'/name
    calls=[]
    def ssh(cmd,**kwargs):
        if cmd[-1].endswith('ack'):
            calls.append('ack')
            assert json.loads(kwargs['input'])['evidence']['pack_sha256']
        else:
            calls.append('transfer')
            kwargs['stdout'].write(source.read_bytes())
    def pull():
        receiver.pull(args,'backup ',receipt.copy())
    def interrupt(*args):
        (folder/'evidence.pending').write_bytes(b'partial')
        raise SystemExit
    with patch.object(receiver.subprocess,'run',side_effect=ssh):
        with patch('scripts.astra_generation_evidence.build',side_effect=interrupt), pytest.raises(SystemExit):
            pull()
        assert not list(folder.glob('restore-check*'))
        assert not (folder/'evidence.pending').exists()
        pull()
        pull()
        for filename in ['evidence.pack','database.sqlite3.gz']:
            path = folder/filename
            data = path.read_bytes()
            path.write_bytes(bytes([data[0]^1])+data[1:])
            with pytest.raises(RuntimeError,match='changed'):
                pull()
            path.write_bytes(data)
        assert calls==['transfer','ack','ack']


def test_late_catch_up_does_not_skip_next_daily_timer():
    noon = 12 * 3600 + 30 * 60
    scheduled = 86400 + 3 * 3600 + 30 * 60
    assert not server.next_daily_slot(noon, scheduled - 1)
    assert server.next_daily_slot(noon, scheduled)
    assert not server.next_daily_slot(scheduled, scheduled + 23 * 3600)
    assert server.next_daily_slot(scheduled, scheduled + 86400)
