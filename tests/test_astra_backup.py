import gzip
import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch
import pytest


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_consistent_backup(tmp_path, journal):
    if sys.platform=="win32":
        import types
        with patch.dict(sys.modules, {"fcntl": types.ModuleType("fcntl")}):
            from deploy import storage_backup as backup
    else:
        from deploy import storage_backup as backup
    db=tmp_path/"test.sqlite3"
    source=sqlite3.connect(db)
    source.execute("pragma journal_mode="+journal)
    source.execute("create table t(a)")
    source.execute("insert into t values(42)")
    source.commit()
    source.close()
    original=gzip.GzipFile.write
    def write(stream, data):
        if journal=="wal" and data and not getattr(stream,"changed",False):
            stream.changed=True
            with sqlite3.connect(db) as writer:
                writer.execute("insert into t values(43)")
        return original(stream,data)
    with patch.object(gzip.GzipFile,"write",write):
        item=backup.create(tmp_path,db)
    archive=tmp_path/item["generation"]/"database.sqlite3.gz"
    restored=tmp_path/"restored.db"
    restored.write_bytes(gzip.decompress(archive.read_bytes()))
    with sqlite3.connect(restored) as c:
        assert c.execute("pragma integrity_check").fetchall()==[("ok",)]
        assert c.execute("select * from t").fetchall()==[(42,)]
    assert backup.create(tmp_path,db)==item


def test_verified_generation_rotation_removes_reject_and_keeps_history(tmp_path):
    import json,types
    from contextlib import closing
    from scripts.pull_vps_backups import pull
    with patch.dict(sys.modules, {"fcntl": types.ModuleType("fcntl")}):
        from deploy import storage_backup as backup
    server=tmp_path/'server'
    pc=tmp_path/'receiver'
    server.mkdir()
    pc.mkdir()
    db=tmp_path/'source.db'
    with closing(sqlite3.connect(db)) as c:
        c.execute('CREATE TABLE jobs(value TEXT)')
        c.executemany('INSERT INTO jobs VALUES(?)',[('expired-reject',),('applied-history',)])
        c.commit()
    floor=[]
    def ssh(args, **kw):
        if args[-1].endswith('ack'):
            verified=json.loads(kw['input'])
            assert verified['integrity_check']=='ok' and verified['foreign_key_violations']==0
            floor.append(verified['oldest_retained_generation'])
            (server/verified['generation']/'offhost-verified.json').write_text(kw['input'])
        else:
            assert 'dd if=' in args[-1]
            kw['stdout'].write((server/stamp/'database.sqlite3.gz').read_bytes())
    for day in range(1,9):
        stamp=f'202612{day:02d}T010000Z'
        if day==2:
            with closing(sqlite3.connect(db)) as c:
                c.execute("DELETE FROM jobs WHERE value='expired-reject'")
                c.commit()
        with patch.object(backup.time,'strftime',return_value=stamp),patch.object(backup.time,'time',return_value=day*86400):
            receipt=backup.create(server,db)
        with patch('scripts.pull_vps_backups.subprocess.run',side_effect=ssh):
            pull(types.SimpleNamespace(host='test',destination=pc),'backup ',receipt)
        if day==1:
            assert b'expired-reject' in gzip.decompress((pc/'app'/stamp/'database.sqlite3.gz').read_bytes())
    assert floor[6]=='20261201T010000Z' and floor[7]=='20261202T010000Z'
    for parent,expected in [(server,2),(pc/'app',7)]:
        copies=list(parent.glob('20*/database.sqlite3.gz'))
        assert len(copies)==expected
        for archive in copies:
            restored=tmp_path/'restore.db'
            restored.write_bytes(gzip.decompress(archive.read_bytes()))
            with closing(sqlite3.connect(restored)) as c:
                assert c.execute('SELECT value FROM jobs').fetchall()==[('applied-history',)]
