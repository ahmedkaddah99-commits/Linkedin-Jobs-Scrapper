import gzip
import hashlib
import json
import sqlite3

import pytest

from scripts import astra_generation_evidence as ev


def test_fetch_verify_reuse_and_expire_with_backup(tmp_path, monkeypatch):
    source = {hashlib.sha256(s).digest(): gzip.compress(s) for s in [b'owned', b'expired', b'new']}
    owned, expired, new = source
    calls = []

    def fetch(host, keys):
        calls.append(keys.copy())
        return [(k, source[k]) for k in keys]

    monkeypatch.setattr(ev, 'fetch', fetch)
    prev = tmp_path/'databases/app/20261201T000000Z'
    curr = prev.parent/'20261202T000000Z'
    prev.mkdir(parents=True)
    curr.mkdir()
    assert ev.build(prev, {owned, expired}, 'test')['objects'] == 2
    assert ev.build(curr, {owned, new}, 'test')['fetched'] == 1
    assert calls == [{owned, expired}, {new}]
    assert expired not in (curr/'evidence.pack').read_bytes()
    assert owned in (curr/'evidence.pack').read_bytes()
    saved = (curr/'evidence.pack').read_bytes()
    monkeypatch.setattr(ev, 'fetch', lambda *_: [(expired, source[owned])])
    with pytest.raises(ValueError, match='unexpected evidence'):
        ev.build(curr, {owned, expired}, 'test')
    assert saved == (curr/'evidence.pack').read_bytes()


def test_nested_reference_and_unknown_gap(tmp_path, monkeypatch):
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE t(raw_json TEXT)')
    db.execute('INSERT INTO t VALUES (?)', (json.dumps([{'evidence':'private/catalog/evidence/'+'a'*64+'.json.gz'}]),))
    keys = ev.required(db)
    assert keys == {bytes.fromhex('a'*64)}
    folder = tmp_path/'databases/app/20261201T000000Z'
    folder.mkdir(parents=True)
    monkeypatch.setattr(ev, 'fetch', lambda *_: [])
    with pytest.raises(ValueError):
        ev.build(folder, keys, 'test')
    assert not (folder/'evidence.pack').exists()
    (tmp_path/'astra').mkdir()
    (tmp_path/'astra/legacy-gaps.txt').write_text('a'*64)
    with pytest.raises(ValueError, match='gap list changed'):
        ev.build(folder, keys, 'test')
