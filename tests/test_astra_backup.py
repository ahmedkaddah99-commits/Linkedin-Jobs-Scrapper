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
