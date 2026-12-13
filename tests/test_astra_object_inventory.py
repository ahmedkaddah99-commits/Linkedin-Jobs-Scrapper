import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import Mock

from backend.acquisition import catalog_storage_policy as policy


def test_inventory_overlaps_import_and_backup_but_deletion_rechecks_pins(tmp_path, monkeypatch):
    path = tmp_path / 'catalog.sqlite3'
    cursor = tmp_path / 'cursor.json'
    monkeypatch.setenv('RUNR_CATALOG_MAINTENANCE_LOCK', str(tmp_path / 'catalog.lock'))
    with closing(sqlite3.connect(path)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE jobs(payload_json TEXT)')
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    key = 'private/catalog/evidence/reused.json.gz'
    garbage = 'private/catalog/evidence/expired.json.gz'
    client = Mock()
    client.list_objects_v2.return_value = {'Contents': [
        {'Key': k, 'Size': 12, 'LastModified': now-timedelta(days=30)} for k in (key, garbage)
    ]}
    client.delete_objects.return_value = {}
    ready, committed = Event(), Event()
    scan = policy.referenced_evidence

    def snapshot(db):
        assert not scan(db)
        ready.set()
        assert committed.wait(5)
        return scan(db)

    def import_and_backup():
        assert ready.wait(5)
        with policy.catalog_lock(), closing(sqlite3.connect(path)) as writer:
            writer.execute('INSERT INTO jobs VALUES (?)', (json.dumps({'nested': [key]}),))
            writer.commit()
            with closing(sqlite3.connect(tmp_path / 'backup.db')) as copy:
                writer.backup(copy)
                assert scan(copy) == {key}
        committed.set()

    def sweep(days):
        return policy.collect_evidence_garbage(path, client, 'bucket', apply=True,
            now=now+timedelta(days=days), cursor_path=cursor)

    monkeypatch.setattr(policy, 'referenced_evidence', snapshot)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(import_and_backup)
        receipt = sweep(0)
        future.result()
    assert not receipt['deletion_enabled'] and receipt['referenced_objects'] == 0
    client.delete_objects.assert_not_called()

    def protected_scan(db):
        assert policy._lock_state.exclusive
        return scan(db)

    def delete(**kwargs):
        assert policy._lock_state.exclusive
        assert kwargs['Delete']['Objects'] == [{'Key': garbage}]
        return {}

    monkeypatch.setattr(policy, 'referenced_evidence', protected_scan)
    client.delete_objects.side_effect = delete
    receipt = sweep(8)
    assert receipt['deletion_enabled'] and receipt['deleted_objects'] == 1
    assert receipt['referenced_objects'] == 1


def test_inventory_cannot_delete_if_orphan_state_changes_during_listing(tmp_path, monkeypatch):
    path = tmp_path / 'catalog.sqlite3'
    sqlite3.connect(path).close()
    cursor = tmp_path / 'cursor.json'
    key = 'private/catalog/evidence/reused.json.gz'
    client = Mock()
    def list_objects(**kwargs):
        with closing(sqlite3.connect(cursor.with_suffix('.orphans.sqlite3'))) as db:
            db.execute('INSERT INTO orphans VALUES(?,?)', (key, 1))
            db.commit()
        return {'Contents': [{'Key': key, 'Size': 3,
            'LastModified': datetime(2020, 1, 1, tzinfo=timezone.utc)}]}
    client.list_objects_v2.side_effect = list_objects
    receipt = policy.collect_evidence_garbage(path, client, 'bucket', apply=True, cursor_path=cursor)
    assert not receipt['deletion_enabled']
    client.delete_objects.assert_not_called()
